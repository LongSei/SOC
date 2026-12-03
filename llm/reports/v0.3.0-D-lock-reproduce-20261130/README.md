# v0.3.0-D — Fresh install đúng lockfile

Source được kiểm: `1bf473a26a4c1a8c0ab346f269b90140df46f342`.
Tạo venv mới riêng bằng Python 3.12.10, cài từ PyPI vào venv đó; không sửa Python
hệ thống, venv cũ hoặc lockfile. Không gọi provider/model. Cài thành công exit0;
`pip check` exit0, No broken requirements found. Toàn bộ **42 pins khớp**, 0 lệch.

Clone local riêng không .env/PDF/build; Git sạch trước/sau run.
Tests LLM: **276 passed, 13 skipped**. CLI synthetic replay và metadata validator
exit0. Metadata unit vẫn exit1:26 tests/28 errors-subtest errors do Windows path
KeyError. Không dùng exit tổng runner để suy metadata unit PASS: receipt ghi
exit từng lệnh. Network guard pytest chặn external socket, cho loopback Windows.

Bằng chứng này bổ sung cho lượt venv cũ có5 pin lệch, không sửa receipt lịch sử.
`runner-receipt.json` là output runner nguyên nghĩa: runner không cài deps nên
field dependency_install_tested=false. `verification.json` liên kết bước cài mới
đã chạy riêng và xác nhận dependency_install_tested=true cho toàn lượt này.
Logs cài/test giữ local, SHA256 nằm trong receipts. Không đóng gói venv/site-packages.

## Reproduce từ root repo

Dùng đường dẫn mới, không ghi đè clone hoặc venv đã có. Ví dụ Windows:

```powershell
python -m venv artifacts/role-d-review-venv
artifacts/role-d-review-venv/Scripts/python.exe -m pip --isolated --disable-pip-version-check install --index-url https://pypi.org/simple --no-input -r prototype/requirements.lock.txt -r llm/requirements-corpus.txt
artifacts/role-d-review-venv/Scripts/python.exe -m pip check
git clone --no-hardlinks --single-branch --branch v0.3/d-flash-lite-validation . artifacts/role-d-review-source
git -C artifacts/role-d-review-source switch --detach 1bf473a26a4c1a8c0ab346f269b90140df46f342
artifacts/role-d-review-venv/Scripts/python.exe -X utf8 tests/llm/run_clean_source_check.py --checkout artifacts/role-d-review-source --output artifacts/role-d-review-result
```

Lệnh cần tải dependency; không cần Gemini key/API budget. Kiểm dependencies[]
trong receipt để xác nhận mọi matches=true; đối chiếu input lock hashes trước
khi gán lại kết quả. Package version pin không phải wheel hash/cross-platform
supply-chain lock; đây mới là bằng chứng trên Windows/Python3.12.10.

Actual corpus/packet reproduction vẫn cần đúng artifact đã pin; source-only
không chứng minh human rubric, nguồn đủ ngữ nghĩa hoặc live C integration.
A/C review và R1/R2 chấm độc lập vẫn chờ. Giữ INCOMPLETE/in_progress,
không merge/release, không tuning chunking/search trong lượt này.
