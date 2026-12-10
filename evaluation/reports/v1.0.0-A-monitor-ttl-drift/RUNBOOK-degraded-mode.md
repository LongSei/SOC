# Đề xuất runbook: chế độ suy giảm khi kênh `ttl_drift` báo

Trạng thái: đề xuất của A (data/eval) cho v1.0.0, chưa áp vào sản phẩm. Runbook vận hành chính (`deployment/RUNBOOK.md`),
luật Grafana và metric Prometheus thuộc C; phần đề xuất cho C nằm trong mô tả PR, file này không sửa vùng của C.

## Vì sao cần

- Vòng review 5 (3/3) giữ DEC04 cho v1.0.0 dù model mong manh với TTL lúc suy luận (#158, V_B):
  - không nhiễu: recall@t_R 99,84%;
  - `sttl`/`dttl` giảm 1 (thêm một hop): còn 79,41%;
  - TTL đặt về 31/29/0 kiểu Normal: còn 0,22%.
- Khi TTL lệch, score vẫn trông bình thường. Hệ thống không tự báo lỗi, chỉ có ít alert hơn. Kênh `ttl_drift`
  (protocol `data/protocols/ttl-drift.v1.json`) là tín hiệu duy nhất cho thấy detector có thể đang bỏ sót.

## Kênh báo gì và không báo gì

- **Báo:** phân phối TTL của cả cửa sổ 250 flow lệch khỏi train hoặc khỏi reference đầu run. Ví dụ: đổi định tuyến làm
  lệch số hop, NAT/proxy mới ghi lại TTL, sensor đổi vị trí, lỗi parser TTL. Độ nhạy và tỷ lệ báo động giả ở `README.md`.
- **Không báo:** giả mạo TTL ở từng flow, hoặc ở một phần nhỏ flow. Kênh im lặng **không** chứng minh TTL đáng tin.
- Kênh không đọc nhãn. Nó không nói có tấn công hay không; nó chỉ nói giả định của model về TTL có thể đã sai.

## Khi kênh báo: việc phải làm

### 1. Hiển thị trạng thái (C, tự động)

- Bật biểu ngữ trên danh sách alert và dashboard: **"Detector suy giảm: rủi ro bỏ sót tăng (TTL lệch so với lúc train)"**.
- Trong khoảng thời gian bị ảnh hưởng, nhãn "Not flagged" phải kèm chú thích "detector suy giảm". Không được hiển thị
  như "an toàn".
- Brief LLM (D) của alert trong khoảng này nhắc trạng thái suy giảm như một dòng giới hạn. LLM không đổi prediction,
  priority hay trạng thái suy giảm.
- Alert đã có vẫn giữ nguyên. Không xóa, không hạ priority.

### 2. Cấm sửa âm thầm (mọi người)

- Không hạ hay nâng t_R, không bật t_H, không đổi bundle/model, không tắt kênh `ttl_drift` để "hết báo".
- Không sửa `thresholds.ttl.v1.json` hay `ttl-support.v1.json` của protocol v1.
- Mọi thay đổi ngưỡng/model/policy đi qua PR có quyết định trong `docs/decisions.yaml`. B (owner model/policy) đề xuất,
  C áp dụng, cần reviewer độc lập. Đây là luật cũ của repo; runbook chỉ nhắc lại vì đây là lúc dễ bị phá nhất.

### 3. Triage không dựa vào TTL (analyst trực)

Trong chế độ suy giảm, score của model không đáng tin cho flow có TTL lệch. Analyst nên:

- Xem cả event "Not flagged" của khoảng bị ảnh hưởng, không chỉ alert.
- Dùng dấu hiệu không phụ thuộc TTL:
  - dịch vụ và cổng lạ: `service`, `dsport`, `proto`;
  - trạng thái kết nối: `state`, ví dụ nhiều INT/REQ không có phản hồi;
  - khối lượng và tốc độ bất thường: `sbytes`, `dbytes`, `spkts`, `sload`, `dur`;
  - đếm kết nối theo cửa sổ: `ct_srv_src`, `ct_dst_ltm`, `ct_src_ltm`, `ct_dst_src_ltm`, `ct_src_dport_ltm`
    (dấu hiệu quét hay flood);
  - nội dung ứng dụng: `trans_depth`, `res_bdy_len`, `ct_flw_http_mthd`.
- Nếu có biểu đồ feature lệch so với phân vị train (#135, đề xuất của C), đọc nó nhưng bỏ qua ba cột TTL.
- Ghi nhận xét vào case/audit như thường lệ, có ghi chú "triage ở chế độ suy giảm". Không suy ra họ tấn công, không gọi
  là xâm nhập đã xác nhận.

### 4. Tìm nguyên nhân

| Ai | Việc |
|---|---|
| C (app/ops) | Kiểm thay đổi hạ tầng: sensor, định tuyến, NAT/proxy, phiên bản parser/collector. Mở incident, giữ biểu ngữ. |
| A (data/eval) | Đọc khối `ttl_drift` của các cửa sổ báo: đặc trưng nào báo (`oos_triple`, `psi_sttl`, ...), bộ TTL mới là gì, bắt đầu từ cửa sổ nào. So với kênh data_quality/capture_trace của v3 để loại lỗi ghi dữ liệu. |
| B (ML) | Đánh giá ảnh hưởng tới model trên dữ liệu đã nhiễu tương tự (như #158). Đề xuất qua PR nếu cần đổi model/ngưỡng; no_ttl lưu cho sau v1.0.0 với dữ liệu mới. |
| D (LLM) | Bảo đảm brief hiện dòng giới hạn khi có trạng thái suy giảm. |

Quy tắc chung: C điều phối incident vì C là writer của application state. Không ai tự đổi model hay ngưỡng trong lúc
xử lý.

## Thoát chế độ suy giảm

- **Nguyên nhân tạm thời đã khắc phục** (ví dụ cấu hình NAT bị đổi nhầm): thoát khi có ít nhất 4 cửa sổ liên tiếp không
  báo (1.000 flow) và C xác nhận trong incident.
- **Thay đổi topology lâu dài và hợp lệ:** support và ngưỡng TTL của v1 không còn đúng. Phải dựng lại theo protocol mới,
  không sửa file v1. Model cũng phải đánh giá lại trên dữ liệu mới trước khi bỏ biểu ngữ. Cho tới lúc đó giữ chế độ
  suy giảm.
- Không thoát bằng cách đổi ngưỡng kênh.

## Giới hạn

- Kênh đo theo quần thể. Một kẻ tấn công đặt TTL giống Normal cho vài flow của mình sẽ không bị phát hiện ở đây; rủi ro
  này ghi trong model card (mục 7.2).
- Hằng số TTL và support lấy từ testbed UNSW-NB15. Trên mạng thật, support phải dựng từ traffic của chính mạng đó.
- `psi_sttl`/`psi_dttl` so với reference đầu run. Nếu lệch có từ trước khi reference đóng, chỉ các đặc trưng theo
  support train còn bắt được.
