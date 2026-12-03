# Chỉ mục evidence của A — v1.0.0 (03/12/2026)

| Nhóm | Artifact | Đường dẫn | SHA-256 | Tái chạy | Trạng thái |
|---|---|---|---|---|---|
| DATA-01 | dataset v2 split manifest | `data/reports/unsw-nb15-dataset-v2/split_manifest.json` | `78773e43e613` | `python -m data.verify_handoff --help` | done |
| DATA-01 | near-duplicate audit tool (#76) | `data/audit_near_duplicates.py` | `2d385ebb3a89` | `python data/audit_near_duplicates.py --help` | done |
| DATA-01 | B line-ending reconciliation | `data/reports/unsw-nb15-dataset-v2/b-line-ending-reconciliation.v1.json` | `c103445f13bc` | `python data/reconcile_line_endings.py --source SOC-UNSW-v2-for-B.zip --observed data/reports/unsw-nb15-dataset-v2/b-line-ending-observed.v1.json --output <new>` | done |
| DATA-02 | paired validation adapter | `evaluation/paired_validation.py` | `c4f4603918dc` | `python -m evaluation.paired_validation --help` | partial: waits B test scores + C bundle serving |
| DATA-03 | HTTP replay smoke on main 83acdfa | `evaluation/reports/v0.6.0-A-load-smoke/integration_report.json` | `b47164bf090d` | `PYTHONPATH=. python tests/simulator/c_http_smoke.py --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --output-root <new>` | done (ML/brief mock) |
| DATA-04 | 18 boundary cases on main 83acdfa | `evaluation/reports/v0.6.0-A-fault-boundaries/report.json` | `c9928002d95c` | `python tests/simulator/check_app_boundaries.py --source-ref origin/main --output <new>/report.json` | done (starlette shim, see handoff v0.6) |
| DATA-05 | cohort plans (dev) | `evaluation/cohort_plans.py` | `6d7c35158fd9` | `python -m evaluation.cohort_plans --help` | done for ML; brief/user/load wait DEC03/05/06/07 |
| ML | final ML protocol v2 (DEC04 + P01 Recall@K, frozen) | `data/protocols/final-ml-tiered.v2.json` | `46ff775afb1e` | `-` | done |
| ML | final ML evaluator | `evaluation/final_ml.py` | `fe697569a873` | `python -m evaluation.final_ml --protocol data/protocols/final-ml-tiered.v2.json --dataset-root <A data> --scores 42=... 43=... 44=... --comparator-scores 42=... 43=... 44=... --output-dir <new>` | tool done (guardrail + Recall@K/Precision@K + comparator) |
| ML | final ML test result (1 lần, score B `a8311ca`) | `evaluation/reports/v0.5.0-A-final-ml/final-ml-report.json` | `3c67beb22693` | xem `evaluation/reports/v0.5.0-A-final-ml/README.md` | done: recall đạt; **FPR@t_H 0,262–0,276% > 0,25% (không đạt)**; Recall@50 = 650/9.965 chạm trần, hoà đối chứng |
| DRIFT | drift reference + alarm scenarios | `evaluation/reports/v0.6.0-A-drift/drift-report.json` | `5846cca0dcdb` | `python -m evaluation.drift --source SOC-UNSW-v2-for-B.zip --output-dir <new>` | done |
| RERUN | evaluator rerun recipes | `evaluation/rerun.py` | `ffd7bb09d6a3` | `python -m evaluation.rerun --help` | done; independent rerun by another member pending |

Người tái chạy độc lập ghi tên/ngày/commit/kết quả vào PR; A không tự điền thay.

Phần A cho `versions/v1.0.0/release.yaml` (điền trước, status thật pending/blocked): `evaluation/reports/v1.0.0-A-release-input/release-input.yaml`. Key protocol DEC01/DEC04: `shared/policy.v1.yaml`.
