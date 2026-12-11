// F13: logic banner chế độ suy giảm (app/ui/shell/detectorHealth.ts). Chạy: node --test tests/app/test_degraded_banner.mjs
// sau `npm ci --prefix app/ui` (dùng typescript trong app/ui/node_modules để transpile).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import ts from "../../app/ui/node_modules/typescript/lib/typescript.js";

const source = fs.readFileSync(new URL("../../app/ui/shell/detectorHealth.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } });
const scope = { exports: {} };
vm.runInNewContext(compiled.outputText, scope);
const { degradedBanner, detectorNotice, formatAge, DEGRADED_TITLE, MODEL_MISMATCH_TEXT, UNAVAILABLE_TEXT } = scope.exports;

const base = {
  available: true, degraded: true, model_match: true, run_finished_at: "2026-12-10T07:43:43Z", run_age_s: 7200, stale: false,
  windows_evaluated: 5, title: "Detector suy giảm: rủi ro bỏ sót tăng", runbook_url: "https://runbook.example/x",
};

test("degraded: banner có tiêu đề runbook, tuổi lần chạy và link", () => {
  const model = degradedBanner(base);
  assert.equal(model.title, "Detector suy giảm: rủi ro bỏ sót tăng");
  assert.equal(DEGRADED_TITLE, model.title);
  assert.match(model.lastRun, /2026-12-10T07:43:43Z \(2 giờ trước\)/);
  assert.equal(model.runbookUrl, "https://runbook.example/x");
  assert.equal(model.stale, false);
  assert.match(model.guidance, /giữ nguyên priority và score/);
  assert.match(model.guidance, /"Not flagged" không có nghĩa là an toàn/);
});

test("không degraded hoặc thiếu dữ liệu: không hiện banner, không suy ra suy giảm", () => {
  for (const health of [null, undefined, { ...base, degraded: false }, { ...base, degraded: null },
    { ...base, available: false }, { ...base, degraded: "true" }, { ...base, model_match: false },
    { ...base, model_match: null }, { ...base, model_match: undefined }]) {
    assert.equal(degradedBanner(health), null);
  }
});

test("degraded + khớp model: banner đỏ, không có dòng trung tính", () => {
  assert.ok(degradedBanner(base));
  assert.equal(detectorNotice(base), null);
  // file cũ nhưng degraded trên đúng model: vẫn banner đỏ (như luật SocTTLDriftDegraded), không dòng trung tính
  assert.equal(detectorNotice({ ...base, stale: true }), null);
});

test("degraded + model khác: dòng trung tính model khác, không banner đỏ", () => {
  for (const match of [false, null, undefined]) {
    const health = { ...base, model_match: match };
    assert.equal(degradedBanner(health), null);
    const notice = detectorNotice(health);
    assert.equal(notice.kind, "model_mismatch");
    assert.equal(notice.text, "Trạng thái monitor thuộc model khác model đang chạy; không dùng để kết luận");
    assert.equal(notice.text, MODEL_MISMATCH_TEXT);
    assert.match(notice.lastRun, /2026-12-10T07:43:43Z \(2 giờ trước\)/);
  }
  // không degraded nhưng model khác: cũng không dùng để kết luận
  assert.equal(detectorNotice({ ...base, degraded: false, model_match: false }).kind, "model_mismatch");
});

test("không có trạng thái hợp lệ hoặc file cũ: dòng trung tính, không suy ra detector ổn", () => {
  const unavailable = { ...base, available: false, degraded: null, model_match: null, run_finished_at: null,
    run_age_s: null, stale: null, title: null };
  for (const health of [unavailable, { ...base, degraded: false, stale: true }, { ...base, degraded: null, stale: true }]) {
    assert.equal(degradedBanner(health), null);
    const notice = detectorNotice(health);
    assert.equal(notice.kind, "unavailable");
    assert.equal(notice.text, "Không có trạng thái monitor hợp lệ; không suy ra detector ổn");
    assert.equal(notice.text, UNAVAILABLE_TEXT);
  }
  assert.equal(detectorNotice(unavailable).lastRun, null);
});

test("không degraded, khớp model, còn mới: không hiện gì; thiếu detector_health: không hiện gì", () => {
  assert.equal(detectorNotice({ ...base, degraded: false }), null);
  assert.equal(detectorNotice({ ...base, degraded: null }), null);
  assert.equal(detectorNotice(null), null);
  assert.equal(detectorNotice(undefined), null);
});

test("file cũ vẫn hiện banner và ghi rõ số liệu cũ", () => {
  const model = degradedBanner({ ...base, stale: true, run_age_s: 3 * 86400 });
  assert.equal(model.stale, true);
  assert.match(model.lastRun, /3 ngày trước\); số liệu đã cũ/);
});

test("link runbook chỉ nhận http(s); tiêu đề rỗng dùng tiêu đề mặc định", () => {
  assert.equal(degradedBanner({ ...base, runbook_url: "javascript:alert(1)" }).runbookUrl, null);
  assert.equal(degradedBanner({ ...base, runbook_url: null }).runbookUrl, null);
  assert.equal(degradedBanner({ ...base, title: null }).title, DEGRADED_TITLE);
});

test("formatAge", () => {
  assert.equal(formatAge(10), "chưa tới 1 phút trước");
  assert.equal(formatAge(125), "2 phút trước");
  assert.equal(formatAge(3600), "1 giờ trước");
  assert.equal(formatAge(90000), "1 ngày trước");
  for (const bad of [null, undefined, -1, Number.NaN]) assert.equal(formatAge(bad), "không rõ thời điểm");
});
