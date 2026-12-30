// node messages/test_cases.js: messages.js against cases.json, and its table's checks. Prints each
// failure and exits 1 if there is one. test_messages.py runs it.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const {MessageError, formatTemplate, messages} = require("./messages.js");

const {cases} = JSON.parse(fs.readFileSync(path.join(__dirname, "cases.json"), "utf8"));
const failures = [];
const same = (a, b) => { try { assert.deepStrictEqual(a, b); return true; } catch (e) { return false; } };

// Each case as a table of one message, loaded with the case's tags: a template the table refuses
// when it loads and values it refuses when asked are both the case's error.
for (const c of cases) {
    const label = JSON.stringify(c.template) + " " + JSON.stringify(c.values);
    try {
        const m = messages({"case": c.template}, {tags: c.tags});
        const got = m.format("case", c.values);
        const parts = m.formatParts("case", c.values);
        const alone = formatTemplate(c.template, c.values, {tags: c.tags});
        if (c.error) failures.push(`${label}: made ${JSON.stringify(got)}, expected an error`);
        else if (got !== c.text) failures.push(`${label}: made ${JSON.stringify(got)}, expected ${JSON.stringify(c.text)}`);
        else if (!same(parts, c.parts)) failures.push(`${label}: made the parts ${JSON.stringify(parts)}, expected ${JSON.stringify(c.parts)}`);
        else if (alone !== c.text) failures.push(`${label}: formatTemplate made ${JSON.stringify(alone)}, expected ${JSON.stringify(c.text)}`);
    } catch (e) {
        if (!(e instanceof MessageError)) failures.push(`${label}: ${e.name}, not a MessageError: ${e.message}`);
        else if (!c.error) failures.push(`${label}: refused (${e.message}), expected ${JSON.stringify(c.text)}`);
    }
}

function expectError(what, fn, part) {
    try { fn(); failures.push(`${what}: no error`); } catch (e) {
        if (!(e instanceof MessageError) || !e.message.includes(part)) failures.push(`${what}: ${e.message}`);
    }
}
const m = messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}", "named": "{a} {b, select, x {{c}} other {}}",
                    "tagged": "<fix>{d}</fix> {e, plural, other {<b>{f}</b>}}"}, {tags: ["fix", "b"]});
if (m.format("files-removed", {n: 2}) !== "2 files removed") failures.push("table: format");
if (!same(m.formatParts("files-removed", {n: 2}), [{value: "n", text: "2"}, " files removed"])) failures.push("table: formatParts");
if ([...m.names("named")].sort().join(",") !== "a,b,c") failures.push("table: names");
if ([...m.names("tagged")].sort().join(",") !== "d,e,f") failures.push("table: names, with tags, which aren't values");
if (m.codes().join(",") !== "files-removed,named,tagged") failures.push("table: codes");
expectError("table: unknown code", () => m.format("nope", {}), "no message");
expectError("table: unknown code, in parts", () => m.formatParts("nope", {}), "no message");
expectError("table: bad template named by its code", () => messages({"bad-one": "{x"}), "bad-one:");
expectError("table: missing value named by its code", () => m.format("files-removed", {}), "files-removed:");
expectError("table: missing value named by its code, in parts", () => m.formatParts("files-removed", {}), "files-removed:");
expectError("table: an unmapped tag named by its code, when the table loads", () => messages({"sync-failed": "<fix>x</fix>"}, {tags: ["b"]}), "sync-failed: tag <fix>");
expectError("a template alone: an unmapped tag", () => formatTemplate("<fix>x</fix>", {}), "tag <fix>");

for (const f of failures) console.log(f);
console.log(`${cases.length} cases, ${failures.length} failures`);
process.exit(failures.length ? 1 : 0);
