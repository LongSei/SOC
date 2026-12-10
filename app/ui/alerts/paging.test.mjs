// Test logic phân trang UI (không cần trình duyệt). Chạy từ root repo:
//   node --experimental-strip-types --test app/ui/alerts/paging.test.mjs
// (Node >= 23.6 bỏ được cờ --experimental-strip-types.)
import { test } from "node:test";
import assert from "node:assert/strict";
import { ALERT_PAGE_SIZE, loadAlertWindow, truncationLabel } from "./paging.ts";

// Giả lập GET /api/v1/alerts: thứ tự cố định, limit <= 500, header X-Total-Count = tổng.
function fakeBackend(n) {
  const all = Array.from({ length: n }, (_, i) => ({ alert_id: `alt-${String(i).padStart(4, "0")}`, rank: i }));
  const calls = [];
  const fetchPage = async (offset, limit) => {
    calls.push({ offset, limit });
    assert.ok(limit >= 1 && limit <= 500, `limit ngoài biên: ${limit}`);
    return { items: all.slice(offset, offset + limit), total: all.length };
  };
  return { all, calls, fetchPage };
}

test("390 alert: trang đầu chỉ 200 nhưng tổng là 390 và có nhãn cắt", async () => {
  const { fetchPage, calls } = fakeBackend(390);
  const page = await loadAlertWindow(fetchPage, ALERT_PAGE_SIZE);
  assert.equal(page.items.length, 200);
  assert.equal(page.total, 390);
  assert.deepEqual(calls, [{ offset: 0, limit: 200 }]);
  assert.equal(truncationLabel(page.items.length, page.total), "Đang hiện 200/390 alert");
});

test("Tải thêm: 400 mong muốn trả đủ 390 theo đúng thứ tự backend, hết nhãn cắt", async () => {
  const { fetchPage, all, calls } = fakeBackend(390);
  const page = await loadAlertWindow(fetchPage, 2 * ALERT_PAGE_SIZE);
  assert.equal(page.items.length, 390);
  assert.deepEqual(page.items.map((a) => a.rank), all.map((a) => a.rank));
  assert.deepEqual(calls, [{ offset: 0, limit: 200 }, { offset: 200, limit: 200 }]);
  assert.equal(truncationLabel(page.items.length, page.total), null);
});

test("ít hơn một trang: một request, không nhãn cắt", async () => {
  const { fetchPage, calls } = fakeBackend(37);
  const page = await loadAlertWindow(fetchPage, ALERT_PAGE_SIZE);
  assert.equal(page.items.length, 37);
  assert.equal(calls.length, 1);
  assert.equal(truncationLabel(37, page.total), null);
});

test("rỗng và không có header tổng", async () => {
  const page = await loadAlertWindow(async () => ({ items: [], total: null }), ALERT_PAGE_SIZE);
  assert.deepEqual(page, { items: [], total: null });
  assert.equal(truncationLabel(0, null), null);
});

test("alert mới chen vào giữa hai trang: bỏ bản ghi trùng alert_id", async () => {
  // Trang 2 bị lệch 1 vì có alert mới ưu tiên cao đến sau trang 1.
  const first = Array.from({ length: 3 }, (_, i) => ({ alert_id: `a${i}` }));
  const second = [{ alert_id: "a2" }, { alert_id: "a3" }, { alert_id: "a4" }];
  const pages = [first, second];
  const page = await loadAlertWindow(async () => ({ items: pages.shift() ?? [], total: 6 }), 6, 3);
  assert.deepEqual(page.items.map((a) => a.alert_id), ["a0", "a1", "a2", "a3", "a4"]);
});
