// Test mô hình chip của bộ lọc đã dịch (không cần trình duyệt, không gọi mạng). Chạy từ root repo:
//   node --experimental-strip-types --test app/ui/alerts/nlFilter.test.mjs
// (Node >= 23.6 bỏ được cờ --experimental-strip-types.)
import { test } from "node:test";
import assert from "node:assert/strict";
import { filterToChips, isEmptyFilter, removeChip, setNumber } from "./nlFilter.ts";

const ISSUE = {
  priority: ["High"],
  brief_status: ["not_requested", "pending", "failed"],
  proto: ["udp"],
  created_within: { amount: 1, unit: "hours" },
};

test("bộ lọc ví dụ của issue thành chip đọc được", () => {
  const chips = filterToChips(ISSUE);
  assert.deepEqual(chips.map((c) => c.label), [
    "Priority: High",
    "Tóm tắt: chưa yêu cầu",
    "Tóm tắt: đang chờ",
    "Tóm tắt: lỗi",
    "Proto: udp",
    "Tạo trong (giờ)",
  ]);
  assert.equal(chips.at(-1).kind, "number");
  assert.equal(chips.at(-1).value, 1);
});

test("xóa chip: bỏ từng giá trị, danh sách rỗng thì bỏ trường, không đổi object gốc", () => {
  const chips = filterToChips(ISSUE);
  const noPending = removeChip(ISSUE, chips.find((c) => c.id === "brief_status:pending"));
  assert.deepEqual(noPending.brief_status, ["not_requested", "failed"]);
  const noProto = removeChip(ISSUE, chips.find((c) => c.id === "proto:udp"));
  assert.equal("proto" in noProto, false);
  const noTime = removeChip(ISSUE, chips.find((c) => c.id === "created_within"));
  assert.equal("created_within" in noTime, false);
  assert.deepEqual(ISSUE.proto, ["udp"]);
});

test("sửa số theo miền của schema; ngoài miền trả null", () => {
  assert.equal(setNumber({}, "score_min", "0.8").score_min, 0.8);
  assert.equal(setNumber({}, "score_min", "1.5"), null);
  assert.equal(setNumber({}, "score_max", ""), null);
  assert.equal(setNumber({}, "limit", "201"), null);
  assert.equal(setNumber({}, "limit", "2.5"), null);
  assert.deepEqual(setNumber(ISSUE, "created_within", "24").created_within, { amount: 24, unit: "hours" });
  assert.equal(setNumber({ created_within: { amount: 1, unit: "days" } }, "created_within", "31"), null);
});

test("bộ lọc rỗng (chỉ limit) được đánh dấu để UI cảnh báo trả mọi alert", () => {
  assert.equal(isEmptyFilter({}), true);
  assert.equal(isEmptyFilter({ limit: 10 }), true);
  assert.equal(isEmptyFilter({ proto: ["udp"] }), false);
});
