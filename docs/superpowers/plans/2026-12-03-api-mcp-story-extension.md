# Story API MCP Implementation Plan

**Goal:** Implement user-authorized remaining story tools/routes with the three explicit exclusions.
**Spec:** ../specs/2026-12-03-api-mcp-story-extension.md
**Architecture:** Existing Platform mixes focused evidence, workflow and field operations modules; contracts drive MCP and REST. Private Scene actions implement virtual isolation/replacement. Existing data engine integrates effective readings and energy.

- [x] Evidence tools, historical search, daily review, optimizer ranking, event routing. Agent backend_source owns evidence_tools.py, watch_events.py and dedicatedtests.
- [x] Simulated vendor tickets, isolation lifecycle, module repair and reports. Agent backend_workflow owns workflow_tools.py and dedicatedtests.
- [x] Field resources, startup weather checks, public forecast normalization. Agent generator owns field_ops.py and dedicatedtests.
- [x] Root: tool schemas/roles, REST routes, service integration, Scene/data repair effects, checkpoint/reset table compatibility, regression fixtures, exports/docs.
- [x] Root: targeted red/green, full108 passing regressions and actual main/partial story loops completed; role escalation, future evidence, retries, planned-outage suppression and original-target repair verification checked. No Git repo exists; original bundles/unrelated work preserved.

Final evidence: backend/STORY-TOOLS-VALIDATION.md. All35 tool examples exported and schema-validated. The external autonomous agent runtime is not owned by this repository; no paid model or real vendor call was made.

Authorization already explicit. No further design approval step. No actual messages to vendors or paid model calls.
