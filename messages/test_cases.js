// node messages/test_cases.js: messages.js against cases.json, and its table's checks. Prints each
// failure and exits 1 if there is one. test_messages.py runs it.
"use strict";
const fs = require("fs");
const path = require("path");
const {MessageError, formatTemplate, messages} = require("./messages.js");

const {cases} = JSON.parse(fs.readFileSync(path.join(__dirname, "cases.json"), "utf8"));
const failures = [];
for (const c of cases) {
    const label = JSON.stringify(c.template) + " " + JSON.stringify(c.values);
    try {
        const got = formatTemplate(c.template, c.values);
        if (c.error) failures.push(`${label}: made ${JSON.stringify(got)}, expected an error`);
        else if (got !== c.text) failures.push(`${label}: made ${JSON.stringify(got)}, expected ${JSON.stringify(c.text)}`);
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
const m = messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}", "named": "{a} {b, select, x {{c}} other {}}"});
if (m.format("files-removed", {n: 2}) !== "2 files removed") failures.push("table: format");
if ([...m.names("named")].sort().join(",") !== "a,b,c") failures.push("table: names");
if (m.codes().join(",") !== "files-removed,named") failures.push("table: codes");
expectError("table: unknown code", () => m.format("nope", {}), "no message");
expectError("table: bad template named by its code", () => messages({"bad-one": "{x"}), "bad-one:");
expectError("table: missing value named by its code", () => m.format("files-removed", {}), "files-removed:");

for (const f of failures) console.log(f);
console.log(`${cases.length} cases, ${failures.length} failures`);
process.exit(failures.length ? 1 : 0);
