"""Cấu hình chung cho process pytest (đặt trước khi app.backend.core.config được import).

Server mặc định fail closed và kiểm Event theo profile development của A (issue #14, #28).
Tests của các component gọi API C với Event mock ít feature và không mang credential, nên
process test chọn rõ:
- ``SOC_AUTH_MODE=dev-open``: tests xác thực của C tự đặt ``auth_mode="keys"``.
- ``SOC_EVENT_SCHEMA_PATH=""``: chỉ kiểm cấu trúc; test cần profile A tự bật qua settings.
"""
import os

os.environ.setdefault("SOC_AUTH_MODE", "dev-open")
os.environ.setdefault("SOC_EVENT_SCHEMA_PATH", "")
