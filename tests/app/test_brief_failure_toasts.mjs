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

test("chỉ alert đã biết chuyển sang failed, hoặc lần đầu thấy và lỗi sau lần polling trước, là lỗi mới", () => {
  const prev = m.snapshotStatuses([a("old", "failed"), a("p", "pending"), a("r", "ready"), a("n", "not_requested")]);
  const next = m.detectFailedTransitions(prev, [
    a("old", "failed"), a("p", "failed"), a("r", "ready"), a("n", "pending"),
    { ...a("new", "failed"), updated_at_ms: 50_000 },
  ], { sinceMs: 45_000 });
  assert.equal(next.initialFailed, null);
  assert.deepEqual(plain(next.newlyFailed), ["p", "new"]);
  assert.deepEqual(plain(next.firstSeenFailed), []);
  // Lần polling sau không báo lại cùng alert.
  const again = m.detectFailedTransitions(next.snapshot, [a("old", "failed"), a("p", "failed"), a("new", "failed")],
    { sinceMs: 55_000 });
  assert.deepEqual(plain(again.newlyFailed), []);
});

// Tình huống clip S12 v2: 200 alert đầu có 29 failed (API đếm 45); "Tải thêm" lấy trang 2 có 8 alert đã failed từ ~278 s trước.
const page = (from, count, failedEvery, updatedAt) => Array.from({ length: count }, (_, i) => ({
  alert_id: `alt-${from + i}`, brief_status: (i % failedEvery === 0) ? "failed" : "ready", updated_at_ms: updatedAt,
}));

test("alert lần đầu thấy qua Tải thêm đã failed từ trước không bật toast; vẫn được ghi nhận", () => {
  const now = 1_000_000;
  const first = page(0, 200, 7, now - 400_000);
  const open = m.detectFailedTransitions(null, first);
  assert.equal(open.initialFailed, 29);
  const second = page(200, 200, 25, now - 278_000);
  const more = m.detectFailedTransitions(open.snapshot, [...first, ...second], { sinceMs: now - 3_000 });
  assert.deepEqual(plain(more.newlyFailed), []);
  assert.equal(more.firstSeenFailed.length, 8);
  // Không sinh toast nào từ lần tải thêm.
  const state = m.addFailures(m.EMPTY_TOAST_STATE, more.newlyFailed.map(alertId => ({ alertId, errorCode: null })), now);
  assert.deepEqual(plain(state.toasts), []);
  // Alert của trang 2 nay đã biết: polling sau không báo lại, kể cả khi mốc polling cũ hơn updated_at.
  const later = m.detectFailedTransitions(more.snapshot, [...first, ...second], { sinceMs: now - 600_000 });
  assert.deepEqual(plain(later.newlyFailed), []);
  assert.deepEqual(plain(later.firstSeenFailed), []);
});

test("alert đã biết ở trạng thái khác failed: chuyển failed vẫn bật toast, kể cả khi hiện ra lại sau khi rời cửa sổ", () => {
  const open = m.detectFailedTransitions(null, [a("x", "pending"), a("y", "ready")]);
  // x rời cửa sổ đã tải (alert mới đẩy xuống trang sau): không mất trạng thái đã biết.
  const gone = m.detectFailedTransitions(open.snapshot, [a("y", "ready")], { sinceMs: 10_000 });
  assert.equal(gone.snapshot.x, "pending");
  // x quay lại (qua Tải thêm) đã failed với updated_at cũ: vẫn là chuyển trạng thái so với lần thấy trước.
  const back = m.detectFailedTransitions(gone.snapshot, [a("y", "ready"), { ...a("x", "failed"), updated_at_ms: 1 }],
    { sinceMs: 20_000 });
  assert.deepEqual(plain(back.newlyFailed), ["x"]);
});

test("alert lần đầu thấy: lỗi sau mốc polling trước (trừ độ lệch) mới bật toast; thiếu mốc hoặc updated_at thì không", () => {
  const prev = m.snapshotStatuses([a("k", "ready")]);
  const slack = m.BRIEF_TOAST_CONFIG.firstSeenSlackMs;
  const at = (id, t) => ({ ...a(id, "failed"), updated_at_ms: t });
  const r = m.detectFailedTransitions(prev, [at("in", 100_000), at("edge", 100_000 - slack), at("old", 100_000 - slack - 1),
    a("no-ts", "failed")], { sinceMs: 100_000 });
  assert.deepEqual(plain(r.newlyFailed), ["in", "edge"]);
  assert.deepEqual(plain(r.firstSeenFailed), ["old", "no-ts"]);
  const noSince = m.detectFailedTransitions(prev, [at("in", 100_000)]);
  assert.deepEqual(plain(noSince.newlyFailed), []);
  assert.deepEqual(plain(noSince.firstSeenFailed), ["in"]);
});

test("số tổng lúc mở trang dùng số đếm backend khi có, không thì ghi rõ trong các alert đã tải", () => {
  const backend = m.initialFailedSummary(29, 45);
  assert.deepEqual(plain(backend), { count: 45, scope: "backend", loaded: 29 });
  let s = m.addInitialSummary(m.EMPTY_TOAST_STATE, backend, 0, CFG);
  assert.equal(s.toasts[0].count, 45);
  assert.equal(m.toastMessage(s.toasts[0], CFG),
    "45 alert có brief lỗi (29 trong các alert đã tải; bấm Tải thêm để xem phần còn lại). "
    + "Các alert vẫn được lưu; mở bằng nút Failed trên bảng để xem mã lỗi và dữ liệu flow.");
  // Đã tải đủ: không thêm phần đã tải.
  s = m.addInitialSummary(m.EMPTY_TOAST_STATE, m.initialFailedSummary(2, 2), 0, CFG);
  assert.match(m.toastMessage(s.toasts[0], CFG), /^2 alert có brief lỗi\. Các alert vẫn được lưu/);
  // Backend đếm 0 failed: không hiện toast dù trang đã tải lệch (số backend là nguồn đúng).
  assert.equal(m.addInitialSummary(m.EMPTY_TOAST_STATE, m.initialFailedSummary(1, 0), 0, CFG), m.EMPTY_TOAST_STATE);
  // Chưa có số đếm backend.
  const loaded = m.initialFailedSummary(29, null);
  assert.deepEqual(plain(loaded), { count: 29, scope: "loaded", loaded: 29 });
  s = m.addInitialSummary(m.EMPTY_TOAST_STATE, loaded, 0, CFG);
  assert.match(m.toastMessage(s.toasts[0], CFG), /^29 alert có brief lỗi trong các alert đã tải\. /);
  assert.equal(m.initialFailedSummary(3, undefined).scope, "loaded");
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
  assert.match(m.toastMessage({ id: "i", kind: "initial", count: 7, updatedAt: 0 }, CFG), /^7 alert có brief lỗi trong các alert đã tải/);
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
    m.toastMessage({ id: "4", kind: "initial", count: 45, scope: "backend", loaded: 29, updatedAt: 0 }, CFG),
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
  assert.equal(m.BRIEF_TOAST_CONFIG.firstSeenSlackMs, 2_000);
});
