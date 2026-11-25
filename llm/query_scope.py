"""Giới hạn truy vấn cho corpus tham khảo SOC; không phải semantic judge.

Nguồn tham khảo không chứa telemetry của event, policy triển khai hay mapping
UNSW đã duyệt. Các quy tắc bảo thủ EN/VI chỉ chặn yêu cầu thuộc những nhóm này;
không dùng case ID/gold labels và không coi query qua guard là đã có đáp án.
"""
import re
import unicodedata

QUERY_SCOPE_VERSION = "soc-reference-scope-v1"


def unsupported_query_reason(query: str) -> str | None:
    text = unicodedata.normalize("NFKD", query.casefold()).replace("đ", "d")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w]+", " ", text).strip()

    def has(pattern):
        return re.search(r"\b(?:" + pattern + r")\b", text) is not None

    # Yêu cầu dữ kiện cụ thể khác với hướng dẫn cách thu thập/xác minh dữ kiện.
    asks_fact = has(r"which|what|when|where|identify|tell|give|show|nao|bao nhieu|luc nao|xac dinh")
    current = has(r"current|this|our|my|hien tai|nay|cua toi|cua chung toi")
    event = has(r"event|flow|alert|incident|su kien|luong|canh bao|su co")
    fact = has(r"source ip|destination ip|ip address|dia chi ip|timestamp|thoi diem|ngay gio")
    collection_guidance = has(r"which logs|what logs|which records|what evidence|which evidence|what steps|which steps|bang chung nao|buoc nao")
    if asks_fact and current and event and fact and not collection_guidance:
        return "event_fact_requires_telemetry"

    # Không chuyển kiến thức trong playbook thành quyết định vận hành cụ thể.
    command = has(r"command|commands|lenh")
    execute = has(r"execute|run|apply|block|chan|thuc thi|chay|ap dung")
    if command and execute and current:
        return "remediation_requires_authorized_policy"

    priority = has(r"priority|uu tien")
    model = has(r"ml|model|mo hinh")
    if priority and (event or model) and has(r"nist|csf"):
        return "reference_priority_is_not_alert_policy"

    unsw = has(r"unsw|nb15")
    if unsw and has(r"mapping|mapped|map|anh xa|quy doi") and has(r"zeek|orig_pkts|resp_pkts|orig_ip_bytes|resp_ip_bytes"):
        return "unsw_mapping_not_established"
    if unsw and has(r"unit|units|don vi") and has(r"dur|duration|thoi luong"):
        return "unsw_units_not_established"
    if has(r"score|diem") and has(r"probability|posterior|xac suat|financial loss|thiet hai") and has(
        r"exact|guarantee|guarantees|guaranteed|calibrated|chinh xac|dam bao|hieu chuan"
    ):
        return "score_calibration_not_established"
    return None
