# Dummy Data v2 Implementation Plan

> For agentic workers: use superpowers:subagent-driven-development or executing-plans. Approved requirements are in the linked spec.

**Goal:** Align generator acceptance and backend for the approved main/partial demo.
**Architecture:** Read-only SQLite source feeds existing bounded publication and effective-data engine; daily historical references separated from realtime comparisons; offline checkpoint is the authoritative replay snapshot.
**Tech Stack:** Python 3.12, numpy, SQLite, existing FastAPI/MCP backend.
**Spec:** ../specs/2026-12-02-dummy-data-v2.md

## Global Constraints
Preserve input files and unrelated work. No existing Git repository was found; changes are made in place, without fabricated commits/worktrees. No live external messages or paid model runs. All times MYT. User approved implementation; no further design approval is needed.

## Review Focus
- Gaps or normal samples must break six-point runs.
- Missing historical coverage must not silently become a valid day.
- Unavailable forecasts/revenue must not permit autonomous approval.
- Source future rows and branch/truth fields must not escape APIs.
- Restoring checkpoints must preserve source identity and reject active-service misuse.

## Tasks
- [x] 1. Generator and acceptance: modify vsf-dummy-data/gen/generate.py, validate.py, overlay.py; add tests for median/P90, contiguous samples, main/partial, SOC. Generate into a new output folder and run validation; preserve old bundle.
- [x] 2. Backend source and baseline: modify backend/vsf_platform/data.py and scenario.py; add SQLite reader module and baseline helper as needed. Test SQLite mapping, read-only source, 14-day median/P90, minimum coverage, branch behavior, no future API leakage.
- [x] 3. Backend approvals/checkpoint: service.py, __main__.py, config/app/contracts as needed. Test <=RM300 AND 30-day projected benefits >= cost, human escalation, snapshot identity and restore; add optimizer/realtime baseline support within demo scope.
- [x] 4. Integration: run focused tests and full backend suite, actual new bundle acceptance, main/partial flow. Update READMEs with exact startup and checkpoint instructions; record remaining external-runtime limitations.

For each task, write a meaningful regression before implementation, observe failure, implement, and run targeted tests. Review completed tasks and final integration independently. No installation or schema assumption without checking existing environment.

