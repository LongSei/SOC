# RAG lab (thử nghiệm, chưa áp vào runtime)

Nhánh thử nghiệm các kỹ thuật RAG từ paper trước khi đề xuất áp vào runtime của D. Không file nào trong
`llm/lab/` được import từ `llm/worker.py`, `llm/retrieval.py`, `llm/runtime_config.py` hay app C. Runtime
profile, prompt, BriefJob/BriefResult giữ nguyên. Kỹ thuật nào thắng mới đề xuất PR riêng cho D áp vào.

## Ràng buộc chung

- Không đưa `label`, `attack_cat`, record_id hay ground truth vào bất kỳ bước suy luận nào (profiler, query,
  retrieval, generation). Nhãn chỉ được đọc trong `llm/lab/evaluate.py` từ `evaluator/ground_truth.csv`.
- Train-only: mốc phân vị lấy từ `llm/lab/kb/train-quantiles.json` (bins dựng từ train của A, PR #121).
- Bộ thử: `data/fixtures/unsw-v2-demo-val` (validation, 1.000 event, 263 attack đủ 9 nhóm). Không dùng test.
- Không gọi LLM trả phí trong CI. Bước sinh brief thật chỉ chạy khi có ngân sách được duyệt.
- Nguồn tải về được ghim sha256; không commit PDF/STIX gốc. KB dựng trong CI từ nguồn ghim.

## Giao diện dùng chung

### KB (`llm/lab/kb/build.py` -> `kb.json`)

```json
{
  "kb_version": "rag-lab-kb-v1",
  "sources": [{"document_id": "...", "title": "...", "url": "...", "sha256": "...", "license_note": "..."}],
  "cards": [{
    "card_id": "feature:sbytes | technique:T1046 | mitigation:M1031 | playbook:nist-ir-2025#p33-1 | zeek:conn#history | category:DoS",
    "kind": "feature | technique | mitigation | playbook | zeek_field | category",
    "title": "...",
    "text": "...",
    "tags": {"features": [], "observations": [], "techniques": [], "categories": [], "phases": []},
    "source": {"document_id": "...", "section": "...", "page": null, "url": "..."}
  }],
  "graph": {"edges": [{"src": "observation:no_response", "dst": "technique:T1046", "rel": "suggests"}]},
  "category_map": {"Reconnaissance": ["T1595", "T1046"], "Generic": []}
}
```

- `phases` thuộc {`detection_analysis`, `containment`, `eradication_recovery`, `post_incident`, `preparation`}.
- `observations` dùng đúng tên nhãn của profiler (bảng dưới).
- `category_map` là bảng khai báo trước UNSW -> ATT&CK; chỉ evaluator và variant "gợi ý nhóm từ model" dùng.

### Profiler (`llm/lab/profiler.py`)

`profile(features: dict, quantiles: dict) -> {"observations": [{"name", "evidence": {feature: value}, "percentile_band": {feature: band}}], "deviating_features": [{"feature", "value", "band"}]}`

`profile(..., with_tail_rarity=True)` (protocol v4, R11) chỉ thêm `tail_rarity` vào mỗi feature lệch: -ln xác suất
đuôi ước lượng từ phân vị train (không phụ thuộc thang đo); thứ tự và các trường khác không đổi.

`band` thuộc {`missing`, `<=p10`, `p10-p50`, `p50-p90`, `>p90`, `>max_edge`} theo bins train. Nhãn quan sát tất định
(ngưỡng bằng bins train hoặc giá trị tuyệt đối có lý do):

| Nhãn | Luật (khai báo trước) |
|---|---|
| `no_response` | `dbytes == 0` và `dpkts == 0` |
| `short_flow` | `dur` <= p10 train |
| `single_packet_probe` | `spkts <= 2` và `dbytes == 0` |
| `large_upload` | `sbytes` > p90 và `sbytes >= 10 * max(dbytes, 1)` |
| `large_download` | `dbytes` > p90 và `dbytes >= 10 * max(sbytes, 1)` |
| `high_rate_source` | `sload` > p90 |
| `repeated_service_connections` | `ct_srv_src` > p90 |
| `fanout_same_source` | `ct_src_ltm` > p90 hoặc `ct_src_dport_ltm` > p90 |
| `repeated_dst_connections` | `ct_dst_ltm` > p90 hoặc `ct_dst_src_ltm` > p90 |
| `ttl_anomaly` | `sttl` hoặc `dttl` nằm ngoài top giá trị phổ biến (band `>max_edge` hoặc `<=p10`) |
| `incomplete_handshake` | `state` thuộc {`INT`, `REQ`, `RST`, `CON` với `dpkts == 0`} |
| `http_activity` | `service == "http"` hoặc `trans_depth > 0` hoặc `ct_flw_http_mthd > 0` |
| `http_large_body` | `res_bdy_len` > p90 |
| `ftp_activity` | `service` thuộc {`ftp`, `ftp-data`} hoặc `ct_ftp_cmd > 0` hoặc `is_ftp_login == 1` |
| `dns_activity` | `service == "dns"` |
| `same_ip_port` | `is_sm_ips_ports == 1` |
| `packet_loss` | `sloss` hoặc `dloss` > p90 |
| `missing_ftp_http_fields` | cả ba cột FTP/HTTP đều thiếu |

### Retriever (`llm/lab/retrievers.py`)

`retrieve(event_features, profile, kb, variant_config) -> {"slots": {"explain": [...], "technique": [...], "response": [...]}, "abstained": bool, "flat": [card_id...], "timings_ms": {...}}`

R10/R11 (protocol v4) dùng ô bằng chứng tất định cho ô explain (`evidence_slot`): mỗi quan sát đã kích hoạt (trừ
`missing_ftp_http_fields`) lấy 1 thẻ feature evidence chưa có trong ô, còn chỗ thì lấy feature lệch, trần 6 thẻ. R11 xếp
feature lệch theo `tail_rarity` và bỏ feature cùng nhóm nghĩa (`SAME_MEANING_GROUPS`) hoặc cùng evidence của quan sát đã
có thẻ. R0-R9 không đổi (test golden so với code trước v4).

### Generation (`llm/lab/generation.py`)

Nhận context đã ghép theo slot, dựng prompt, kiểm output: mỗi claim có `card_id` và `quote` nguyên văn phải là chuỗi
con (sau chuẩn hóa khoảng trắng) của text card đó; claim không qua bị loại. Số liệu, priority, score do code điền.

Guard kiểm claim có hai phiên bản, chọn bằng `--guard`. Mặc định là `v1`. `v2` (`llm/lab/generation-guard.v2.json`) chỉ nới lỏng 5 điểm guard bắt nhầm, đã tìm ra khi chẩn đoán R9. Report lưu cả nội dung từng item bị loại (`llm.dropped`).

Brief tất định trong `generation.py` chỉ để so sánh trong lab. Fallback chính thức của D là PR #117 (Deterministic
Fallback Brief); lab không thay thế nó.

## Chạy

```sh
python -m llm.lab.kb.build --cache-dir CACHE --output OUT/kb.json
python -m llm.lab.evaluate --kb OUT/kb.json --fixture data/fixtures/unsw-v2-demo-val --output-dir OUT \
    --protocol llm/lab/protocol.v3.json
python -m llm.lab.generation --retrieval-report OUT/generation-input.json --kb OUT/kb.json --variant R9 --output-dir OUT/gen-R9
```

Workflow CI `rag-lab` chạy đủ ba bước (generation chỉ offline, không LLM). Không chạy thí nghiệm trên máy cá nhân.
Protocol khai báo trước:

- `llm/lab/protocol.v1.json` (V0-V7, so theo chuỗi): đã chạy một lần, không kỹ thuật nào đạt; kết quả và phân tích ở
  `llm/lab/reports/v1-run-48305074025/`. Không sửa file này.
- `llm/lab/protocol.v2.json` (R0-R7): mỗi kỹ thuật thêm một mình vào nền theo ô R1, so với variant gốc và R0; chỉ số
  chính `specific_hit` (ô technique ngụ ý nhiều category thì bị chia điểm); có mốc câu trả lời cố định, trần theo
  profile và số attack trùng hệt vector feature với nhóm khác; rerank nhanh (top-10, đoạn rút gọn, một lần gọi).
  Đã chạy một lần, không kỹ thuật nào đạt; kết quả ở `llm/lab/reports/v2-run-48348201937/`.
- `llm/lab/protocol.v3.json` (R0-R9): đo theo mục tiêu L01-L06 của D, không dùng category: card technique có căn cứ
  (nối được với observation có thật qua bảng khai báo), có technique có căn cứ khi bằng chứng cho phép, độ phủ feature
  lệch và quan sát, playbook giai đoạn phát hiện/phân tích. Thêm R8/R9 lọc căn cứ. Workflow CI chạy v3. L01/L03 trên
  brief do LLM sinh: xem `llm/lab/confirmation.v3.json` (cửa sổ 142).
- `llm/lab/confirmation.v3.json`: xác nhận R2, R6, R9 trên `data/fixtures/unsw-v2-confirm-val` và chấm brief Gemini
  R0 với R9 bằng `python -m llm.lab.generation_eval select|score`. Kết quả ở `llm/lab/reports/v3-confirm-48361919724/`.
- `llm/lab/protocol.v4.json` (R9, R10, R11): ô bằng chứng trong ô explain; chỉ số chính `evidence_card_recall` (tỷ lệ
  cặp event, feature evidence của quan sát đã kích hoạt có thẻ trong context), giữ đủ chỉ số v3, thêm số từ context.
  So với R9. Cửa sổ 197 và 142 đã dùng để thiết kế nên kết quả trên đó chỉ là dev; xác nhận cần
  `data/fixtures/unsw-v2-confirm2-val`. Workflow CI chạy v4 vào `$OUT/v4`, `$OUT/v4-confirm` (cửa sổ 7 để dành cho
  `confirmation.v5.json`). Lần chạy dev CI 48480883927: R10 đạt luật ở 142 nhưng trượt ở 197 (feature_coverage), R11 trượt cả hai;
  kết quả ở `llm/lab/reports/v4-run-48480883927/`.
- `llm/lab/diagnostic.gen-r9.json`, `llm/lab/generation-guard.v2.json`: chẩn đoán claim bị loại ở R9 và guard v2.
  Chấm lại offline bằng `python -m llm.lab.generation_eval rescore` (phát lại output đã lưu, không gọi API). Kết quả ở
  `llm/lab/reports/diag-gen-r9-20261210/`.
- `llm/lab/generation-guard.v4.json` (`--guard v4`, tùy chọn): gắn số với feature, kiểm chiều so sánh với phân vị
  train, rào đón theo mệnh đề, bắt mệnh lệnh chặn/cô lập. Chấm lại 8 lần chạy ở `llm/lab/reports/guard-v4-rescore/`:
  12/18 item loại thêm là bắt nhầm, không đề xuất làm mặc định.
- `llm/lab/generation-guard.v5.json` (`--guard v5`, tùy chọn): v3 + N1 với parser số-feature dùng chung
  (`bind_numbers`, cũng dùng cho chỉ số `number_attribution_v2`). Bộ hồi quy đạt; chấm lại 12 lần chạy (gỡ lỗi) ở
  `llm/lab/reports/guard-v5-rescore/`: N1 loại thêm 7 claim, 6 đúng. Quyết định áp dụng chờ cửa sổ 7.
- `llm/lab/claim-audit.v1.json`: audit claim có che, 2 người chấm, đo false negative/false positive của guard
  (`python -m llm.lab.claim_audit sample|score`, không LLM judge). Hướng dẫn người chấm và chạy khô (nhãn mô phỏng) ở
  `llm/lab/reports/claim-audit-kit/`. Chấm thật làm sau khi R10, prompt v4, guard v4 vào nhánh này.
- `llm/lab/confirmation.v5.json` (`python -m llm.lab.confirm_final`): xác nhận cuối trên cửa sổ validation 7 và 178,
  cohort là event được bundle DEC04 seed 42 flag tại t_R (gồm FP benign). Ba arm: A0 = R9 + prompt v3 + guard v3,
  A1 = R10 + v3 + g3, A2 = R_win + v4 + g3; bootstrap cặp theo event phân tầng (cửa sổ, TP/FP), Holm trên hai trục,
  ITT cho lỗi 503/timeout. Workflow chỉ chạy bước retrieval khi đã có `llm/lab/reports/confirm-final/cohort.json`;
  không còn chạy protocol v4 trên cửa sổ 7. Sau lần này RAG lab đóng băng cho v1.0.0.
  Kết quả (`llm/lab/reports/confirm-final/`): cả hai trục không đạt, giữ A0 (R9 + v3 + g3); retrieval R10 tốt hơn rõ
  nhưng claim_kept ITT bị lỗi HTTP 429 của Gemini làm nhiễu. RAG lab đã đóng băng.

Fixture `data/fixtures/unsw-v2-demo-val` lấy nguyên byte từ PR #115
để lab chạy độc lập; khi #115 merge thì hai bản trùng nhau.
