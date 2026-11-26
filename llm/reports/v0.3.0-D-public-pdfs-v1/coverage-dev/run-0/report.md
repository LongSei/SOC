# Báo cáo đánh giá D

Trạng thái: **fail**; mode: offline.

Scheduled: 10; completed: 10; not_run: 0; errors: 0.
Provider attempts: 0; human-reviewed: 0; semantic rubric: chưa đánh giá.

| Metric | Value | Denominator |
|---|---:|---:|
| hit_at_k | 0.875 | 8 |
| recall_at_k | 0.875 | 8 |
| mrr_at_k | 0.875 | 8 |
| out_of_scope_abstention | 0.0 | 2 |

## Gates

- hit_at_k: PASS
- out_of_scope_abstention: FAIL
- retrieval_out_of_scope_cases: FAIL
- all_cases_accounted: PASS
- brief_checks: PASS
- no_runner_errors: PASS

## Ca không đạt

- `dev-zeek-packets`
- `dev-no-recipe`
- `dev-no-units`

## Giới hạn

- Development evaluation; gold relevance supplied by suite author, not independently approved.
- Recorded result is not proof of provider execution; offline makes zero provider calls.
- Automated checks are not semantic entailment/human review or E2E application acceptance.
- Brief latency includes completed success/failure worker calls; not HTTP ingestion-to-alert SLO.
