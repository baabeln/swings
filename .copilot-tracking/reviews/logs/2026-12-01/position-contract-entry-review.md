# Review: Position contract entry

## Executive Summary

Review execution Complete for full-plan P01-P03. Assessed outcome: Defects found. Both identity paths work and the supplied checks pass; one Medium source-switch draft-loss defect remains (RV-001).

## What You May Not Know

Contract conversion is deterministic and offline; listing existence is not checked. Quantity and paid premium remain manual.

## Findings and Proposed Routes

### RV-001 [Medium]: Switching input source discards unfinished entries

The form clears every derived field in `position.js`, `updateIdentity`. Switching from partly entered details to OCC and back therefore erases the original details before a valid identity has been resolved. Switching twice while preview is pending has the same effect.

Related scope: P02-T01, FR-003 (clear bidirectional entry), NFR-002 (preserved UX).
Expected: changing source should retain entered work unless a valid opposite representation supersedes it.
Observed evidence: `updateIdentity` unconditionally sets every non-source field to an empty string on each mode change, then discovers incomplete source input.
Impact: users must re-enter unfinished contract details during ordinary source selection.
Resolution condition: partially entered details and unresolved OCC text survive source changes, while validated newly decoded/generated values remain usable; stale-response protection and both saves still pass.
Proposed destination: later `rpi-implement` in one distinct child task, retaining the existing approved scope.
Smallest next action: retain source drafts and cover partial/pending source switches in Chromium.

## Parent Decision Record

### Current Disposition

Based on RD-001 through RD-009: agent-owned; walkthrough skipped-auto; Review execution Complete. Original assessment found RV-001; it is now resolved by child implementation and regression evidence. Final session outcome Conformant, with the explicit limit that child changes were validated but not reviewed. No required follow-ups or user decision remain.

### Decision History

| Event | Subject | Source | Status/value | Destination | Owner | Rationale |
|---|---|---|---|---|---|---|
| RD-001 | Participation | Current autopilot authorization | agent-owned | Review | Parent | Automatic session; no retained decisions |
| RD-002 | Walkthrough | Parent | skipped-auto | None | Parent | Agent-owned decision participation |
| RD-003 | RV-001 route | Parent | accepted | Child implementation | Parent | Source-switch loss is in-scope and directly correctable |
| RD-004 | Execution | Parent | Complete | Follow-up | Parent | Entire supplied material boundary compared once |
| RD-005 | Outcome | Parent | Defects found | Follow-up | Parent | RV-001 remains; do not claim acceptance before correction |
| RD-006 | Continuation | Parent | selected | contract-entry-drafts | Parent | Required RV-001; child state `.copilot-tracking/rpi-sessions/2026-12-01/position-contract-entry/contract-entry-drafts-state.json`; child plan/changes use `contract-entry-drafts`; research reused; no new critique or Review |
| RD-007 | RV-001 resolution | Parent | resolved | None | Parent | Child changes `.copilot-tracking/changes/2026-12-01/contract-entry-drafts-changes.md`; browser regression failed before correction and passed afterward, including draft preservation, pending switches and valid-conversion precedence |
| RD-008 | Outcome | Parent | Conformant | None | Parent | All session criteria supported by root checks and child runtime evidence; child was validated but not reviewed, per recorded skip |
| RD-009 | Session acceptance | Parent | complete | Stop session | Parent | Both add/edit entry directions, authoritative validation, error/draft retention, offline/no-JS persistence, regression and keyboard/layout evidence current; no required findings remain |

## Validation Evidence

Changes record contains 41 focused tests, 131 full-suite tests, lint, formatting, strict typing, JS syntax and actual Chromium interaction evidence.

## Risks, Blockers, and Residual Work

Completion blocker: RV-001 requires a bounded in-scope correction. No unrelated residual work.

## Review Record

### Scope and Evidence

Task ID: position-contract-entry. Date: 2026-12-01.
Scope: full task P01-P03; standard (default). Execution: Complete.
Helpers: none; bounded continuous trace reviewed directly.
Plan: .copilot-tracking/plans/2026-12-01/position-contract-entry-plan.md.
Critique: .copilot-tracking/reviews/plans/2026-12-01/position-contract-entry-plan-critique.md.
Changes: .copilot-tracking/changes/2026-12-01/position-contract-entry-changes.md.
Research: .copilot-tracking/research/2026-12-01/position-contract-entry-research.md.
Compared code: models.py, web.py, position.html, style.css, position.js, test_state.py and test_web.py.
Scoped extension: accessibility skill for native control semantics and runtime method adequacy; no whole-application conformance claim.

### Opening Review State

Goal: verify that either identity representation is sufficient and existing position semantics remain.
Evidence readiness: implementation complete, current markers and validation reconciled.
Acceptance basis: FR-001 through FR-003, NFR-001 through NFR-002 and original user request.
Boundary: directly changed workflow, supplied evidence, private offline behavior; no deployment or provider listing verification.
Authority: parent owns final execution, outcome and routes. Read-only except this review record.

### Acceptance and Change Coverage

| Scope | Implementation/evidence | Assessment |
|---|---|---|
| FR-001, P01-T01 | `ContractIdentity`, `_contract_identity`, both save modes and model/web/browser checks | Met |
| FR-002 | Exact encoded strike validation, calendar-date parsing, explicit supported years; parameterized invalid-input tests | Met |
| FR-003, P02-T01 | `position.html`, `position.js`, retained error rendering; source-switch draft loss in `updateIdentity` | Gap: RV-001 |
| NFR-001 | Inherited persistent model shape, protected preview, self-hosted CSP-compatible asset; no-provider/no-JS checks | Met |
| NFR-002 | Native controls, keyboard assertions, live status and responsive screenshots | Met except RV-001 |
| P03-T01 | Focused/full Python suite, lint, formatting, strict typing and actual browser checks | Met for executed scenarios; add source-switch draft case |
| Plan guidance update | Concrete shared endpoint pointer, no scope or business-source drift | Supported |

### Critique and Follow-Up Assessment

Standard critique Complete / Pass, no findings. No plan follow-ups or business-source divergences.

### Reviewer Self-Check

All requirements and current markers assessed once with directly read evidence. No helpers or further validation executed during Review. Findings substantive, with one route and checkable resolution condition. Scope excludes full accessibility certification, live provider listing and deployment. Severity summary: Critical 0, High 0, Medium 1, Low 0.
