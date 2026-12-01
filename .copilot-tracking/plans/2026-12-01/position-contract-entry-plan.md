# RPI Plan: Position contract entry

## Task Metadata

Task ID and slug: `position-contract-entry`. Date: 2026-12-01.

## Executive Summary

Allow adding and editing positions from either an OCC identity or underlying, expiry, side and strike. Share validation between preview and save; improve the form with distinct contract, holding and rule sections. Detailed planning complete; standard critique passed.

### What You May Not Know

OCC identity does not include quantity or paid premium, nor prove listing availability. Existing standard-long-option restrictions remain.

## Phase Checklist

### Before

```mermaid
flowchart LR
  F["Position form · changed P02"] -->|submits duplicate identity| W["Form handler · changed P01"]
  W -->|validates| M["Position model · changed P01"]
  classDef changed stroke-width:3px
  class F,W,M changed
```

### After

```mermaid
flowchart LR
  F["Position form: selects source · changed P02"] -->|submits source| W["Form handler: resolves source · changed P01"]
  J["Progressive preview · new P02"] -->|reads fields| F
  J -->|requests preview| W
  W -->|validates| M["Shared contract identity and Position · changed P01"]
  classDef changed stroke-width:3px
  classDef new stroke-dasharray:6 4,stroke-width:2px
  class F,W,M changed
  class J new
```

<!-- rpi:phase id=P01 -->
### [x] P01: Establish shared identity resolution

Goals: Either representation yields the same persisted validated position.
Dependencies: None.
Changes in the map: Shared contract identity and form handler.

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Resolve and validate contract identity

Goals: Complete missing identity fields and reject invalid or inconsistent representations.
Requirements: FR-001, FR-002, NFR-001.
Details: Keep canonical compact identities; accept standard padded-root input and lowercase. Preserve legacy mismatch rejection. Bound dates to 2000-2099 and strikes to positive exact thousandths within eight encoded digits. Use one identity model for Position and authenticated CSRF-protected preview. Explicit form mode determines authoritative inputs; missing mode supports legacy submissions.
References: [src/swings/models.py](../../../src/swings/models.py), [src/swings/web.py](../../../src/swings/web.py); research C1-C2, C4-C5.
Dependencies: None.

<!-- rpi:phase id=P02 -->
### [x] P02: Deliver clear bidirectional entry

Goals: Users can enter one representation, inspect the resolved contract and save with or without JavaScript.
Dependencies: P01.
Changes in the map: Position form and progressive preview.

<!-- rpi:task id=P02-T01 -->
#### [x] P02-T01: Enhance the form and preview

Goals: Clear source choice, populated derived fields, useful live preview and grouped holding/rule inputs.
Requirements: FR-001, FR-003, NFR-001, NFR-002.
Details: Self-hosted JavaScript calls shared server preview; ignore stale responses, show incomplete/invalid states without stale success, and keep errors explicit. Selected source remains authoritative without JavaScript. Do not lose entered values on save validation errors. Add accessible legends, labels and live status, responsive layout and an optional collapsed rule section.
Guidance: POST `/positions/identity` accepts form data with session CSRF and `identity_source`; returns the canonical `ContractIdentity` JSON or 400 JSON `error`.
References: [src/swings/templates/position.html](../../../src/swings/templates/position.html), [src/swings/static/style.css](../../../src/swings/static/style.css); research C3-C5.
Dependencies: P01-T01.

<!-- rpi:phase id=P03 -->
### [x] P03: Establish correctness and regression evidence

Goals: Verify both entry directions and existing position lifecycle.
Dependencies: P01, P02.
Changes in the map: Tests exercise form, handler and shared model.

<!-- rpi:task id=P03-T01 -->
#### [x] P03-T01: Validate contract entry end to end

Goals: Demonstrate canonical persistence, guarded invalid inputs and working browser interactions.
Requirements: FR-001 through FR-003, NFR-001, NFR-002.
Details: Existing test ownership stays in `tests/test_state.py` (model/persistence) and `tests/test_web.py` (routes and lifecycle); no removals, maximum six added test functions with parameterization. Cover semantic round-trips and regression persistence/edit behavior. Run `.venv/bin/pytest tests/test_state.py tests/test_web.py`, `.venv/bin/ruff check src tests`, `.venv/bin/mypy src`; browser check both modes, edit, invalid identity and no-JavaScript save. No generated targets; canonical assets are template/CSS/JS. Escalate to full pytest only if inheritance changes require broader assurance.
References: [tests/test_state.py](../../../tests/test_state.py), [tests/test_web.py](../../../tests/test_web.py), [pyproject.toml](../../../pyproject.toml).
Dependencies: P01-T01, P02-T01.

## User Decisions and Requirements

Confirmed user direction: do not require both representations of contract identity. Improve the basic position-entry UX. Agent-owned planning under autopilot; no unresolved material decisions or additional human-review requirement.

## Planning Readiness and Next Step

Full-plan Implementation complete; all task markers checked, standard critique Complete / Pass, no findings or blockers. Review eligible.

## Scope and Non-Goals

Position model, form processing, template and assets, directly related tests. No provider lookup, deployment, dependency changes or application-wide redesign.

## Sources

[.copilot-tracking/research/2026-12-01/position-contract-entry-research.md](../../research/2026-12-01/position-contract-entry-research.md), C1-C6.
No BRD, PRD or ADR in repository docs; user request governs requirements.

## Critique Disposition

Standard, first-task default; Complete / Pass, zero findings. Output: [.copilot-tracking/reviews/plans/2026-12-01/position-contract-entry-plan-critique.md](../../reviews/plans/2026-12-01/position-contract-entry-plan-critique.md).

## Functional Requirements

FR-001: Either OCC identity alone or complete contract details suffice for add and edit; holding inputs remain manual.
FR-002: Canonical identity is consistent, real-date-valid and exactly encodable; malformed, adjusted and conflicting legacy input is rejected.
FR-003: Form provides source choice, generated/populated preview and retained inputs on errors.

## Non-Functional Requirements

NFR-001: Offline operation, no-JavaScript saving, existing CSRF/authentication, CSP and persisted schema remain intact.
NFR-002: Labeled keyboard-operable controls, live error/status messaging, responsive layout and existing alert behavior remain intact.

## Risks and Open Questions

P02-T01: async preview races must not overwrite newer input; a selected-source payload and generation guard resolve this.
P01-T01: two-digit years are ambiguous; supported range explicitly 2000-2099 rather than system-dependent pivot.

## Artifact Self-Check

Bounded scope and requirements, task dependencies, test ownership and source evidence recorded. No unresolved material choices.

## Handoff

Implementation recorded in [.copilot-tracking/changes/2026-12-01/position-contract-entry-changes.md](../../changes/2026-12-01/position-contract-entry-changes.md). Continue automatically to Review.

## Follow-Up Items

None.
