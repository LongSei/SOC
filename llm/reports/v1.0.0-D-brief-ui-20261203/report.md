# v1.0.0-D — UI Brief: nhấn mạnh ý chính

Development/provisional, approval=false. Branch v1.0/d-brief-ui-key-points.
Base PR91/688a016; code64fe338. UI Brief thuộc Role D, reviewer C.

Thay đổi:
- Câu trạng thái core thành khối riêng, font lớn/đậm. Chỉ exact-prefix match sáu
  câu của core; unknown prefix giữ nguyên full summary, không suy trạng thái ML.
- Quan sát chính dùng chữ14px, nhấn đậm số lượng packet/byte có sẵn trong văn bản;
  không đổi số/đơn vị, không gán abnormal/severity hoặc nguyên nhân model gắn cờ.
- Checklist lên trước uncertainty, đánh số, giữ nguyên toàn bộ conditions/citations.
  Dấu tích local có giải thích và nút Đóng Brief không giả đã review case.
- Uncertainty giữ đầy đủ và hiển thị, không truncate hoặc giấu cảnh báo.
- Model/corpus/index/schema/routing IDs xuống details truy vết; Event ID ở header,
  MOCK/STUB warning vẫn hiện rõ. Source viewer và quyền/phiên bản source giữ nguyên.
- Layout390px không tràn ngang kể cả citation dài; footer đóng vẫn trong viewport.
- React plain text, không render HTML/Markdown từ output; citation IDs không highlight.
- Prompt/validator/contract/retrieval/corpus/gold/backend C/props không đổi.

Kiểm tra actual:
1. npm run build --prefix app/ui:pass (TypeScript+Vite).
2. node app/ui/node_modules/vite/bin/vite.js build --config prototype/ui/vite.config.mjs:pass.
3. node --test tests/llm/test_brief_presentation.mjs:5passed.
4. SOC_TEST_BRIEF_UI=1 SOC_TEST_SOURCE_UI=1 SOC_TEST_BROWSER_CHANNEL=msedge:
   .venv/Scripts/python.exe -X utf8 -m pytest tests/llm/test_brief_key_points_ui.py
   tests/llm/test_source_reference_ui.py -q --tb=short -p no:cacheprovider
   -p tests.llm.offline_network_guard --basetemp .tmp/brief-ui-browser-final
   →25passed. Initial24pass1timeout ở page.goto, chưa tới assertion; fixture đã chặn
   external requests/webfonts, rerun toàn bộ25pass. Không sửa nội dung để né assertion.
5. artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m pytest tests/llm
   -q --tb=short -p no:cacheprovider -p tests.llm.offline_network_guard
   --basetemp .tmp/brief-ui-full-tests →819passed30skipped,1existing Starlette warning.
   13browser cases mới opt-in đã chạy riêng ở bước4, không coi skip là pass.
6. validate_specs pass. Metadata unit26tests/28known Windows path errors; không sửa.
   Network guard cho pytest, browser chỉ localhost, không provider/API LLM.

Historical9success: kiểm nguyên văn summary=core+body, checklist/uncertainty giữ từng ký tự.
Đây chỉ render output lịch sử qua fixture API, không generation v8, không xác nhận các
output cũ đúng ngữ nghĩa. flow1 vẫn thiếu context; không chạy retrieval để tái tạo.
Browser thêm unknown-prefix/HTML escaping, failure không checklist, mock warning,
truy vết expand, close/reset checkbox local và mobile long IDs.

Ảnh đã kiểm trực quan:
artifacts/role-d-brief-ui-20261203/brief-desktop.png
artifacts/role-d-brief-ui-20261203/brief-mobile.png

Limitations:
Không tự tóm tắt lại legacy output dài hoặc chọn feature quan trọng bằng suy diễn.
Số viết bằng chữ/đơn vị khác giữ nguyên plain text. Không có score field mới.
Chưa user study/Role C acceptance; cần C xem UI trên prototype thật. Không gọi LLM,
không tuyên bố chất lượng generation v8 tăng. Failure/status/alert state thuộc C.
Rollback: revert code commit64fe338 bằng PR, đồng bộ checksum rồi build lại cả hai UI.
