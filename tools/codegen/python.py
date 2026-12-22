"""pydantic v2 emitter.

Models are strict (no coercion), keep unknown properties, reject null where the contract says
omit, and write only the fields that were set (``to_wire``/``to_json``).
"""

from __future__ import annotations

import json
import keyword
from pathlib import Path

from .model import (
    Alias,
    ConstSet,
    Decl,
    Field,
    ListOf,
    MapOf,
    Module,
    Named,
    Nullable,
    PresenceUnion,
    Prim,
    StringEnum,
    Struct,
    TaggedUnion,
    TupleType,
    TypeRef,
    UnsupportedSchema,
    a,
)

RESERVED = {
    "schema", "json", "dict", "copy", "construct", "validate", "parse_obj", "parse_raw", "parse_file",
    "from_orm", "update_forward_refs", "schema_json", "fields", "to_wire", "to_json", "omit_when_unset",
}  # fmt: skip
PRIMS = {"string": "str", "integer": "Int64", "unsigned": "Int64", "number": "float", "boolean": "bool", "any": "Any"}
SCALAR_TYPES = {str: "str", int: "int", float: "float", bool: "bool"}


def py_name(wire: str) -> str:
    if not wire.isidentifier():
        raise UnsupportedSchema(f"property {wire!r} is not a Python identifier")
    if keyword.iskeyword(wire) or wire in RESERVED or wire.startswith("model_"):
        return wire + "_"
    return wire


def docstring(text: str | None, indent: str) -> list[str]:
    if text is None:
        return []
    body = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    return [f'{indent}"""{body}"""', ""]


def comment(text: str | None, indent: str) -> list[str]:
    return [f"{indent}#: {line}".rstrip() for line in text.splitlines()] if text else []


class Emitter:
    def __init__(self, module: Module) -> None:
        self.module = module
        self.typing: set[str] = set()
        self.pydantic: set[str] = set()
        self.base: set[str] = set()

    def type_expr(self, ref: TypeRef) -> str:
        if isinstance(ref, Prim):
            if ref.name == "any":
                self.typing.add("Any")
            if ref.name in ("integer", "unsigned"):
                self.base.add("Int64")
            return PRIMS[ref.name]
        if isinstance(ref, Named):
            return ref.name
        if isinstance(ref, ListOf):
            return f"list[{self.type_expr(ref.item)}]"
        if isinstance(ref, MapOf):
            return f"dict[str, {self.type_expr(ref.value)}]"
        return f"{self.type_expr(ref.inner)} | None"

    def field(self, item: Field) -> list[str]:
        name = py_name(item.wire)
        expr = self.type_expr(item.type)
        if not item.required and not item.nullable:
            expr += " | None"
        args = [] if item.required else ["default=None"]
        if name != item.wire:
            args.append(f"alias={json.dumps(item.wire)}")
        lines = comment(item.doc, "    ")
        if args == ["default=None"]:
            lines.append(f"    {name}: {expr} = None")
        elif args:
            self.pydantic.add("Field")
            lines.append(f"    {name}: {expr} = Field({', '.join(args)})")
        else:
            lines.append(f"    {name}: {expr}")
        return lines

    def struct(self, decl: Struct) -> list[str]:
        lines = [f"class {decl.name}(SpecModel):"]
        lines += docstring(decl.doc or f"{decl.name} object.", "    ")
        omit = sorted(f.wire for f in decl.fields if not f.required and not f.nullable)
        if omit:
            self.typing.add("ClassVar")
            members = ", ".join(json.dumps(w) for w in omit)
            lines += [f"    omit_when_unset: ClassVar[frozenset[str]] = frozenset({{{members}}})", ""]
        for item in decl.fields:
            lines += self.field(item)
        while lines[-1] == "":
            lines.pop()
        return lines

    def string_enum(self, decl: StringEnum) -> list[str]:
        self.typing.add("Literal")
        values = ", ".join(json.dumps(v) for v in decl.values)
        return [*comment(decl.doc, ""), f"{decl.name} = Literal[{values}]"]

    def tuple_type(self, decl: TupleType) -> list[str]:
        self.typing.add("Annotated")
        self.pydantic.add("BeforeValidator")
        self.base.add("as_tuple")
        items = ", ".join(self.type_expr(item) for item in decl.items)
        return [*comment(decl.doc, ""), f"{decl.name} = Annotated[tuple[{items}], BeforeValidator(as_tuple)]"]

    def tagged_union(self, decl: TaggedUnion) -> list[str]:
        self.typing |= {"Annotated", "Union"}
        self.pydantic.add("Field")
        members = ", ".join(name for _, name in decl.variants)
        return [
            *comment(decl.doc, ""),
            f"{decl.name} = Annotated[Union[{members}], Field(discriminator={json.dumps(decl.tag)})]",
        ]

    def presence_union(self, decl: PresenceUnion) -> list[str]:
        self.typing |= {"Annotated", "Any", "Union"}
        self.pydantic |= {"Discriminator", "Tag"}
        function = f"_{snake(decl.name)}_member"
        return [
            f"def {function}(value: Any) -> str:",
            f'    """Which {decl.name} member *value* is: one with a {json.dumps(decl.key)} key is {a(decl.present)}."""',
            "    if isinstance(value, dict):",
            f"        return {json.dumps(decl.present)} if {json.dumps(decl.key)} in value else {json.dumps(decl.absent)}",
            "    return type(value).__name__",
            "",
            "",
            *comment(decl.doc, ""),
            f"{decl.name} = Annotated[",
            f"    Union[Annotated[{decl.present}, Tag({json.dumps(decl.present)})], "
            f"Annotated[{decl.absent}, Tag({json.dumps(decl.absent)})]],",
            f"    Discriminator({function}),",
            "]",
        ]

    def const_set(self, decl: ConstSet) -> list[str]:
        self.typing |= {"Annotated", "Union"}
        self.pydantic.add("AfterValidator")
        kinds = list(dict.fromkeys(SCALAR_TYPES[type(v)] for v in decl.values))
        union = " | ".join(kinds)
        constant = f"_{snake(decl.name).upper()}_ALLOWED"
        function = f"_check_{snake(decl.name)}"
        literals = ", ".join(repr(v) for v in decl.values)
        return [
            f"{constant}: tuple[{union}, ...] = ({literals},)",
            "",
            "",
            f"def {function}(value: {union}) -> {union}:",
            f'    """Accept only the values the contract allows, keeping their JSON type."""',
            f"    if not any(type(value) is type(allowed) and value == allowed for allowed in {constant}):",
            f'        raise ValueError(f"must be one of {{{constant}!r}}, got {{value!r}}")',
            "    return value",
            "",
            "",
            *comment(decl.doc, ""),
            f"{decl.name} = Annotated[Union[{', '.join(kinds)}], AfterValidator({function})]",
        ]

    def alias(self, decl: Alias) -> list[str]:
        return [*comment(decl.doc, ""), f"{decl.name} = {decl.target.name}"]

    def declaration(self, decl: Decl) -> list[str]:
        if isinstance(decl, Struct):
            return self.struct(decl)
        if isinstance(decl, StringEnum):
            return self.string_enum(decl)
        if isinstance(decl, TupleType):
            return self.tuple_type(decl)
        if isinstance(decl, TaggedUnion):
            return self.tagged_union(decl)
        if isinstance(decl, PresenceUnion):
            return self.presence_union(decl)
        if isinstance(decl, ConstSet):
            return self.const_set(decl)
        return self.alias(decl)

    def render(self, title: str) -> str:
        body: list[str] = []
        for decl in self.module.decls:
            if body:
                body += ["", ""]
            body += self.declaration(decl)
        if any(isinstance(d, Struct) for d in self.module.decls):
            self.base.add("SpecModel")
        head = [f'"""{title}', "", f"Generated by tools/generate.py from {', '.join(self.module.sources)}. Do not edit.", '"""', ""]
        imports: list[str] = []
        if self.typing:
            imports.append(f"from typing import {', '.join(sorted(self.typing))}")
            imports.append("")
        if self.pydantic:
            imports.append(f"from pydantic import {', '.join(sorted(self.pydantic))}")
            imports.append("")
        local: list[str] = []
        if self.base:
            local.append(f"from ._base import {', '.join(sorted(self.base))}")
        for ref in self.module.externals():
            local.append(f"from .{ref.module} import {ref.name}")
        imports += local
        exports = ", ".join(json.dumps(d.name) for d in self.module.decls)
        return "\n".join([*head, *imports, "", f"__all__ = [{exports}]", "", "", *body]) + "\n"


def snake(name: str) -> str:
    out = ""
    for index, char in enumerate(name):
        if char.isupper() and index:
            out += "_"
        out += char.lower()
    return out


BASE = '''"""Base class of the generated models.

Generated by tools/generate.py. Do not edit.
"""

from typing import Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

#: A JSON integer within the signed 64-bit range the schemas allow, as in the Rust and Java types.
Int64 = Annotated[int, Field(ge=-(2**63), le=2**63 - 1)]


def as_tuple(value: Any) -> Any:
    """A JSON array as a tuple, so that strict validation accepts it for a fixed-length array."""
    return tuple(value) if isinstance(value, list) else value


class SpecModel(BaseModel):
    """A contract object: strict types, unknown properties kept, unset fields omitted on output."""

    model_config = ConfigDict(extra="allow", strict=True, populate_by_name=True, allow_inf_nan=False)

    #: Wire names of optional fields that are omitted, never null.
    omit_when_unset: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="before")
    @classmethod
    def _reject_null_for_omitted_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            nulls = sorted(k for k in cls.omit_when_unset if k in data and data[k] is None)
            if nulls:
                raise ValueError(f"{cls.__name__}: omit {', '.join(nulls)} instead of sending null")
        return data

    @model_serializer(mode="wrap")
    def _drop_none_for_omitted_fields(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            for name, info in type(self).model_fields.items():
                wire = info.alias or name
                if wire in self.omit_when_unset:
                    for key in (wire, name):
                        if key in data and data[key] is None:
                            del data[key]
        return data

    def to_wire(self) -> dict[str, Any]:
        """The JSON object: wire names, only the fields that were set, unknown properties kept."""
        data = self.model_dump(mode="json", by_alias=True, exclude_unset=True)
        if not isinstance(data, dict):
            raise TypeError(f"{type(self).__name__} serialised to {type(data).__name__}, expected a dict")
        return data

    def to_json(self) -> str:
        """``to_wire`` as JSON text."""
        return self.model_dump_json(by_alias=True, exclude_unset=True)
'''


def emit(modules: list[tuple[Module, str]], version: str, out: Path) -> dict[Path, str]:
    files: dict[Path, str] = {out / "_base.py": BASE, out / "py.typed": ""}
    names = sorted(module.name for module, _ in modules)
    for module, title in modules:
        files[out / f"{module.name}.py"] = Emitter(module).render(title)
    init = [
        f'"""pydantic types for the PerfSage shared contracts, generated from perfsage-spec {version}.',
        "",
        "The types check shape (fields, JSON types, closed enums, union tags). Value constraints such",
        "as patterns, formats and minimums are enforced by the JSON Schemas.",
        "",
        "Generated by tools/generate.py. Do not edit.",
        '"""',
        "",
        f"from . import {', '.join(names)}",
        "from ._base import SpecModel",
        "",
        f'__version__ = "{version}"',
        f"__all__ = [{', '.join(json.dumps(n) for n in ['SpecModel', '__version__', *names])}]",
    ]
    files[out / "__init__.py"] = "\n".join(init) + "\n"
    return files
