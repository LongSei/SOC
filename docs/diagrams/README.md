# Sơ đồ report

SVG là nguồn chỉnh sửa; PNG tương ứng được nhúng trong Word. Giữ vị trí và cấu trúc bảy hình gốc khi bổ sung workflow A và các điểm bàn giao. Các sơ đồ mô tả thiết kế, không chứng minh implementation đã hoàn thành.

Màu: A dữ liệu/evaluator xanh dương; B ML xanh lá; C ứng dụng tím; D LLM/RAG cam; quyết định và phần dùng chung xám.

Hình bo góc: xử lý. Hình trụ: kho dữ liệu. Hình gấp góc: artifact hoặc hợp đồng bàn giao. Hình thoi: quyết định. Nét liền: xử lý/runtime. Nét đứt: artifact, job, log hoặc phụ thuộc. Nhãn A–D thể hiện trách nhiệm ngang quyền.

01 là hành vi khi xử lý sự kiện; 06 là kiến trúc và interface của bốn component. 02/03/04/08 là workflow B/C/D/A. 05 là vòng cải tiến chung và 07 là CI/CD.

Mã đầu tên tệp là mã asset, giữ nguyên khi report được sắp lại. Số hình hiện tại trong report: 01-event-flow → Hình 1; 06-component-architecture → Hình 2; 08-a-data-evaluation → Hình 3; 02-b-ml → Hình 4; 03-c-app → Hình 5; 04-d-rag → Hình 6; 05-lifecycle → Hình 7; 07-ci-cd → Hình 8.
