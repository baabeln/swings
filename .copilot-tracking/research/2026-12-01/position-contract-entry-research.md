# Task Research: Position contract entry

## Executive Summary

Research complete: make either OCC identity or contract details sufficient, with an explicit input-source choice and a server-backed preview. No market-provider lookup is necessary.

## What You May Not Know

Trade quantity and entry cost are not encoded in OCC identity and remain manual.

## Findings

### Duplicate identity is required at both layers

C1: `src/swings/models.py`, `Position.standard_identity`, validates a full OCC identity against four independently required fields. C2: `src/swings/web.py`, `_position`, parses all those fields unconditionally. C3: `src/swings/templates/position.html` marks identity and details required. These are evidence-backed findings from direct reads, with high confidence: removing only HTML requirements would not fix the workflow.

### Progressive enhancement fits the existing private application

C4: `src/swings/web.py`, `privacy_headers`, permits self-hosted scripts but not inline scripts. C5: `src/swings/auth.py`, `authenticated`, protects form POSTs with session-bound CSRF. C6: `tests/test_web.py`, `test_persisted_position_lifecycle_and_validation`, covers edit invalidation and persistence. A shared server resolver avoids divergent JavaScript parsing. Confidence high; browser interaction still needs implementation-time verification.

### Contract identity has deliberate limits

C1 restricts roots to one to six letters, standard long calls/puts and multiplier 100. OCC contains no entry cost or quantity and cannot prove a contract is listed. Preserve those limits, normalize padded roots and lowercase, validate real dates and exact thousandths without silently rounding, and explicitly limit two-digit years to 2000-2099.

## Recommendation and Alternatives

Select a reusable validated contract identity model, inherited by Position, with missing-field completion and mismatch rejection. The form explicitly chooses details or OCC as authoritative; JavaScript disables derived inputs and requests a preview from the same resolver. Saving works without JavaScript.

Reject client-only conversion: it would leave server submissions broken and duplicate validation. Reject provider search: unnecessary for deterministic identity and incompatible with offline entry. Defer application-wide visual redesign as outside this concrete request.

## Scope and Questions

Improve the position form, not the whole application. Determine existing identity validation, form processing, and practical progressive enhancement. Acceptance: identity-only or details-only entry; preview/population; reject invalid or inconsistent identity; preserve edits, persistence, alert rules and offline operation.

## Decisions and Feedback

D1 confirmed (agent-owned, autopilot): explicit source selection avoids ambiguity during edits (C1-C3). Existing submissions without source selection retain consistency validation. D2 confirmed: group contract, holding and alert fields and provide a live summary (C3). No unresolved material decision; no walkthrough required. No external actions or deployment authorized.

## Risks and Open Questions

Implementation tests must cover padded roots, fractional strikes, real dates, OCC strike width, century boundaries, mismatches, both source modes and existing edits. Contract existence is not verified; make this clear in the form.

## Planning Readiness and Next Step

Disposition: executed. Planning Readiness: Ready (C1-C6). Participation: agent-owned automatic, current autopilot authorization. Blockers: none. Continue automatically to Plan.

## Research Record

Root: `.copilot-tracking/research`; date: user-provided 2026-12-01; primary path: `.copilot-tracking/research/2026-12-01/position-contract-entry-research.md`.
Posture: focused, because the request targets one bounded position-entry workflow.
Output: convergence. Candidate areas: models, web form handler, position template, static assets and existing tests.
Extensions: no repository instruction files discovered; phase skills excluded as research extensions. Accessibility guidance will apply if interactive UI implementation is selected.
Prior knowledge: OCC uses root, YYMMDD expiration, call/put and thousandths strike; verify against existing code rather than assume provider lookup is needed.

Cycle CYCLE-1, no helpers:
1. Wider: inspected models, routes, templates, CSS, project tooling and tests; scoped the issue to deterministic entry rather than provider integration.
2. Deeper: traced form conversion, validation, storage/edit handling, CSP and authentication (C1-C6).
3. Contrarian: examined no-JavaScript behavior, conflicting edits, fractional strikes and year ambiguity. Explicit authoritative mode plus shared server validation addresses these without weakening legacy mismatch checks.

Synthesis: selected shared identity validation and progressive enhancement. No further cycle needed: continuous trace is complete and remaining uncertainty is executable validation, not missing evidence.
Self-check: scope covered, three waves completed in order, alternatives assessed, evidence grounded, no source changes during Research.
