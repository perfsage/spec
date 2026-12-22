"""Language-neutral type model built from the contract schemas.

The model describes shape only: which fields exist, their JSON types, whether they are required
and whether they may be null. Value constraints (pattern, format, minimum, minLength, conditional
requirements) stay in the JSON Schemas. Anything the builder cannot map faithfully raises
:class:`UnsupportedSchema` naming the schema location, so a schema change never silently produces
a looser type.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Union

JsonScalar = Union[str, int, float, bool]


def a(name: str) -> str:
    """*name* with its English indefinite article: ``a RunStatus``, ``an IngestRecord``."""
    return f"{'an' if name[:1] in 'AEIOU' else 'a'} {name}"


class UnsupportedSchema(ValueError):
    """A schema construct the generator cannot map to types."""


@dataclass(frozen=True)
class Prim:
    """A JSON scalar or any value. ``unsigned`` is an integer with ``minimum >= 0``."""

    name: str


@dataclass(frozen=True)
class Named:
    """A declared type; ``module`` is set when it lives in another module."""

    name: str
    module: str | None = None


@dataclass(frozen=True)
class ListOf:
    item: TypeRef


@dataclass(frozen=True)
class MapOf:
    value: TypeRef


@dataclass(frozen=True)
class Nullable:
    inner: TypeRef


TypeRef = Union[Prim, Named, ListOf, MapOf, Nullable]


@dataclass(frozen=True)
class Field:
    wire: str
    type: TypeRef
    required: bool
    doc: str | None

    @property
    def nullable(self) -> bool:
        return isinstance(self.type, Nullable) or self.type == Prim("any")


@dataclass(frozen=True)
class Struct:
    name: str
    doc: str | None
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class StringEnum:
    name: str
    doc: str | None
    values: tuple[str, ...]


@dataclass(frozen=True)
class TupleType:
    name: str
    doc: str | None
    items: tuple[TypeRef, ...]


@dataclass(frozen=True)
class TaggedUnion:
    """Objects told apart by the string constant in ``tag``; variants are (tag value, struct name)."""

    name: str
    doc: str | None
    tag: str
    variants: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class PresenceUnion:
    """An object is ``present`` when it has the ``key`` property, otherwise ``absent``."""

    name: str
    doc: str | None
    key: str
    present: str
    absent: str


@dataclass(frozen=True)
class ConstSet:
    """A closed set of JSON scalars of more than one JSON type."""

    name: str
    doc: str | None
    values: tuple[JsonScalar, ...]


@dataclass(frozen=True)
class Alias:
    name: str
    doc: str | None
    target: Named


Decl = Union[Struct, StringEnum, TupleType, TaggedUnion, PresenceUnion, ConstSet, Alias]


@dataclass(frozen=True)
class ContractSpec:
    """Where a contract's types go. ``externals`` maps a ``$defs`` name to (module, type) elsewhere."""

    key: str
    schema: str
    module: str
    root: str
    externals: tuple[tuple[str, str, str], ...] = ()


@dataclass
class Module:
    name: str
    decls: list[Decl]
    roots: list[tuple[ContractSpec, str]]
    sources: list[str] = field(default_factory=list)

    def decl(self, name: str) -> Decl:
        for decl in self.decls:
            if decl.name == name:
                return decl
        raise KeyError(f"module {self.name} has no type {name}")

    def externals(self) -> list[Named]:
        found: list[Named] = []
        for decl in self.decls:
            for ref in decl_refs(decl):
                if ref.module is not None and ref not in found:
                    found.append(ref)
        return found


ANNOTATIONS = {"description", "title", "examples", "default", "$comment"}
CONSTRAINTS = {"format", "pattern", "minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "not"}
STRUCTURE = {
    "$ref", "type", "properties", "required", "items", "prefixItems", "additionalProperties",
    "enum", "const", "oneOf", "allOf", "if", "then", "else", "$schema", "$id", "$defs",
}  # fmt: skip
KNOWN = ANNOTATIONS | CONSTRAINTS | STRUCTURE


def pascal(text: str) -> str:
    words = [w for w in re.split(r"[^A-Za-z0-9]+", text) if w]
    name = "".join(w[:1].upper() + w[1:] for w in words)
    if not name:
        raise UnsupportedSchema(f"cannot derive a type name from {text!r}")
    return name if not name[0].isdigit() else "V" + name


def singular(name: str) -> str:
    return name[:-1] if name.endswith("s") and not name.endswith("ss") else name


def type_refs(ref: TypeRef) -> list[Named]:
    if isinstance(ref, Named):
        return [ref]
    if isinstance(ref, ListOf):
        return type_refs(ref.item)
    if isinstance(ref, MapOf):
        return type_refs(ref.value)
    if isinstance(ref, Nullable):
        return type_refs(ref.inner)
    return []


def decl_refs(decl: Decl) -> list[Named]:
    if isinstance(decl, Struct):
        return [r for f in decl.fields for r in type_refs(f.type)]
    if isinstance(decl, TupleType):
        return [r for item in decl.items for r in type_refs(item)]
    if isinstance(decl, TaggedUnion):
        return [Named(name) for _, name in decl.variants]
    if isinstance(decl, PresenceUnion):
        return [Named(decl.present), Named(decl.absent)]
    if isinstance(decl, Alias):
        return [decl.target]
    return []


def doc_of(node: dict[str, Any]) -> str | None:
    text = node.get("description")
    return text if isinstance(text, str) and text else None


class Builder:
    """Builds the declarations of one module from one or more contract schemas."""

    contract: ContractSpec
    schema: dict[str, Any]

    def __init__(self, module: str) -> None:
        self.module = module
        self.decls: dict[str, Decl] = {}
        self.defs: dict[tuple[str, str], TypeRef] = {}

    def declare(self, decl: Decl, loc: str) -> Named:
        existing = self.decls.get(decl.name)
        if existing is not None and existing != decl:
            raise UnsupportedSchema(f"{loc}: type name {decl.name} is already used for a different type")
        self.decls[decl.name] = decl
        return Named(decl.name)

    def add_contract(self, contract: ContractSpec, schema: dict[str, Any]) -> None:
        self.contract = contract
        self.schema = schema
        root = self.type_of(schema, "#", contract.root, is_root=True)
        if root != Named(contract.root):
            if not isinstance(root, Named):
                raise UnsupportedSchema(f"{contract.schema}#: the root must be an object, union or reference")
            self.declare(Alias(contract.root, doc_of(schema), root), "#")

    def def_type(self, name: str, loc: str) -> TypeRef:
        for def_name, module, type_name in self.contract.externals:
            if def_name == name:
                return Named(type_name, module)
        key = (self.contract.key, name)
        if key not in self.defs:
            definitions = self.schema.get("$defs", {})
            if name not in definitions:
                raise UnsupportedSchema(f"{loc}: $ref to missing #/$defs/{name}")
            node = definitions[name]
            hint = pascal(node["title"]) if isinstance(node, dict) and "title" in node else pascal(name)
            self.defs[key] = self.type_of(node, f"#/$defs/{name}", hint)
        return self.defs[key]

    def type_of(self, node: Any, loc: str, hint: str, is_root: bool = False) -> TypeRef:
        if node is True:
            return Prim("any")
        if not isinstance(node, dict):
            raise UnsupportedSchema(f"{loc}: expected a schema object, got {node!r}")
        unknown = sorted(set(node) - KNOWN)
        if unknown:
            raise UnsupportedSchema(f"{loc}: unsupported keyword {unknown[0]!r}")
        if not is_root and "title" in node:
            hint = pascal(node["title"])
        if "$ref" in node:
            return self.ref_type(node["$ref"], loc)
        if "allOf" in node:
            shaped = [m for m in node["allOf"] if isinstance(m, dict) and ("$ref" in m or "type" in m)]
            if len(shaped) > 1:
                raise UnsupportedSchema(f"{loc}/allOf: only one member may carry a $ref or type")
            if shaped and "type" not in node and "properties" not in node:
                return self.type_of(shaped[0], f"{loc}/allOf", hint)
        if "oneOf" in node:
            return self.tagged_union(node, loc, hint)
        if "if" in node:
            presence = self.presence_union(node, loc, hint)
            if presence is not None:
                return presence
        if "const" in node:
            if not isinstance(node["const"], str):
                raise UnsupportedSchema(f"{loc}/const: only string constants are supported")
            return self.declare(StringEnum(hint, doc_of(node), (node["const"],)), loc)
        if "enum" in node:
            return self.enum(node, loc, hint)
        return self.typed(node, loc, hint)

    def ref_type(self, ref: Any, loc: str) -> TypeRef:
        if not isinstance(ref, str) or not ref.startswith("#/$defs/") or "/" in ref.removeprefix("#/$defs/"):
            raise UnsupportedSchema(f"{loc}/$ref: only local #/$defs/<name> references are supported, got {ref!r}")
        return self.def_type(ref.removeprefix("#/$defs/"), loc)

    def tagged_union(self, node: dict[str, Any], loc: str, hint: str) -> TypeRef:
        members = node["oneOf"]
        variants: list[tuple[str, str]] = []
        tags: set[str] = set()
        for index, member in enumerate(members):
            target = member.get("$ref") if isinstance(member, dict) else None
            if not isinstance(target, str):
                raise UnsupportedSchema(f"{loc}/oneOf/{index}: oneOf members must be $refs to objects")
            resolved = self.schema.get("$defs", {}).get(target.removeprefix("#/$defs/"), {})
            constants = {
                key: value["const"]
                for key, value in resolved.get("properties", {}).items()
                if isinstance(value, dict) and isinstance(value.get("const"), str) and key in resolved.get("required", [])
            }
            if len(constants) != 1:
                raise UnsupportedSchema(f"{loc}/oneOf/{index}: a member needs exactly one required string const")
            (tag, value), = constants.items()
            tags.add(tag)
            struct = self.ref_type(target, f"{loc}/oneOf/{index}")
            if not isinstance(struct, Named) or not isinstance(self.decls.get(struct.name), Struct):
                raise UnsupportedSchema(f"{loc}/oneOf/{index}: oneOf members must be objects")
            variants.append((value, struct.name))
        if len(tags) != 1 or len({v for v, _ in variants}) != len(variants):
            raise UnsupportedSchema(f"{loc}/oneOf: members must share one tag property with distinct values")
        return self.declare(TaggedUnion(hint, doc_of(node), tags.pop(), tuple(variants)), loc)

    def presence_union(self, node: dict[str, Any], loc: str, hint: str) -> TypeRef | None:
        condition = node["if"]
        if condition == {"type": "object"}:
            return None
        if not (isinstance(condition, dict) and set(condition) == {"required"} and len(condition["required"]) == 1):
            raise UnsupportedSchema(f"{loc}/if: only {{\"required\": [key]}} or {{\"type\": \"object\"}} is supported")
        then, otherwise = node.get("then"), node.get("else")
        if not (isinstance(then, dict) and isinstance(otherwise, dict) and "$ref" in then and "$ref" in otherwise):
            raise UnsupportedSchema(f"{loc}: if/then/else needs $refs in both then and else")
        present = self.ref_type(then["$ref"], f"{loc}/then")
        absent = self.ref_type(otherwise["$ref"], f"{loc}/else")
        if not (isinstance(present, Named) and isinstance(absent, Named)):
            raise UnsupportedSchema(f"{loc}: then and else must be declared objects")
        return self.declare(
            PresenceUnion(hint, doc_of(node), condition["required"][0], present.name, absent.name), loc
        )

    def enum(self, node: dict[str, Any], loc: str, hint: str) -> TypeRef:
        values = node["enum"]
        if not isinstance(values, list) or not values:
            raise UnsupportedSchema(f"{loc}/enum: an enum needs at least one value")
        if any(isinstance(v, (dict, list)) or v is None for v in values):
            raise UnsupportedSchema(f"{loc}/enum: only scalar values are supported")
        if all(isinstance(v, str) for v in values):
            return self.declare(StringEnum(hint, doc_of(node), tuple(values)), loc)
        return self.declare(ConstSet(hint, doc_of(node), tuple(values)), loc)

    def typed(self, node: dict[str, Any], loc: str, hint: str) -> TypeRef:
        kind = node.get("type")
        nullable = False
        if isinstance(kind, list):
            others = [k for k in kind if k != "null"]
            if len(others) != 1:
                raise UnsupportedSchema(f"{loc}/type: only one type, optionally with null, is supported: {kind}")
            nullable = len(others) != len(kind)
            kind = others[0]
        if kind is None:
            if "properties" in node:
                kind = "object"
            else:
                raise UnsupportedSchema(f"{loc}: a schema needs a type, $ref, enum, const or union")
        base = self.base_type(kind, node, loc, hint)
        return Nullable(base) if nullable else base

    def base_type(self, kind: Any, node: dict[str, Any], loc: str, hint: str) -> TypeRef:
        if kind == "string":
            return Prim("string")
        if kind == "integer":
            minimum = node.get("minimum")
            return Prim("unsigned" if isinstance(minimum, (int, float)) and minimum >= 0 else "integer")
        if kind == "number":
            return Prim("number")
        if kind == "boolean":
            return Prim("boolean")
        if kind == "array":
            return self.array(node, loc, hint)
        if kind == "object":
            return self.object(node, loc, hint)
        raise UnsupportedSchema(f"{loc}/type: unsupported type {kind!r}")

    def array(self, node: dict[str, Any], loc: str, hint: str) -> TypeRef:
        if "prefixItems" in node:
            items = node["prefixItems"]
            if node.get("minItems") != len(items) or node.get("maxItems") != len(items):
                raise UnsupportedSchema(f"{loc}: prefixItems needs minItems and maxItems equal to its length")
            refs = tuple(self.type_of(item, f"{loc}/prefixItems/{i}", f"{hint}Item{i}") for i, item in enumerate(items))
            return self.declare(TupleType(hint, doc_of(node), refs), loc)
        if "items" not in node:
            raise UnsupportedSchema(f"{loc}: an array needs items or prefixItems")
        return ListOf(self.type_of(node["items"], f"{loc}/items", singular(hint)))

    def object(self, node: dict[str, Any], loc: str, hint: str) -> TypeRef:
        if "if" in node:
            then = node.get("then")
            if node["if"] != {"type": "object"} or not isinstance(then, dict) or set(then) != {"$ref"}:
                raise UnsupportedSchema(f"{loc}/if: unsupported conditional on an object")
            return self.ref_type(then["$ref"], f"{loc}/then")
        properties = node.get("properties")
        extra = node.get("additionalProperties", True)
        if properties is None:
            if extra is True:
                return MapOf(Prim("any"))
            return MapOf(self.type_of(extra, f"{loc}/additionalProperties", singular(hint)))
        if extra is not True:
            raise UnsupportedSchema(f"{loc}: properties with a typed additionalProperties are not supported")
        required = node.get("required", [])
        missing = sorted(set(required) - set(properties))
        if missing:
            raise UnsupportedSchema(f"{loc}/required: {missing[0]!r} is required but not defined in properties")
        fields = []
        for wire, child in properties.items():
            child_hint = pascal(wire) if self.is_top(loc) else hint + pascal(wire)
            ref = self.type_of(child, f"{loc}/properties/{wire}", child_hint)
            doc = doc_of(child) if isinstance(child, dict) else None
            fields.append(Field(wire, ref, wire in required, doc))
        return self.declare(Struct(hint, doc_of(node), tuple(fields)), loc)

    def is_top(self, loc: str) -> bool:
        return loc in ("#", "#/allOf")


def topological(decls: dict[str, Decl]) -> list[Decl]:
    """Declarations with every same-module dependency before its user."""
    ordered: list[Decl] = []
    state: dict[str, str] = {}

    def visit(name: str) -> None:
        if state.get(name) == "done":
            return
        if state.get(name) == "visiting":
            raise UnsupportedSchema(f"recursive type {name} is not supported")
        state[name] = "visiting"
        for ref in decl_refs(decls[name]):
            if ref.module is None:
                visit(ref.name)
        state[name] = "done"
        ordered.append(decls[name])

    for name in decls:
        visit(name)
    return ordered


def build_module(name: str, contracts: list[tuple[ContractSpec, dict[str, Any]]]) -> Module:
    builder = Builder(name)
    for contract, schema in contracts:
        builder.add_contract(contract, schema)
    roots = [(contract, contract.root) for contract, _ in contracts]
    return Module(name, topological(builder.decls), roots, [contract.schema for contract, _ in contracts])
