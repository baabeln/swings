# RPI Plan: Contract entry drafts

## Task Metadata

Task ID: `contract-entry-drafts`. Date: 2026-12-01. Child of `position-contract-entry`.

## Executive Summary

Retain unfinished input when switching contract entry sources, without changing source authority or preview validation. Planning complete; Ready. Research reused from parent C1-C6 and RV-001; critique skipped under child default.

### What You May Not Know

A successful conversion should take precedence over an older draft; incomplete conversion should not erase it.

## Phase Checklist

Only [src/swings/static/position.js](../../../src/swings/static/position.js) changes; no new connections.

<!-- rpi:phase id=P04 -->
### [x] P04: Preserve source drafts

Goals: Entry-source changes do not discard unfinished user input.
Dependencies: Parent P01-P03 complete.
Changes in the map: Existing progressive preview only.

<!-- rpi:task id=P04-T01 -->
#### [x] P04-T01: Retain drafts across source changes

Goals: Partially entered details, unfinished OCC text and pending conversions survive mode switches.
Requirements: FR-004, parent FR-001/FR-003 and NFR-001/NFR-002.
Details: Keep small per-source snapshots on source changes; prefer current valid derived fields over an older draft. Reproduce loss before fixing. Extend the existing session browser checks for partial and pending mode switching and rerun the full browser workflow plus JS syntax. Python source unchanged; prior Python regression evidence remains applicable. No test removals or new project test files/dependencies; one existing session browser script owns added runtime scenarios.
References: [src/swings/static/position.js](../../../src/swings/static/position.js), [.copilot-tracking/reviews/logs/2026-12-01/position-contract-entry-review.md](../../reviews/logs/2026-12-01/position-contract-entry-review.md), RV-001.
Dependencies: None within this child.

## User Decisions and Requirements

Agent-owned under inherited automatic scope. No new material decisions; RV-001 correction remains within original accepted UX.

## Planning Readiness and Next Step

Implementation complete, RV-001 regression reproduced and corrected; expanded runtime checks passed. Continue to Follow-up; Review skipped by recorded child default.

## Scope and Non-Goals

Fix source-switch retention only. No model, server, deployment or provider changes.

## Functional Requirements

FR-004: Preserve unfinished source drafts across source switching, while a newly valid opposite representation supersedes old drafts.

## Risks and Open Questions

Old drafts must not replace a successful new conversion; browser scenarios cover precedence.

## Sources

Parent Review RV-001 and research C1-C6. No BRD/PRD/ADR applies.

## Critique Disposition

Skipped by child default; parent critique already Complete / Pass. No second critique requested.

## Artifact Self-Check

One bounded outcome, explicit runtime evidence, no unresolved dependency or decision.

## Follow-Up Items

None.

## Handoff

Changes: [.copilot-tracking/changes/2026-12-01/contract-entry-drafts-changes.md](../../changes/2026-12-01/contract-entry-drafts-changes.md). Review skipped by child default; validated correction returns to Follow-up.
