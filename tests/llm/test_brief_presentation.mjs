import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import ts from "../../app/ui/node_modules/typescript/lib/typescript.js";

const source = fs.readFileSync(new URL("../../app/ui/brief/briefPresentation.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } });
const scope = { exports: {} };
vm.runInNewContext(compiled.outputText, scope);
const { splitBriefSummary, summaryParts } = scope.exports;

test("core prefixes: preserve all priority levels, not flagged and unavailable verbatim", () => {
  const prefixes = [
    "Mô hình gắn cờ luồng này cần xem xét (Review Required).",
    ...["khẩn cấp","cao","trung bình","thấp"].map(p => `Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên ${p}.`),
    "Mô hình chưa gắn cờ luồng này; cần đối chiếu thêm ngữ cảnh để đánh giá.",
    "Luồng này chưa có kết quả phân loại đầy đủ để kết luận.",
  ];
  for (const prefix of prefixes) {
    const summary = prefix+" Ghi nhận 10 gói tin và 534 byte.";
    const actual = splitBriefSummary(summary);
    assert.equal(actual.core,prefix);
    assert.equal(actual.core+actual.body,summary);
    assert.equal(splitBriefSummary(prefix).body,"");
  }
});

test("unknown or embedded prefixes remain whole; no invented ML state", () => {
  for (const summary of ["", "Legacy classification. Giao thức SEP.", "Không đủ dữ liệu.",
    "Trích dẫn: Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên cao.",
    "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên cao.extra"]) {
    assert.equal(splitBriefSummary(summary).core,null);
    assert.equal(splitBriefSummary(summary).body,summary);
  }
});

test("emphasis preserves exact text and only existing packet/byte values", () => {
  const text="TCP: 10 gói tin phía nguồn, 6 gói phía đích; 534 byte và 268 bytes. dur=0.25; score=0.8; 03:15.";
  const parts=summaryParts(text);
  assert.equal(parts.map(p=>p.text).join(""),text);
  assert.deepEqual(Array.from(parts.filter(p=>p.emphasized),p=>p.text),["10 gói tin","6 gói","534 byte","268 bytes"]);
});

test("citation IDs and HTML/markdown stay plain text", () => {
  for (const text of ["[source 42 bytes]","<img src=x onerror=alert(1)> 42 gói", "**123 byte**", "1.2 seconds", "123 bytestring"]) {
    assert.equal(summaryParts(text).map(p=>p.text).join(""),text);
  }
  assert.equal(summaryParts("[source 42 bytes]").some(p=>p.emphasized),false);
  assert.equal(summaryParts("123 bytestring").some(p=>p.emphasized),false);
});

test("existing historical summaries preserve every character", t => {
  const file=new URL("../../artifacts/issue33-flash-lite-20261130/combined-human-review/review-material.json",import.meta.url);
  if (!fs.existsSync(file)) return t.skip("Local historical artifacts absent");
  const cases=JSON.parse(fs.readFileSync(file,"utf8")).filter(c=>c.result?.status==="success");
  assert.equal(cases.length,9);
  for (const c of cases) {
    const summary=c.result.summary;
    const split=splitBriefSummary(summary);
    assert.ok(split.core,c.case_id);
    assert.equal(split.core+split.body,summary);
    assert.equal(summaryParts(split.body).map(p=>p.text).join(""),split.body);
  }
});
