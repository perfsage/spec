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
