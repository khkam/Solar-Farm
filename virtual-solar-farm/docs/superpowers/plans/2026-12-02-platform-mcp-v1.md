# Virtual Solar Farm Platform MCP v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Deliver the approved data-backed platform, all 23 role-isolated MCP tools, and the inspection/cleaning/verification loop for a LAN-connected external OpenAI agent.

**Architecture:** One FastAPI process mounts three official MCP SDK HTTP applications and REST/SSE adapters over shared services. SQLite holds published telemetry and transactional business state. Immutable file history is replayed through a private scenario component whose completed actions affect subsequent observations.

**Tech Stack:** Python, FastAPI/Pydantic, official MCP Python SDK, SQLite stdlib, existing numpy-based simulator; pytest and OpenAI Agents SDK for verification.

**Spec:** `docs/superpowers/specs/2026-12-02-platform-mcp-v1-design.md` (approved by user 2026-12-02).

## Global Constraints

- Exactly 23 tools, roles PE/Ops/Mgr = 18/13/16; no tuning or truth tools.
- Business time is simulated; Asia/Kuala_Lumpur output, epoch seconds in storage, five-minute samples.
- Threshold 0.85 for six contiguous eligible points; recovery 0.9 for six contiguous eligible points.
- Raw history immutable; no observations after sim_now exposed; history <=48 points per response.
- Ordinary cleaning approved by AI mgr; all-plant power control requires human.
- No production agent runtime or 3D rewrite. LAN defaults, role credentials, configurable paths/port.
- No existing Git repository: do not initialize Git or create worktrees solely for this task. Track progress here; no commits are possible until a repository exists.
- Execute inline under the user's implementation authorization; external data and actual second-computer tests remain explicit handoff dependencies.

## Review Focus

1. Partial/repeated cleaning must affect only treated strings, never cure another fault or double output.
2. Fast-forward, restart, pause and end-of-data must preserve task timing, energy and idempotency.
3. Forged identity and mgr access to human approvals must fail through both REST and MCP.
4. Future rows and full-day KPIs must not leak through any query or summary.
5. Gaps, nulls and non-comparable periods cannot combine into six contiguous detection/recovery points.

## File Structure

New `backend/` contains `pyproject.toml`, `.env.example`, `README.md`, `vsf_platform/`, `tests/`, `examples/`, and generated `agent-tools/` contracts.

- `config.py`, `clock.py`, `store.py`: configuration, controlled time, single writer/transactions and event journal.
- `data.py`, `analytics.py`: normalization, replay publication, baselines, pure detection and bounded queries.
- `scenario.py`: private scene evidence and reversible/replayable action effects; reuses existing simulator where suitable.
- `service.py`: authorization and 23 shared business operations plus REST-only resource operations.
- `contracts.py`: strict schemas, tool descriptions, role matrix, output examples.
- `app.py`, `__main__.py`: FastAPI routes, MCP mounting/auth, workers and CLI.
- `examples/connect_agent.py`, `examples/check_connection.py`, `examples/demo_loop.py`: SDK handoff, free protocol check and deterministic tool integration demonstration.

### Task 1: Runtime, configuration and persistent state

**Files:** backend packaging; `config.py`, `clock.py`, `store.py`; `tests/test_state.py`.

**Interfaces:** `Settings.from_env()`, `SimClock.now()/advance()/set()`, `Store.read()/write()/transaction()`, persistent events with seq. Only the clock uses elapsed real monotonic time.

- [x] Write failing tests for pause/advance, persistence, transaction rollback and event sequence.
- [x] Run these tests and observe the expected missing-module failures.
- [x] Implement minimal settings, clock and SQLite writer. Store state changes and events atomically.
- [x] Verify the focused tests pass and restart preserves state.

### Task 2: Historical input, observations and fixed analytics

**Files:** `data.py`, `analytics.py`; `tests/test_data.py`; reference-input generation helper.

**Interfaces:** `HistorySource.rows(start,end)`, `publish_until(ts)`, `evaluate(rows)->list[dict]`, shared effective-observation accessors. The database has only published points; future source rows stay outside query tables.

- [x] Test future exclusion, nullable comm-loss values, normalization, duplicate import and incomplete current-day totals.
- [x] Test exact 0.85 / 0.9 boundaries, six contiguous five-minute timestamps, gaps and midnight boundaries.
- [x] Implement streamable CSV/GZIP import and resource topology, fixed metrics and daily baseline caching.
- [x] Verify 90-day coarse queries and >31-day fine-query rejection.
- [x] Run the built-in demo history regression: expected INV-05 PV14 and INV-09 PV7-12 only, detection 29 Nov 10:25, approximately 61 kWh loss on 28 Nov.

### Task 3: Scene evidence and action-responsive readings

**Files:** `scenario.py`; `tests/test_scenario.py`.

**Interfaces:** `inspection(targets,at)`, `apply_clean(targets,completed_at,action_id)`, `apply_limit(...)`, `effective_rows(...)`. Private scene inputs are inaccessible through service queries.

- [x] Test soiling versus shading/connector damage, action completion visibility, partial targets and duplicate action IDs.
- [x] Implement removal of only the scene's known removable loss; reuse simulator physics/reference factors, preserve other faults and the immutable base.
- [x] Recompute affected current/power and integrate energy changes into inverter, meter and plant views from completion onward.
- [x] Verify no-action parity, consistent history/KPI/live views and deterministic restart/reset. Missing scene evidence returns a clear unsupported capability rather than fabricated inspection findings.

### Task 4: Shared services, tasks, approvals and events

**Files:** `service.py`; `tests/test_services.py`.

**Interfaces:** `Platform.call(role,tool,args)->Envelope`, `Platform.advance_to(ts)`, REST resource helpers. All routes and tools consume the same service API.

- [x] Test all 23 operations, role matrix, exact resource IDs, pagination, time bounds and invalid arguments.
- [x] Test idempotency key/body conflicts, asset reservations, cancellation/failure, task progress and approval expiry at 120 simulated minutes.
- [x] Implement incidents, steps, handoffs, tasks, commands, approvals and persistent audit events; no scripted agent decisions.
- [x] Verify mgr cannot approve human all-plant controls or spoof another identity; unsupported ESS/single-inverter/crew operations remain not_supported.
- [x] Verify clean cost = RM50/string and benefits use observed data, including null/zero benefits.
- [x] Run deterministic API-level loop, wrong-diagnosis case and fast-forward/restart checks.

### Task 5: Strict contracts, REST, MCP and SDK compatibility

**Files:** `contracts.py`, `app.py`, `__main__.py`, `agent-tools/*`; `tests/test_protocol.py`.

**Interfaces:** `create_app(settings)->FastAPI`, authenticated `/api/v1`, `/mcp/pe`, `/mcp/ops`, `/mcp/mgr`, persistent `/api/v1/events` with reconnect seq.

- [x] Write failing HTTP/protocol tests for exact tool counts, schema constraints, missing/wrong credentials and equivalent REST/MCP envelopes.
- [x] Implement official SDK Streamable HTTP mounts with application lifespan handling and role validation per HTTP request.
- [x] Add MD's REST-only routes, bounded-history responses, SSE heartbeat/reconnect and protected operator controls.
- [x] Export OpenAI function-tool JSON, roles and examples from the actual tool declarations; recursively validate strict nullable schemas.
- [x] Connect through the real OpenAI Agents SDK MCP client, list tools and call them without a paid model request. Check model invocation only if a user-configured API key is available and intended.

### Task 6: Handoff, integration verification and final review

**Files:** README, `.env.example`, examples, data handoff notes; update progress and spec status.

- [x] Document Windows/LAN startup, separate API/MCP credentials, data mapping, scene facts, reset, task/approval policies and external-agent event routing.
- [x] Run all focused tests, full reference replay and end-to-end HTTP/MCP loop; retain measured results and limitations.
- [x] Run a 90-day input/query check and verify all 23 schemas and OpenAPI paths.
- [x] Use a fresh code reviewer as required by the development review skill; resolve findings and rerun affected checks.
- [x] Report completed local validation separately from unavailable formal data, paid model integration and second-computer network testing.

## Self-review

Each spec section is assigned above: topology/time/analytics to Tasks 1-2, action feedback to Task 3, business state/security to Task 4, transports/contracts to Task 5, data/provider/agent handoff to Task 6. All five review-focus failure classes have explicit tests in their owning task. New library versions and MCP ASGI APIs are inspected before implementation rather than assumed.
