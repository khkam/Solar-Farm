# SDD ledger — plan: docs/superpowers/plans/2026-12-02-platform-mcp-v1.md

- Spec approved by user 2026-12-02. Execute inline with TDD and one independent final review.
- Ruling: no Git repository exists, so worktree/commit-based helper scripts cannot apply. Keep new backend code in backend/ and this durable ledger; leave existing source intact. Cost if wrong: no Git rollback until the user initializes version control.
- Ruling: implementation is already authorized by approval of the concrete design. Continue without another execution-method approval. Use executing-plans inline, not implementer subagents.
- Pre-flight T1→T2: Store transactions and simulated clock feed publication; timestamps are integer epoch seconds throughout.
- Pre-flight T2→T3: immutable source rows and effective published observations are distinct; all API reads consume the latter.
- Pre-flight T3→T4: action journal keys and completion times must be persistent and idempotent.
- Pre-flight T4→T5: Platform.call(role,tool,args) is the single authorization and business boundary; HTTP and MCP pass verified roles.
- Pre-flight T5→T6: contracts are exported from registered schemas; SDK tests use the same HTTP endpoints.
- Task 1: in progress. Bundled Python 3.12.14 available; system python alias unusable. Preparing a workspace virtual environment using bundled numpy/pandas.
- Task 1: complete — test_state.py RED (missing package), then GREEN (2 passed). Fixed Windows SQLite reader handles using explicit closing; the failing rollback/persistence test covered it.
- Task 2/3: in progress — data/scenario tests RED then GREEN (6 additional tests), including no-future CSV publication, contiguous detection, partial cleaning, wrong-cause behavior and energy integration from completion. Full reference qualification running.
- Task 4: in progress — test_services.py RED then GREEN (4 passed), including the full tool loop, idempotency, role spoofing, human approvals and expiry.
- Task 5: in progress — test_protocol.py RED then GREEN (3 passed) through actual OpenAI Agents SDK on loopback. HTTP/network tests require sandbox escalation: Python asyncio socketpair was blocked inside the sandbox before application startup. No paid model requests made. Three upstream MCP v1 deprecation warnings remain informational.
- Ruling: official maintained MCP SDK 1.30.0 is pinned with Agents SDK 0.26.2 for reproducibility. Do not silently upgrade major versions. Cost if wrong: later SDK updates may require an explicit migration.
- Ruling: bulk cold import publishes only rows up to sim_now inside one transaction to avoid a disk flush per historical sample. Live publication remains incremental and transactional.

## Final handoff — 2026-12-02

- Tasks 1–6 complete locally. New implementation is in backend/; existing simulator and frontend source preserved. No Git repository exists, so the finishing workflow ends with files retained in place; no branch/merge menu applies.
- Final full command: backend/.venv/Scripts/python.exe -m pytest -q → **40 passed**, 3 upstream transport deprecation warnings, 22.39 seconds. Includes real local HTTP/MCP/SSE, all-role SDK discovery and calls, 90-calendar-day bounded queries, replay end, restart, transaction failure/rollback, reset, wrong cause and partial cleaning.
- Real OpenAI Agents SDK client verified PE/Ops/Mgr = **18/13/16**. No paid model invocation and no API key read for verification. Exported tools + role matrix + **23 real response examples** validate against current strict schemas; OpenAPI contains 34 documented paths.
- Built-in reference replay: INV-09 PV07–12 first trigger **2026-11-29 10:25 +08**, 28 Nov loss **61.23 kWh**, daily ratios26–29 **.967/.910/.853/.803**. Source-only verification elapsed41.09s.
- Deterministic demo_loop completed inspection→RM300 cleaning approval→completion→six-point recovery at11:10→incident resolution; all23 example paths succeeded. This is an integration script, not an autonomous AI acceptance test.
- Independent read-only reviewer found four Important issues: missing-data command verification; stale-day plant KPI labeling; REST incident retry duplication; anomaly merge window anchored to observation start. Each reproduced RED and passed after correction. Reviewer final assessment: no unresolved Critical/Important issues for reviewed scope.
- Reviewer declined to judge formal data capacity/compatibility, actual other-PC networking, paid reasoning/autonomy, frontend/physical devices, and concurrently completed reset/docs/importer validation. Executor ruling: first four remain explicit external handoff dependencies/out of scope; remaining local pieces are implemented and covered by final tests/docs. No declined item silently counted as verified.
- Additional executor checks fixed input topology validation, archived alarm timing, from/to aliases, routine/event/audit coverage, in-memory rollback after failed ticks, and explicit end-of-data reporting.
- Storage ruling: indexed telemetry and business JSON payloads share the single SQLite writer. Public API fields follow the MD; database JSON internals are not a promised SQL interface. Cost if wrong: a future direct-SQL consumer would need a migration or views.
- Packaging verified via editable install. Codex sandbox temp paths with braces caused an upstream setuptools expansion failure; workspace var/build-temp resolved the build without application changes. CLI init/help/export validated; credentials generated locally without printing values. Server is not left running.
- Handoff: backend/README.md, .env.example, examples/{check_connection,connect_agent,watch_events,demo_loop,verify_reference}.py, agent-tools/*.json. Formal data adapter currently expects flat FusionSolar CSV; nested normalized JSON requires a mapping when actual data arrives. All raw input remains read-only.
- 90-day qualification uses sparse five-minute samples across90 natural days, not full12-inverter/optimizer volume. No claim of full formal-dataset performance or actual two-computer connectivity.
