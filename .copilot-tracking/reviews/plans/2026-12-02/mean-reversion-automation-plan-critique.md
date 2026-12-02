# Plan Critique: mean-reversion-automation

Critique execution: Complete · Verdict: Revise · Depth: standard (session default) · Type: initial
Plan: .copilot-tracking/plans/2026-12-02/mean-reversion-automation-plan.md
Evidence: .copilot-tracking/research/2026-12-02/mean-reversion-automation-research.md; src/swings/*; tests/test_state.py

## Lens Assessments

| Lens | Scope | Effort | Status | Adopted | Rejected |
|------|-------|--------|--------|---------|----------|
| Coverage & executability | P01–P04 vs. request and source | agent default (frontmatter) | complete | 8 | 0 |
| Risk & compatibility | Schema, outbox, runtime, stored data | agent default (frontmatter) | complete | 8 (3 merged) | 0 |

## Findings

| ID | Sev | IDs | Finding | Smallest change | Owner/route |
|----|-----|-----|---------|-----------------|-------------|
| PC-001 | High | P01-T03,P01-T04,P02-T02 | Store methods open their own transactions; ticket+outbox and fill+position atomicity impossible as listed; double-submit fill | Connection-taking helpers; fill uses conditional UPDATE rowcount==1 in same txn | planner |
| PC-002 | High | P01-T03,NFR-003 | No v1→v2 migration branch; tests/test_state.py asserts user_version==1 | Add version==1 branch, guard >2, update assertion (planned exception), add v1 migration test | planner |
| PC-003 | High | P02-T01 | Guide for "each structure" depends on P03 models | Guide long-only in P02; structure branches in P03 | planner |
| PC-004 | High | P03-T03 | Credit loss rule and Rules mapping undefined | Define per-structure formulas and recovery | planner |
| PC-005 | Medium | P01-T01 | IV signals cannot use History input | Explicit per-function inputs; persist term summary | planner |
| PC-006 | High | P04-T01 | `_job` routes only `scan:`; open-scan would silently poll | Explicit routing + failure coverage + test | planner |
| PC-007 | Medium | P01-T04 | NULL position_id defeats UNIQUE; sanitizer strips deep link | Partial unique index on ticket_id; UUID-anchored sanitizer | planner |
| PC-008 | High | P03-T01 | Call sites using Position directly will fail for structures (incl. runtime expected_jobs) | Route all through parse_position; mixed-book test | planner |
| PC-009 | High | P01-T04 | event_relevance treats NULL position as relevant; probe identity | ticket branch; probe identity requires ticket_id NULL | planner |
| PC-010 | Medium | P01-T03 | No automatic pre-migration recovery point | Snapshot before migration DDL | planner |
| PC-011 | Medium | P03-T01 | Adding discriminator to Position changes analysis_identity | Keep Position unchanged; discriminator only on new models | planner |
| PC-012 | Medium | P01-T02 | OR defaults change eligibility for existing installs | Make OR opt-in | planner (conflicts with user direction) |
| PC-013 | Medium | P02-T02 | merged into PC-001 | — | — |

## Coverage and Limitations
Lenses did not read pricing.py or other test files in full. No Critical findings.

## Next Action
Planner applies corrections; see plan Critique Disposition.
