// Logic thuần của toast brief lỗi: phát hiện chuyển trạng thái và gộp. Không gọi mạng/provider.
// Chạy sau `npm ci` trong app/ui: node --test tests/app/test_brief_failure_toasts.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import ts from "../../app/ui/node_modules/typescript/lib/typescript.js";

function load(file) {
  const source = fs.readFileSync(new URL(`../../app/ui/shell/${file}`, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } });
  const scope = { exports: {} };
  vm.runInNewContext(compiled.outputText, scope);
  return scope.exports;
}

const m = load("briefToastModel.ts");
const plain = value => JSON.parse(JSON.stringify(value));
const a = (alert_id, brief_status) => ({ alert_id, brief_status });
const CFG = { autoHideMs: 10_000, burstWindowMs: 30_000, burstThreshold: 3, maxVisible: 4 };
const fail = (...ids) => ids.map(alertId => ({ alertId, errorCode: "ERR_LLM_HTTP_503" }));

test("lần tải đầu chỉ đếm alert đã failed, không coi là chuyển trạng thái", () => {
  const first = m.detectFailedTransitions(null, [a("x", "failed"), a("y", "pending"), a("z", "failed")]);
  assert.equal(first.initialFailed, 2);
  assert.deepEqual(plain(first.newlyFailed), []);
  const none = m.detectFailedTransitions(null, [a("y", "ready")]);
  assert.equal(none.initialFailed, 0);
  assert.equal(m.addInitialSummary(m.EMPTY_TOAST_STATE, 0, 1, CFG), m.EMPTY_TOAST_STATE);
});

test("chỉ alert chuyển sang failed (hoặc mới xuất hiện đã failed) là lỗi mới", () => {
  const prev = m.snapshotStatuses([a("old", "failed"), a("p", "pending"), a("r", "ready"), a("n", "not_requested")]);
  const next = m.detectFailedTransitions(prev, [a("old", "failed"), a("p", "failed"), a("r", "ready"), a("n", "pending"), a("new", "failed")]);
  assert.equal(next.initialFailed, null);
  assert.deepEqual(plain(next.newlyFailed), ["p", "new"]);
  // Lần polling sau không báo lại cùng alert.
  const again = m.detectFailedTransitions(next.snapshot, [a("old", "failed"), a("p", "failed"), a("new", "failed")]);
  assert.deepEqual(plain(again.newlyFailed), []);
});

test("tối đa 3 lỗi trong 30 s là toast lẻ có mã lỗi, nội dung tiếng Việt đúng mẫu", () => {
  let s = m.addFailures(m.EMPTY_TOAST_STATE, [{ alertId: "alt-0123456789ab", errorCode: "ERR_LLM_HTTP_429" }], 1000, CFG);
  s = m.addFailures(s, [{ alertId: "alt-bbb", errorCode: null }], 2000, CFG);
  s = m.addFailures(s, fail("alt-ccc"), 3000, CFG);
  assert.deepEqual(plain(s.toasts.map(t => t.kind)), ["single", "single", "single"]);
  assert.equal(m.toastMessage(s.toasts[0], CFG),
    "Brief cho alert alt-0123456789ab lỗi (mã ERR_LLM_HTTP_429). Alert vẫn được lưu; xem trực tiếp dữ liệu flow.");
  assert.match(m.toastMessage(s.toasts[1], CFG), /\(mã không có\)/);
});

test("lỗi thứ 4 trong 30 s gộp các toast lẻ thành một toast N brief lỗi gần đây", () => {
  let s = m.addFailures(m.EMPTY_TOAST_STATE, fail("a1", "a2", "a3"), 1000, CFG);
  assert.equal(s.toasts.length, 3);
  s = m.addFailures(s, fail("a4"), 5000, CFG);
  assert.deepEqual(plain(s.toasts.map(t => [t.kind, t.count ?? null])), [["group", 4]]);
  assert.match(m.toastMessage(s.toasts[0], CFG), /^4 brief lỗi gần đây/);
  // Thêm lỗi: cập nhật toast gộp, không tạo toast mới.
  s = m.addFailures(s, fail("a5", "a6"), 9000, CFG);
  assert.equal(s.toasts.length, 1);
  assert.equal(s.toasts[0].count, 6);
  assert.equal(s.toasts[0].updatedAt, 9000);
  // Một lô 5 lỗi cùng lúc cũng gộp ngay.
  const burst = m.addFailures(m.EMPTY_TOAST_STATE, fail("b1", "b2", "b3", "b4", "b5"), 100, CFG);
  assert.deepEqual(plain(burst.toasts.map(t => [t.kind, t.count])), [["group", 5]]);
});

test("ngoài cửa sổ 30 s thì lại là toast lẻ; quá số toast tối đa thì bỏ toast cũ nhất", () => {
  let s = m.addInitialSummary(m.EMPTY_TOAST_STATE, 7, 0, CFG);
  s = m.addFailures(s, fail("a1", "a2", "a3"), 1000, CFG);
  assert.deepEqual(plain(s.toasts.map(t => t.kind)), ["initial", "single", "single", "single"]);
  s = m.addFailures(s, fail("a4"), 40_000, CFG);
  // a1-a3 đã ra khỏi cửa sổ: a4 là toast lẻ; vượt maxVisible thì bỏ toast cũ nhất.
  assert.deepEqual(plain(s.toasts.map(t => t.kind)), ["single", "single", "single", "single"]);
  assert.equal(s.toasts.at(-1).alertId, "a4");
  assert.ok(s.toasts.length <= CFG.maxVisible);
  assert.match(m.toastMessage({ id: "i", kind: "initial", count: 7, updatedAt: 0 }, CFG), /^7 alert có brief lỗi/);
});

test("đóng toast gộp thì không mở toast gộp mới trong 30 s, hết giờ thì không chặn", () => {
  let s = m.addFailures(m.EMPTY_TOAST_STATE, fail("a1", "a2", "a3", "a4"), 1000, CFG);
  const groupId = s.toasts[0].id;
  s = m.dismissToast(s, groupId, 2000, CFG);
  assert.equal(s.toasts.length, 0);
  s = m.addFailures(s, fail("a5"), 3000, CFG);
  assert.equal(s.toasts.length, 0, "đang tạm tắt toast gộp sau khi người dùng đóng");
  s = m.addFailures(s, fail("a6", "a7", "a8", "a9"), 33_000, CFG);
  assert.deepEqual(plain(s.toasts.map(t => t.kind)), ["group"]);
  // Hết giờ (expire) khác đóng tay: không đặt tạm tắt.
  const e = m.expireToast(s, s.toasts[0].id);
  assert.equal(e.groupMutedUntil, s.groupMutedUntil);
  assert.equal(e.toasts.length, 0);
});

test("nội dung không có score dạng %, không ngụ ý an toàn, không hứa tự thử lại", () => {
  const texts = [
    m.toastMessage({ id: "1", kind: "single", alertId: "alt-x", errorCode: "ERR_LLM_CONFIG", updatedAt: 0 }, CFG),
    m.toastMessage({ id: "2", kind: "group", count: 9, updatedAt: 0 }, CFG),
    m.toastMessage({ id: "3", kind: "initial", count: 2, updatedAt: 0 }, CFG),
  ];
  for (const text of texts) {
    assert.ok(!text.includes("%"), text);
    assert.ok(!/an toàn|safe|benign|normal|thử lại|retry/i.test(text), text);
    assert.match(text, /vẫn được lưu/);
  }
  assert.equal(m.shortAlertId("alt-0123456789abcdef"), "alt-01234567...");
  assert.equal(m.BRIEF_TOAST_CONFIG.burstThreshold, 3);
  assert.equal(m.BRIEF_TOAST_CONFIG.burstWindowMs, 30_000);
  assert.equal(m.BRIEF_TOAST_CONFIG.autoHideMs, 10_000);
});
