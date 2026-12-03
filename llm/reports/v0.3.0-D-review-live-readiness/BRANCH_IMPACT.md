# Ảnh hưởng #66/#67 lên các PR D còn chờ

Snapshot branch refs/commit và overlaps trong branch-impact.json; phân tích chỉ đọc.
Preview git merge-tree ba tham số không thay worktree/index/branch; conflict marker
count là dấu hiệu text conflict, không phải số conflict files hoặc verdict tích hợp.

| PR | Tác động và việc cần làm sau review |
|---|---|
| #55 v0.4 lock | Hợp checksum; rubric/protocol vẫn cần A/C review, không coi nhãn locked trên nhánh là accepted trên main. Mapping L01–06 metric/rubric và U03/counterbalance còn cần thống nhất. |
| #57 v0.5 evaluation | Kế thừa #55; report pilot v6 đang ghi metadata v7/index mới, cần report dẫn xuất đúng nguồn, không sửa lịch sử run. Tách no-evidence refusal khỏi critical content errors. |
| #58 v0.6 monitoring | worker.py chồng với #67. Giữ cả core Unscored/status-error guard và telemetry/deadline; quality.py guard phải được gọi. Kiểm lại wrappers, attempt budgets, callback giữ alert và UI mock labels đã có trên main. |
| #59 v1.0 handoff | Kế thừa #58; README/worker/checksums chồng. Inventory hiện pin quality.py/worker.py/test_demo.py khác #67; cần inventory mới trên candidate thực tế sau integration, không gán verification cũ cho code mới. |

#66 chủ yếu thêm counts/protocol/harness/evidence; overlapping paths trực tiếp với
các nhánh cũ là PACKAGE_MANIFEST.sha256. Điều này không có nghĩa merge tự an toàn:
main đã có nhiều integration/auth changes mà các branch D cũ chưa chứa.

## Thứ tự chuẩn bị đề xuất, chưa thực hiện merge

1. Review #66/#67 riêng, sửa góp ý và chạy checks chịu tác động.
2. Sau khi reviewer merge, cập nhật từng branch D theo base thật; không force-push/rewrite
   shared history hoặc chọn ours/theirs hàng loạt.
3. #55/#57 đang cùng base main nhưng #57 chứa commit #55; rà lại diff tránh review trùng.
   #58 base #57; #59 base #58. Retarget theo lịch sử thật sau mỗi merge.
4. Hợp checksum theo nội dung cuối, giữ entry owner khác; kiểm schema/source versions
   không đổi ngầm. Run tests metadata/component/consumer/integration liên quan.
5. Đổi snapshot hash/artifact thì tạo evidence/receipt mới; reports cũ vẫn có giá trị lịch sử,
   không tự trở thành kết quả của candidate mới.
6. C review consumer/UI/queue, A review protocol/metrics; không tự ghi approval hoặc done.

## Những việc chưa tự sửa trong đợt chuẩn bị

Không sửa decisions/shared policy, rubric lock, U03, targets, report v0.5, telemetry
implementation hoặc inventory #59. Đây là các diff cần owner/reviewer xem trên đúng PR.
Không chạy train/final benchmark/provider hoặc làm phiếu R2 thay người thật.
