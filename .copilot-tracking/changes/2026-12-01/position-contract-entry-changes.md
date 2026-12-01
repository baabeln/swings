# RPI Changes: Position contract entry

## Metadata

Task ID: `position-contract-entry`. Date: 2026-12-01.
Related plan: [.copilot-tracking/plans/2026-12-01/position-contract-entry-plan.md](../../plans/2026-12-01/position-contract-entry-plan.md).

## Execution Status

Complete; full-plan scope. Completed: P01-P03 and P01-T01/P02-T01/P03-T01. Remaining: none.

## Execution Summary

Both identity entry paths now work for adding and editing positions with one authoritative source, shared validation and persistent canonical identities. Browser and regression checks support all requested behavior. No blockers.

## Completed Work

### Shared identity resolution (P01-T01)

[src/swings/models.py](../../../src/swings/models.py) now derives either representation, normalizes OCC input and validates exact encodability. [src/swings/web.py](../../../src/swings/web.py) shares the resolver between source-aware saves and authenticated previews; legacy consistency checks remain. Existing focused tests: 15 passed. New behavior tests follow in P03.

### Bidirectional position form (P02-T01)

[src/swings/templates/position.html](../../../src/swings/templates/position.html), [src/swings/static/position.js](../../../src/swings/static/position.js), [src/swings/static/style.css](../../../src/swings/static/style.css): explicit input source, automatic population and preview, separate holding section, collapsible rule settings and retained input on validation errors. Browser checks passed for add/edit, error retention, stale-response rejection, 320px reflow and saving both representations without JavaScript.

### Executable contract-entry coverage (P03-T01)

[tests/test_state.py](../../../tests/test_state.py) and [tests/test_web.py](../../../tests/test_web.py): five new parameterized/focused tests cover round-trips, exact precision and range, real-date validity, mismatches, private preview, source-aware persistence/editing and retained errors.

## Implementation-Time Plan Updates

P02-T01 guidance: use `ContractIdentity`, `_contract_identity` and POST `/positions/identity`; preview returns canonical JSON or a 400 JSON `error`. Save validation now retains form fields.

## Business Alignment

None.

## Validation Record

| Check | Scope | Status | Evidence |
|---|---|---|---|
| `.venv/bin/pytest tests/test_state.py tests/test_web.py` | Identity and routes | Passed | 41 tests |
| `.venv/bin/pytest` | Regression after model inheritance change | Passed | 131 tests |
| `.venv/bin/ruff check src tests` | Python lint | Passed | All checks passed |
| `.venv/bin/ruff format --check src tests` | Formatting | Passed | 24 files formatted |
| `.venv/bin/mypy src` | Strict typing | Passed | 15 source files |
| `node --check src/swings/static/position.js` | JavaScript syntax | Passed | Exit 0 |
| Chromium interactions | Both modes, edit, invalid identity, retained input, stale response, both no-JS saves | Passed | Isolated synthetic HTTPS app; session browser script |
| Keyboard and layout | Radio arrows, tab order, disclosure, live status semantics, 320px and dark-mode 200% zoom | Passed | Browser assertions and desktop/mobile screenshot inspection |
| `git diff --check` | Whitespace | Passed | Exit 0 |

Browser dependency and browser binary were unavailable initially; installed isolated session tooling, no project dependencies changed. An initial browser harness selector used the wrong login-button label; corrected the harness and all workflow checks passed.

## Pre-Review Reconciliation

All markers, current task context, completed-work entries, requirements and validation reconciled. Business Alignment: none (no cited BRD/PRD/ADR). Review ready; no remaining work or follow-ups.

## Blockers

None.

## Remaining Work

None.

## Follow-Up Items

None.
