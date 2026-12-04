# Slide thuyết trình SOC Copilot

12 slide cho phần thuyết trình trong video (≤ 8 phút). Phần demo sản phẩm chạy thật quay riêng ở cuối video, slide cuối chỉ là slide chuyển sang demo.

| File | Dùng để |
| --- | --- |
| `SOC_Copilot_Slides.pdf` | Bản xuất để trình chiếu/quay video (1920×1080) |
| `slides.html` | Bản xem nhanh trên trình duyệt, sinh từ source |
| `speaker-notes.md` | Lời thoại từng slide, sinh từ thẻ `<aside>` |
| `src/` | **Source để sửa** |
| `build.py` | Ghép source thành 3 file trên |

## Phân công trình bày

Mỗi người nói một đoạn liền theo thứ tự slide:

| Thứ tự | Slide | Người trình bày |
| --- | --- | --- |
| 1 | 1-5: bìa, bài toán và yêu cầu, chức năng chính, kiến trúc, quyết định thiết kế | Phạm Huy Châu Long |
| 2 | 6-8: fail-safe, kết quả ML, xếp hạng | Lò Châu Minh |
| 3 | 9: LLM | Nguyễn Đức Hưng |
| 4 | 10-12: hệ thống, hạn chế, chuyển sang demo (kết thúc) | Nguyễn Đức Dũng |

## Sửa slide

- Mỗi slide là một file `src/slides/<id>.html`, chứa đúng một `<section>`. Lời thoại nằm trong `<aside>` của slide đó.
- Thứ tự slide: mảng `order` trong `src/deck.json`. Thêm slide mới thì tạo file và thêm `id` vào `order`.
- Màu, font, kiểu chữ: `src/deck.css` (khung 1920×1080; các class `card`, `grid2`, `grid3`, `step`, `node`, `eyebrow`...).
- Ảnh: tham chiếu đường dẫn tương đối tính từ `docs/slides/`, ví dụ `../report/figures/recall-at-k-seed42.png`.
- Sơ đồ kiến trúc (`architecture.html`) dùng `<x-connector x1 y1 x2 y2 head="end|both">` theo toạ độ trong khung `1664×580`; `build.py` đổi thành đường SVG.
- Không dùng dấu gạch dài (em dash, en dash), chỉ dùng "-".
- Số liệu phải khớp `docs/report/README.md`; sửa số ở report thì sửa cả slide.

## Build lại

Cần Python 3.9+ và Chrome/Chromium (để in PDF). Font Be Vietnam Pro và Inter tải từ Google Fonts nên cần mạng.

```bash
python docs/slides/build.py
```

Chỉ sinh HTML và notes, không in PDF:

```bash
python docs/slides/build.py --no-pdf
```

Không tìm thấy Chrome thì đặt biến `CHROME` trỏ tới file chạy của trình duyệt. Sau khi build, mở `SOC_Copilot_Slides.pdf` kiểm tra không có chữ tràn hoặc đè nhau, rồi commit cả `src/` lẫn 3 file sinh ra. Cập nhật dòng checksum của các file đã đổi trong `PACKAGE_MANIFEST.sha256` (`sha256sum <file>`; CI chạy `sha256sum -c`) và mở PR.
