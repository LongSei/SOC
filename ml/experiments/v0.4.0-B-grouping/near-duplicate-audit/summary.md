# Audit trùng/gần trùng UNSW dataset v2

Spec `data/protocols/unsw-nb15-near-duplicate-audit.v1.json` (sha256 `a8b892b081ca`), dataset manifest sha256 `78773e43e613`, sanity: **passed**. Không đọc nhãn test, không đọc score model.

## Cấu trúc nhóm theo split

| Key | Split | Dòng | Nhóm | Dòng/nhóm | Dòng trong nhóm >1 | Nhóm lớn nhất |
|---|---|---:|---:|---:|---:|---:|
| exact43 | train | 1,647,531 | 1,626,006 | 1.013 | 28,281 | 92 |
| exact43 | validation | 205,941 | 203,158 | 1.014 | 3,623 | 56 |
| exact43 | test | 205,942 | 203,231 | 1.013 | 3,527 | 99 |
| strict | train | 1,647,531 | 1,615,786 | 1.020 | 43,632 | 373 |
| strict | validation | 205,941 | 202,817 | 1.015 | 4,114 | 56 |
| strict | test | 205,942 | 202,847 | 1.015 | 4,109 | 99 |
| strict_noTTL | train | 1,647,531 | 1,615,780 | 1.020 | 43,642 | 373 |
| strict_noTTL | validation | 205,941 | 202,817 | 1.015 | 4,114 | 56 |
| strict_noTTL | test | 205,942 | 202,847 | 1.015 | 4,109 | 99 |

## Overlap giữa split

| Key | Validation có key ở train | Attack validation có key ở train | Test có key ở train (chỉ features) |
|---|---:|---:|---:|
| exact43 | 0 (0.00%) | 0/9,964 | 0 (0.00%) |
| strict | 2,662 (1.29%) | 793/9,964 | 2,734 (1.33%) |
| strict_noTTL | 2,662 (1.29%) | 793/9,964 | 2,738 (1.33%) |

## Độ thuần binary label (chỉ validation)

| Key | Nhóm có cả hai nhãn | Dòng thiểu số (cận dưới lỗi theo nhóm) | Attack trong nhóm đa số normal | Attack trong nhóm hòa |
|---|---:|---:|---:|---:|
| exact43 | 0 | 0 | 0/9,964 | 0 |
| strict | 18 | 18 | 3/9,964 | 14 |
| strict_noTTL | 18 | 18 | 3/9,964 | 14 |

## Giới hạn

- Bằng nhau tuyệt đối trên giá trị đã parse; không đo gần trùng mờ (chia bin, khoảng cách).
- Overlap dưới key thô hơn exact43 không vi phạm contract split v2 (chỉ cam kết rời nhau trên 43 features); nó cho biết cấu trúc gần trùng có thể làm metric validation lạc quan.
- Test chỉ đo overlap theo features với train/validation; nhãn test không được đọc.
- Độ thuần ở đây tính trên mọi dòng của split, không chỉ dòng đã bị gắn cờ; độ thuần trong hàng đợi alert cần score của B.
- minority_label_rows là cận dưới lỗi khi mỗi nhóm nhận một quyết định; quy tắc chọn đại diện cụ thể có thể sai nhiều hơn.
- Số theo attack_cat nhỏ (ví dụ Worms) phải đọc theo số đếm, không chỉ tỷ lệ.
