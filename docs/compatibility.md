# Compatibility matrix

As of 2026-12-22. Versions are the first release expected to support the contract, taken from the PerfSage 2027 roadmap.

Status: **Planned** (not built), **In development** (built or being built, not released), **Released**. Move a row to Released only when that product's CI validates against this repository.

| Contract | Producer | Consumer | Status |
|---|---|---|---|
| `perfsage.run-context/1.0` | Reveal CLI 2.1 | Reveal server 2.1 | Planned |
| `perfsage.run-context/1.0` | Reveal Listener for JMeter 1.0 | Reveal server 2.4 | Planned |
| `perfsage.run-context/1.0` | Reveal CLI, Reveal Listener | SignalPilot (load-test mode) | Planned |
| `perfsage.yaml` 0.1 | User | Reveal 2.1 | Planned |
| `perfsage.yaml` 0.1 | User | SLO Reporter | Planned |
| `perfsage.yaml` 0.1 | User | SignalPilot | Planned |
| `perfsage.yaml` 0.1 | User | JMeter MCP | Planned |
| `perfsage.signalpilot.analysis/1.0` | SignalPilot >= 1.1 | JMeter MCP >= 0.3 | Producer in development, consumer planned |
| `perfsage.signalpilot.analysis/1.0` | SignalPilot >= 1.1 | Reveal 2.3 (server panel) | Producer in development, consumer planned |
| `perfsage.ingest/0` (live frames) | Reveal Listener for JMeter 1.0 | Reveal server 2.4 | Producer in development, consumer planned |
| `perfsage.ingest/0` (live frames) | `reveal-locust`, `reveal watch` | Reveal server 2.4 | Planned |
| `perfsage.ingest/0` (files) | Ingest adapters ([good-first-adapters.md](good-first-adapters.md)) | Reveal (release not yet scheduled) | Planned |
| `perfsage.live.run-created/0`, `frame-ack/0`, `run-finished/0` | Reveal server 2.4 | Reveal Listener for JMeter 1.0 | Consumer in development, producer planned |
| `perfsage.live.run-created/0`, `frame-ack/0`, `run-finished/0` | Reveal server 2.4 | `reveal-locust`, `reveal watch` | Planned |
| `perfsage.loadtest.start/0`, `end/0` | Reveal Listener for JMeter 1.0 | SignalPilot load-test mode (`signalpilot ui`) | In development |
| `perfsage.loadtest.started/0`, `ended/0`, `status/0` | SignalPilot load-test mode (`signalpilot ui`) | Reveal Listener for JMeter 1.0 | In development |

"In development" for the v0 protocols means code on an unreleased branch calls or serves the endpoint as of 2026-12-22; none of those branches runs `tools/conform.py` yet.
