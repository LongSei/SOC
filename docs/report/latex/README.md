# Báo cáo cuối kỳ - bản LaTeX

Nguồn LaTeX của `docs/report/GroupXX_Report.pdf`, theo template báo cáo của trường (bìa, tóm tắt, mục lục, 6 chương).

| File | Nội dung |
| --- | --- |
| `thesis.tex` | File chính: preamble, thứ tự các phần |
| `cover.tex` | Trang bìa |
| `chapters/abstract_vi.tex` | Tóm tắt |
| `chapters/group_info.tex` | Thông tin nhóm |
| `chapters/c1` ... `c6` | 1. Problem & Requirements, 2. System Architecture & Design, 3. Implementation, 4. Evaluation & Testing, 5. Deployment & Operations, 6. Discussion |
| `references.bib` | Tài liệu tham khảo |
| `img/` | Logo và hình; `img/architecture.tex` là nguồn TikZ của hình kiến trúc |

Còn phải điền: số nhóm, tên giảng viên, họ tên thành viên (`cover.tex`, `chapters/group_info.tex`).

## Build

Cần TeX Live (gói `vntex`, `koma-script`, `tocloft`, `natbib`, `titlesec`, `enumitem`, `tcolorbox`) hoặc Overleaf (compiler pdfLaTeX).

```bash
cd docs/report/latex && latexmk -pdf thesis.tex
```

Sửa hình kiến trúc: `cd img && pdflatex architecture.tex && pdftoppm -r 220 -png -singlefile architecture.pdf architecture`, rồi chép `architecture.png` sang `../figures/`. Khung nổi bật trước danh sách dùng lệnh `\nhanxet{...}` (định nghĩa trong `thesis.tex`), tối đa một khung mỗi chương.

Sau khi build: kiểm phần thân bài (từ "Thông tin nhóm" đến hết tài liệu tham khảo) vẫn ≤ 10 trang, chép `thesis.pdf` thành `../GroupXX_Report.pdf`, cập nhật checksum trong `PACKAGE_MANIFEST.sha256`. Không commit file build phụ (`.aux`, `.log`, `.bbl`...). Không dùng dấu gạch dài (em dash, en dash), chỉ dùng "-".
