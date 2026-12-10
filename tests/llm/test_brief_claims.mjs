// Logic thuần của UI brief: claim <-> nguồn và huy hiệu trạng thái. Không gọi mạng/provider.
// Chạy sau `npm ci` trong app/ui: node --test tests/llm/test_brief_claims.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import ts from "../../app/ui/node_modules/typescript/lib/typescript.js";

function load(file) {
  const source = fs.readFileSync(new URL(`../../app/ui/brief/${file}`, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } });
  const scope = { exports: {} };
  vm.runInNewContext(compiled.outputText, scope);
  return scope.exports;
}

const claims = load("briefClaims.ts");
const status = load("briefStatus.ts");
const plain = value => JSON.parse(JSON.stringify(value));

test("segmentation preserves every character and only cited sentences become claims", () => {
  const body = " Ghi nhận 10 gói tin [cisa-ir-2021#aaa]. Không có câu cite ở đây.\nBước tiếp [a#1] [b#2].  ";
  const segments = claims.segmentClaims(body, "summary", "summary");
  assert.equal(segments.map(s => s.text).join(""), body);
  const found = plain(segments.filter(s => s.claim).map(s => s.claim));
  assert.deepEqual(found.map(c => c.text), ["Ghi nhận 10 gói tin [cisa-ir-2021#aaa].", "Bước tiếp [a#1] [b#2]."]);
  assert.deepEqual(found[1].citations.map(c => c.sourceId), ["a#1", "b#2"]);
  assert.deepEqual(found.map(c => c.id), ["summary-0", "summary-1"]);
  assert.ok(segments.some(s => !s.claim && s.text === "Không có câu cite ở đây."));
});

test("citation right after the full stop stays with its sentence", () => {
  const body = "Câu một. [src#1] Câu hai [src#2].";
  const found = plain(claims.segmentClaims(body, "summary", "s").filter(s => s.claim).map(s => s.claim.text));
  assert.deepEqual(found, ["Câu một. [src#1]", "Câu hai [src#2]."]);
});

test("checklist item is one claim with all of its citations, de-duplicated", () => {
  const claim = plain(claims.checklistClaim("Nếu có quyền; đối chiếu log [p#1] và [p#2] [p#1]", "checklist-0"));
  assert.deepEqual(claim.citations.map(c => c.sourceId), ["p#1", "p#2"]);
  assert.equal(claims.checklistClaim("Không cite", "checklist-1"), null);
});

test("card kind and code come only from the source id", () => {
  const cases = {
    "feature:sbytes": ["feature", "sbytes"], "technique:T1046": ["technique", "T1046"],
    "mitigation:M1031": ["mitigation", "M1031"], "playbook:nist-ir-2025#p33-1": ["playbook", "nist-ir-2025#p33-1"],
    "zeek:conn#history": ["zeek_field", "conn#history"], "category:DoS": ["category", "DoS"],
    "cisa-ir-2021#155940d527a4a7493b1a": ["corpus_passage", "cisa-ir-2021#155940d527a4a7493b1a"],
    "development.md#byte-statistics": ["development_doc", "development.md#byte-statistics"],
    "weird id with spaces": ["unknown", "weird id with spaces"], "foo:bar": ["unknown", "foo:bar"],
  };
  for (const [id, [kind, code]] of Object.entries(cases)) {
    const d = claims.describeSource(id);
    assert.equal(d.kind, kind, id);
    assert.equal(d.code, code, id);
    assert.ok(d.kindLabel.length > 0);
  }
  assert.match(claims.describeSource("category:DoS").note, /không phải kết luận/);
  assert.match(claims.describeSource("category:DoS").note, /mơ hồ/);
  assert.match(claims.describeSource("mitigation:M1031").note, /không có gì được tự động thực thi/);
});

test("quote is located after whitespace/case normalisation and mapped back to original offsets", () => {
  const source = "Intro line.\nAnalysts SHOULD   review\n  firewall logs for repeated connections. Other text.";
  const span = plain(claims.locateCitedSpan(source, "claim", "analysts should review firewall logs"));
  assert.equal(span.kind, "quote");
  assert.equal(source.slice(span.start, span.end), "Analysts SHOULD   review\n  firewall logs");
});

test("quote not present in the cited card is reported, never silently highlighted", () => {
  const span = claims.locateCitedSpan("Block the IP at the perimeter.", "claim", "review DNS logs for tunnelling");
  assert.equal(span.kind, "quote_missing");
  assert.equal(claims.locateCitedSpan("abc", "claim", "   ").kind, "quote_missing");
});

test("without quote: best-overlap sentence needs >= 2 shared tokens, else no_match", () => {
  const source = "Collect firewall logs first. Then review sbytes and dbytes of the flow for anomalies. Close the case.";
  const hit = plain(claims.locateCitedSpan(source, "Đối chiếu sbytes và dbytes của luồng [feature:sbytes]", null));
  assert.equal(hit.kind, "overlap");
  assert.equal(source.slice(hit.start, hit.end), "Then review sbytes and dbytes of the flow for anomalies.");
  assert.deepEqual(hit.shared, ["sbytes", "dbytes"]);
  // Citation id text is not counted as overlap.
  assert.equal(claims.locateCitedSpan("feature sbytes card", "Không liên quan [feature:sbytes]", null).kind, "no_match");
  assert.equal(claims.locateCitedSpan(source, "Câu tiếng Việt hoàn toàn khác", null).kind, "no_match");
});

test("structured claims (proposed field) keep quotes and count malformed items", () => {
  const parsed = plain(claims.structuredClaims([
    { text: "Claim A", citations: [{ card_id: "feature:sbytes", quote: "bytes sent by source" }, { source_id: "technique:T1046" }] },
    { text: "", citations: [{ card_id: "x" }] },
    { text: "No cites", citations: [] },
    { text: "Bad cite", citations: [{ quote: "q" }] },
    "garbage",
  ]));
  assert.equal(parsed.rejected, 4);
  assert.equal(parsed.claims.length, 1);
  assert.deepEqual(parsed.claims[0].citations, [
    { sourceId: "feature:sbytes", quote: "bytes sent by source" }, { sourceId: "technique:T1046", quote: null }]);
  assert.equal(claims.structuredClaims(undefined), null);
});

const base = { status: "success", model_version: "gemini-3.5-flash-lite", prompt_version: "source-brief-v8", created_at_ms: 1765324800000 };

test("origin: failure, declared field, mock/stub, deterministic, gemini, unknown", () => {
  const cases = [
    [{ ...base, status: "failure", error_code: "ERR_LLM_HTTP_503" }, "failure", "status"],
    [{ ...base, brief_source: "deterministic", model_version: "gemini-3.5-flash-lite" }, "deterministic", "field"],
    [{ ...base, model_version: "c-deterministic-stub-v1" }, "mock", "model_version"],
    [{ ...base, model_version: "fake-ui" }, "mock", "model_version"],
    [{ ...base, model_version: "template-fallback-v1" }, "deterministic", "model_version"],
    [base, "llm", "model_version"],
    [{ ...base, model_version: "openrouter:google/gemini-3.5-flash-lite" }, "llm", "model_version"],
    [{ ...base, model_version: "openrouter:" }, "unknown", "none"],
    [{ ...base, model_version: undefined }, "unknown", "none"],
    [{ ...base, model_version: "" }, "unknown", "none"],
  ];
  for (const [brief, origin, basis] of cases) {
    const view = status.describeBriefStatus(brief);
    assert.equal(view.origin, origin, JSON.stringify(brief));
    assert.equal(view.originBasis, basis, JSON.stringify(brief));
  }
});

test("badge label: gemini, openrouter with provider and model, stub, empty model_version", () => {
  assert.equal(status.describeBriefStatus(base).originLabel, "LLM - Gemini (theo model version)");
  const viaOpenRouter = status.describeBriefStatus({ ...base, model_version: "openrouter:google/gemini-3.5-flash-lite" });
  assert.equal(viaOpenRouter.originLabel, "LLM - OpenRouter, google/gemini-3.5-flash-lite (theo model version)");
  assert.equal(viaOpenRouter.modelVersion, "openrouter:google/gemini-3.5-flash-lite");
  assert.equal(viaOpenRouter.reason, null);
  const declared = status.describeBriefStatus({ ...base, brief_source: "llm", model_version: "openrouter:google/gemini-3.5-flash-lite" });
  assert.equal(declared.originLabel, "LLM - OpenRouter, google/gemini-3.5-flash-lite (theo brief_source)");
  assert.equal(status.describeBriefStatus({ ...base, brief_source: "llm", model_version: "other-llm" }).originLabel, "LLM (theo brief_source)");
  assert.equal(status.describeBriefStatus({ ...base, model_version: "c-deterministic-stub-v1" }).originLabel, "MOCK / STUB - chưa gọi LLM thật");
  for (const empty of [undefined, null, "", "   "]) {
    assert.equal(status.describeBriefStatus({ ...base, model_version: empty }).originLabel, "Chưa xác định nguồn sinh brief", String(empty));
  }
});

test("reasons: HTTP status, timeout, schema, guard family, lab fallback, unknown code", () => {
  assert.equal(status.describeReason("ERR_LLM_HTTP_503").label, "Nhà cung cấp LLM trả HTTP 503");
  assert.match(status.describeReason("ERR_LLM_TIMEOUT").label, /timeout/);
  assert.match(status.describeReason("ERR_LLM_OUTPUT_SCHEMA").label, /schema/);
  assert.match(status.describeReason("ERR_LLM_CONFIRMED_INCIDENT").label, /Guard/);
  assert.match(status.describeReason("ERR_LLM_INVENTED_IP").label, /Guard/);
  assert.match(status.describeReason("all_claims_dropped").label, /Guard loại toàn bộ/);
  assert.equal(status.describeReason("ERR_SOMETHING_NEW").label, "Mã lỗi chưa có mô tả trong UI");
  const failure = plain(status.describeBriefStatus({ ...base, status: "failure", error_code: "ERR_LLM_TIMEOUT" }));
  assert.equal(failure.reason.code, "ERR_LLM_TIMEOUT");
  const fallback = plain(status.describeBriefStatus({ ...base, brief_source: "deterministic", fallback_reason: "ERR_LLM_HTTP_503" }));
  assert.equal(fallback.reason.code, "ERR_LLM_HTTP_503");
  assert.equal(status.describeBriefStatus(base).reason, null);
});

test("guard count only when producer sends it; v1 says data is missing", () => {
  const v1 = plain(status.describeBriefStatus(base));
  assert.equal(v1.guard.available, false);
  assert.match(v1.guard.note, /BriefResult v1 chưa có trường này/);
  assert.match(v1.guard.note, /loại cả brief/);
  const derived = plain(status.describeBriefStatus({ ...base, claims_proposed: 7, claims_kept: 4,
    dropped_by_reason: { short_quote: 1, quote_not_substring: 2, ignored: 0, bad: -1 } }));
  assert.equal(derived.guard.dropped, 3);
  assert.deepEqual(derived.guard.byReason, [["quote_not_substring", 2], ["short_quote", 1]]);
  const explicit = plain(status.describeBriefStatus({ ...base, claims_dropped: 0 }));
  assert.equal(explicit.guard.available, true);
  assert.equal(explicit.guard.dropped, 0);
  assert.equal(plain(status.describeBriefStatus({ ...base, claims_dropped: 1.5 })).guard.available, false);
});

test("timestamp is fixed UTC; invalid values are absent", () => {
  assert.equal(status.formatCreatedAt(1765324800000), "2025-12-10 00:00:00 UTC");
  for (const bad of [0, -1, NaN, "1", null, undefined, 8.64e16]) assert.equal(status.formatCreatedAt(bad), null);
});

test("no BriefResult yet: pending is 'Đang tạo', not_requested is 'no brief'; ready/failed need a result", () => {
  const pending = plain(status.describeAlertBriefStatus("pending"));
  assert.equal(pending.origin, "pending");
  assert.equal(pending.originLabel, "Đang tạo");
  assert.equal(pending.originBasis, "alert");
  assert.equal(pending.reason, null);
  assert.equal(pending.modelVersion, null);
  const none = plain(status.describeAlertBriefStatus("not_requested"));
  assert.equal(none.origin, "none");
  assert.match(none.originLabel, /Không có brief/);
  assert.match(none.trustNote, /dữ liệu flow/);
  for (const other of ["ready", "failed", undefined, null, "PENDING", 1]) {
    assert.equal(status.describeAlertBriefStatus(other), null, String(other));
  }
});

test("badge wording never shows score as probability nor claims confirmed intrusion or safety", () => {
  const texts = [status.STATUS_DISCLAIMER];
  for (const alertStatus of ["pending", "not_requested"]) {
    const view = status.describeAlertBriefStatus(alertStatus);
    texts.push(view.originLabel, view.trustNote, view.guard.note);
  }
  for (const brief of [base, { ...base, status: "failure" }, { ...base, model_version: "fake" },
    { ...base, model_version: "openrouter:google/gemini-3.5-flash-lite" },
    { ...base, model_version: "template-fallback-v1" }, { ...base, model_version: null }]) {
    const view = status.describeBriefStatus(brief);
    texts.push(view.originLabel, view.trustNote, view.guard.note);
  }
  for (const text of texts) {
    assert.doesNotMatch(text, /%|xác suất|probability/i, text);
    assert.doesNotMatch(text, /đã xác nhận|confirmed|an toàn|safe|verified|đã xác minh/i, text);
  }
  assert.match(status.STATUS_DISCLAIMER, /không phải mức xác nhận sự cố/);
});
