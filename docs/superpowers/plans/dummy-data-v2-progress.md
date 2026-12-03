# Dummy Data v2 implementation ledger

Plan: 2026-12-02-dummy-data-v2.md

- Requirements approved in chat; v2 spec captures them. No additional permission needed for reversible local implementation.
- No Git repository exists in workspace or virtual-solar-farm. Worktrees and commits therefore do not apply; preserve original out/ and generate out-v2/.
- Task 1 assigned generator: generator, reference overlay, acceptance, new data bundle.
- Task 2 assigned backend_source: source adapter, observed baselines, physical Scene.
- Task 3 assigned backend_workflow: economic approval, checkpointer, daily review and realtime comparison support.
- Root owns integration verifier, documentation and final review.
- Baseline suite launched before changes. Result pending.
- The original sandbox suite stalled in Windows asyncio loopback initialization; stopped it and verified HTTP/MCP tests using approved local-loopback escalation.
- External agent runtime is not part of current repo. Checkpoint integration must explicitly carry external state or report that dependency; no fabricated past agent work.

- Task 1 complete: fresh generator acceptance exit0, unittest5/5, deterministic full DB byte hashes match second generation. Reference overlay main/partial cumulative energy verified.
- Task 2 complete: read-only bundle adapter, causal known-anomaly exclusion, 14-day median/P90, same-time references, bounded old history and weather selection. Targeted source/data/scene tests19/19.
- Task 3 complete: economic approval including decision-time legacy guard, safe offline checkpoint with external companion contract, daily optimizer evidence, partial target recovery, authenticated baseline/history read routes.
- Task 4 integration complete: actual full-bundle main/partial tools exit0; first anomaly10:25, recovery11:15, main6recovered/partial4recovered2remaining. Evidence in docs/dummy-data-v2-validation.md and backend/var/verification-v2/.
- Ruling: 30-day forecast applies latest six observed baseline deficits to prior-day observed healthy comparable energy, falling back to prior-day losses when unavailable. Reason: yesterday's13%deficit underestimates today's20%; explicit assumptions and no future-data access. Risk: stationary weather/full-removal assumptions are projections, not guaranteed revenue.
- Final review fixed missing/stale/curtailed plant PR comparison, future historical outcomes, weather branch selection before LIMIT, and legacy Manager approvals without economic evidence. Final frozen-code full suite: 77 passed, 3 upstream SDK deprecation warnings, exit0,36.66s. No required local implementation checks remain.
