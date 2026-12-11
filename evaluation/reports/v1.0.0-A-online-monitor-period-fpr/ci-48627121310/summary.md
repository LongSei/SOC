# Giám sát online và shadow (online-monitor.v1)

- Commit: `06f35d16cabba31998d88e2a1376af0a931d8b3d`. Model đang chạy: `v0.2.0_f2_optimized` (ngưỡng 0.8500000000000002). Candidate: v0.2.0-baseline-seed-42.
- Monitor và shadow không nhận nhãn; evaluator đọc nhãn riêng. Cohort demo từ validation: số chỉ mô tả.

## Cohort `demo` (run `demo-unsw-v2-val`)

- Gửi 1000, nhận 1000. Trạng thái event: {'brief_ready': 277, 'not_flagged': 723}.
- Alert 277 {'Medium': 277}; brief {'ready': 277}; tỷ lệ gắn cờ 0.277, Unscored 0.0, brief lỗi 0.0.
- Thời gian tới hành động đầu tiên (ms): {'n': 30, 'median': 22907, 'p90': 29201}; analyst đánh dấu FP 5/30.
- ML lỗi mà vẫn Not flagged: 0.
- Parity (chấm lại bằng bundle đang chạy): {'compared': 1000, 'max_abs_score_diff': 0.0, 'binary_mismatch': 0, 'status_mismatch': 0, 'passed': True}.
- Shadow: {'compared': 1000, 'candidate_errors': 0, 'agreement': {'both_flag': 277, 'production_only': 0, 'candidate_only': 9, 'neither': 714}, 'agreement_rate': 0.991, 'production_flagged': 277, 'candidate_flagged': 286, 'spearman_score': 0.985564}.

| Cửa sổ | Event | Status | PSI lớn nhất | Alarm | Bỏ qua (ít giá trị) | Đổi tỷ lệ thiếu | Chất lượng dữ liệu |
|---:|---:|---|---|---|---|---|---|
| 0 | 250 | alarm | proto 0.596117 | proto, dur, smeansz, sintpkt, dpkts, dmeansz, spkts, dintpkt | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |
| 1 | 250 | alarm | proto 2.149948 | proto, dpkts, state, dttl, dload, sbytes, dmeansz, dbytes, smeansz, dur, dintpkt, sintpkt, sload, sport, dsport, spkts, dloss, ct_dst_src_ltm, ackdat, ct_srv_src, sloss, tcprtt, stcpb, swin, dtcpb, dwin, ct_src_dport_ltm, djit, synack, sjit, ct_srv_dst | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |
| 2 | 250 | alarm | proto 1.238163 | proto, dpkts, state, dintpkt, sintpkt, dttl, dload, dmeansz, sbytes, dur, spkts, smeansz, dbytes, sport, dsport, sload, dloss, ct_dst_src_ltm, ct_srv_src, ackdat, synack, djit, tcprtt | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |
| 3 | 250 | alarm | ct_srv_dst 0.400426 | ct_srv_dst, ct_srv_src | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |

Evaluator (nhãn, mô tả):

- production_served: {'events': 1000, 'attacks': 263, 'tp': 262, 'fp': 15, 'fn': 1, 'tn': 722, 'no_prediction_counted_as_negative': 0, 'precision': 0.945848, 'recall': 0.996198}
- candidate_shadow: {'events': 1000, 'attacks': 263, 'tp': 263, 'fp': 23, 'fn': 0, 'tn': 714, 'no_prediction_counted_as_negative': 0, 'precision': 0.91958, 'recall': 1.0}

FPR theo đợt ghi (stime phía evaluator; benign không có prediction tính là không gắn cờ):

| Model | Đợt | Benign | FP | FPR | Wilson 95% | Benign thiếu prediction | Attack | Recall |
|---|---|---:|---:|---|---|---:|---:|---|
| production_served | P1 | 0 | 0 | None | None | 0 | 0 | None |
| production_served | P2 | 737 | 15 | 0.020353 | [0.012372, 0.033308] | 0 | 263 | 0.996198 |
| production_served | unknown | 0 | 0 | None | None | 0 | 0 | None |
| candidate_shadow | P1 | 0 | 0 | None | None | 0 | 0 | None |
| candidate_shadow | P2 | 737 | 23 | 0.031208 | [0.020884, 0.046393] | 0 | 263 | 1.0 |
| candidate_shadow | unknown | 0 | 0 | None | None | 0 | 0 | None |

## Cohort `shifted` (run `demo-unsw-v2-val-shifted`)

- Gửi 1000, nhận 1000. Trạng thái event: {'brief_ready': 286, 'not_flagged': 714}.
- Alert 286 {'Medium': 286}; brief {'ready': 286}; tỷ lệ gắn cờ 0.286, Unscored 0.0, brief lỗi 0.0.
- Thời gian tới hành động đầu tiên (ms): {'n': 0, 'median': None, 'p90': None}; analyst đánh dấu FP 0/0.
- ML lỗi mà vẫn Not flagged: 0.
- Parity (chấm lại bằng bundle đang chạy): {'compared': 1000, 'max_abs_score_diff': 0.0, 'binary_mismatch': 0, 'status_mismatch': 0, 'passed': True}.
- Shadow: {'compared': 1000, 'candidate_errors': 0, 'agreement': {'both_flag': 286, 'production_only': 0, 'candidate_only': 0, 'neither': 714}, 'agreement_rate': 1.0, 'production_flagged': 286, 'candidate_flagged': 286, 'spearman_score': 0.972791}.

| Cửa sổ | Event | Status | PSI lớn nhất | Alarm | Bỏ qua (ít giá trị) | Đổi tỷ lệ thiếu | Chất lượng dữ liệu |
|---:|---:|---|---|---|---|---|---|
| 0 | 250 | alarm | sbytes 4.367309 | sbytes, dbytes, sload, dload, proto, dur, smeansz, sintpkt, dpkts, dmeansz, spkts, dintpkt | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |
| 1 | 250 | alarm | sbytes 3.92665 | sbytes, sload, dbytes, proto, dload, dpkts, state, dttl, dmeansz, smeansz, dur, dintpkt, sintpkt, sport, dsport, spkts, dloss, ct_dst_src_ltm, ackdat, ct_srv_src, sloss, tcprtt, stcpb, swin, dtcpb, dwin, ct_src_dport_ltm, djit, synack, sjit, ct_srv_dst | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |
| 2 | 250 | alarm | sbytes 3.700277 | sbytes, dbytes, sload, dload, proto, dpkts, state, dintpkt, sintpkt, dttl, dmeansz, dur, spkts, smeansz, sport, dsport, dloss, ct_dst_src_ltm, ct_srv_src, ackdat, synack, djit, tcprtt | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |
| 3 | 250 | alarm | sbytes 4.542573 | sbytes, dbytes, sload, dload, ct_srv_dst, ct_srv_src | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd | - | - |

## PSI các cột bị nhân: demo so với shifted (mô tả, không phải luật)

| Cửa sổ | sbytes | dbytes | sload | dload |
|---:|---|---|---|---|
| 0 | 0.15907 / 4.367309 | 0.207774 / 3.888777 | 0.149662 / 2.453627 | 0.244095 / 1.141437 |
| 1 | 1.078353 / 3.92665 | 1.036659 / 3.613863 | 0.865135 / 3.863082 | 1.088799 / 2.146648 |
| 2 | 0.558223 / 3.700277 | 0.419074 / 3.628528 | 0.34466 / 3.046653 | 0.561703 / 1.983342 |
| 3 | 0.185831 / 4.542573 | 0.202577 / 4.499654 | 0.062185 / 2.961829 | 0.147786 / 1.705004 |

## Acceptance khai báo trước

- shifted_all_windows_alarm_on_scaled_columns: True
- parity_passed_all_cohorts: True
- no_prediction_error_reported_as_not_flagged: True
- served_model_version_matches_registry: True
