package com.perfsage.spec;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.perfsage.spec.ingest.IngestHeader;
import com.perfsage.spec.ingest.IngestLine;
import com.perfsage.spec.ingest.IngestRecord;
import com.perfsage.spec.live.FrameAck;
import com.perfsage.spec.live.RunCreated;
import com.perfsage.spec.live.RunFinished;
import com.perfsage.spec.loadtest.EndRequest;
import com.perfsage.spec.loadtest.RunEnded;
import com.perfsage.spec.loadtest.RunStarted;
import com.perfsage.spec.loadtest.RunStatus;
import com.perfsage.spec.perfsageyaml.PerfsageYaml;
import com.perfsage.spec.runcontext.RunContext;
import com.perfsage.spec.runcontext.Window;
import com.perfsage.spec.signalpilotanalysis.SignalPilotAnalysis;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;

/** Every valid fixture round-trips through the generated types; shape errors are rejected. */
class RoundTripTest {
    private static final ObjectMapper MAPPER = PerfsageJson.newMapper();
    private static final Path ROOT = Path.of(System.getProperty("perfsage.spec.root", "../.."));
    private static final Path EXAMPLES = ROOT.resolve("examples");

    /** Start requests are Run Contexts; Java has no type alias, so RunContext is used directly. */
    private static final Map<String, Class<?>> CONTRACTS = new TreeMap<>(Map.ofEntries(
            Map.entry("run-context", RunContext.class),
            Map.entry("perfsage-yaml", PerfsageYaml.class),
            Map.entry("signalpilot-analysis", SignalPilotAnalysis.class),
            Map.entry("ingest", IngestLine.class),
            Map.entry("live-run-created", RunCreated.class),
            Map.entry("live-frame-ack", FrameAck.class),
            Map.entry("live-run-finished", RunFinished.class),
            Map.entry("loadtest-start", RunContext.class),
            Map.entry("loadtest-end", EndRequest.class),
            Map.entry("loadtest-started", RunStarted.class),
            Map.entry("loadtest-ended", RunEnded.class),
            Map.entry("loadtest-status", RunStatus.class)));

    /** JSON equality where numbers compare by value, so 100 equals 100.0. */
    private static final Comparator<JsonNode> NUMERIC = (a, b) -> {
        if (a.isNumber() && b.isNumber()) {
            return a.decimalValue().compareTo(b.decimalValue());
        }
        return a.equals(b) ? 0 : 1;
    };

    private static List<Path> list(Path directory) throws IOException {
        try (Stream<Path> entries = Files.list(directory)) {
            return entries.sorted().collect(Collectors.toList());
        }
    }

    /** The JSON documents in a fixture: one per line for NDJSON, none for an empty body. */
    private static List<String> documents(Path path) throws IOException {
        String text = Files.readString(path, StandardCharsets.UTF_8);
        if (path.toString().endsWith(".ndjson")) {
            List<String> lines = new ArrayList<>();
            for (String line : text.split("\n")) {
                lines.add(line.endsWith("\r") ? line.substring(0, line.length() - 1) : line);
            }
            return lines;
        }
        return text.isEmpty() ? List.of() : List.of(text);
    }

    private static JsonNode roundTrip(Class<?> type, String text) throws JsonProcessingException {
        Object typed = MAPPER.readValue(text, type);
        return MAPPER.valueToTree(typed);
    }

    @Test
    void everyContractHasAType() throws IOException {
        Set<String> directories = new TreeSet<>();
        for (Path path : list(EXAMPLES)) {
            if (Files.isDirectory(path)) {
                directories.add(path.getFileName().toString());
            }
        }
        assertEquals(directories, CONTRACTS.keySet());
    }

    @TestFactory
    List<DynamicTest> validFixturesRoundTrip() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map.Entry<String, Class<?>> contract : CONTRACTS.entrySet()) {
            for (Path path : list(EXAMPLES.resolve(contract.getKey()).resolve("valid"))) {
                String name = path.getFileName().toString();
                if (!name.endsWith(".json") && !name.endsWith(".ndjson")) {
                    continue;
                }
                tests.add(DynamicTest.dynamicTest(contract.getKey() + "/" + name, () -> {
                    for (String text : documents(path)) {
                        JsonNode original = MAPPER.readTree(text);
                        JsonNode output = roundTrip(contract.getValue(), text);
                        assertTrue(original.equals(NUMERIC, output), name + ": " + output);
                    }
                }));
            }
        }
        assertTrue(tests.size() > 30, "only " + tests.size() + " fixtures found");
        return tests;
    }

    @TestFactory
    List<DynamicTest> shapeErrorsAreRejected() throws IOException {
        JsonNode list = MAPPER.readTree(ROOT.resolve("types/rejected-fixtures.json").toFile());
        List<DynamicTest> tests = new ArrayList<>();
        for (JsonNode entry : list.get("fixtures")) {
            String relative = entry.asText();
            Class<?> type = CONTRACTS.get(relative.split("/")[0]);
            tests.add(DynamicTest.dynamicTest(relative, () -> {
                int failures = 0;
                for (String text : documents(EXAMPLES.resolve(relative))) {
                    try {
                        MAPPER.readValue(text, type);
                    } catch (JsonProcessingException expected) {
                        failures++;
                    }
                }
                assertTrue(failures > 0, relative + " parsed without error");
            }));
        }
        assertFalse(tests.isEmpty());
        return tests;
    }

    @Test
    void absentAndNullStayDistinct() throws JsonProcessingException {
        Window running = MAPPER.readValue("{\"start\":\"2026-12-22T14:00:00Z\",\"end\":null}", Window.class);
        assertEquals(Optional.empty(), running.getEnd());
        assertEquals("{\"start\":\"2026-12-22T14:00:00Z\",\"end\":null}", MAPPER.writeValueAsString(running));
        Window open = MAPPER.readValue("{\"start\":\"2026-12-22T14:00:00Z\"}", Window.class);
        assertEquals(null, open.getEnd());
        assertEquals("{\"start\":\"2026-12-22T14:00:00Z\"}", MAPPER.writeValueAsString(open));
    }

    @Test
    void nullIsRejectedWhereTheContractSaysOmit() {
        assertThrows(JsonProcessingException.class, () -> MAPPER.readValue(
                "{\"schema\":\"perfsage.run-context/1.0\",\"run_id\":\"r\",\"project\":\"p\",\"scenario\":null}",
                RunContext.class));
    }

    @Test
    void requiredFieldsAreCheckedInJava() {
        Exception error = assertThrows(NullPointerException.class, () -> new RunContext(null, "r", "p"));
        assertTrue(error.getMessage().contains("RunContext.schema"), error.getMessage());
    }

    @Test
    void scalarsAreNotCoerced() {
        String[] wrong = {
            "{\"ack\":\"1\",\"abort\":false,\"reason\":null}",
            "{\"ack\":1,\"abort\":0,\"reason\":null}",
            "{\"ack\":1,\"abort\":false,\"reason\":7}",
            "{\"ack\":1,\"abort\":false,\"reason\":true}",
            "{\"ack\":1,\"ack\":2,\"abort\":false,\"reason\":null}",
        };
        for (String text : wrong) {
            assertThrows(JsonProcessingException.class, () -> MAPPER.readValue(text, FrameAck.class), text);
        }
    }

    @Test
    void ingestLinesAreToldApartByTheSchemaKey() throws JsonProcessingException {
        assertInstanceOf(IngestHeader.class, MAPPER.readValue("{\"schema\":\"perfsage.ingest/0\"}", IngestLine.class));
        IngestLine record = MAPPER.readValue("{\"t\":1,\"e\":2,\"l\":\"a\",\"s\":true}", IngestLine.class);
        assertEquals(1L, assertInstanceOf(IngestRecord.class, record).getT());
    }

    @Test
    void projectFileVersionKeepsItsJsonType() throws JsonProcessingException {
        for (String text : new String[] {"{\"version\":0.1,\"project\":\"p\"}", "{\"version\":\"0.1\",\"project\":\"p\"}"}) {
            assertEquals(text, MAPPER.writeValueAsString(MAPPER.readValue(text, PerfsageYaml.class)));
        }
        assertThrows(JsonProcessingException.class,
                () -> MAPPER.readValue("{\"version\":\"0.2\",\"project\":\"p\"}", PerfsageYaml.class));
    }

    @Test
    void specVersionMatchesTheRepository() throws IOException {
        assertEquals(Files.readString(ROOT.resolve("VERSION")).trim(), PerfsageJson.SPEC_VERSION);
    }
}
