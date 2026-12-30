// node messages/test_cases.js: messages.js against cases.json, and its table's checks. Prints each
// failure and exits 1 if there is one. test_messages.py runs it.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const {MessageError, formatTemplate, messages} = require("./messages.js");

const data = JSON.parse(fs.readFileSync(path.join(__dirname, "cases.json"), "utf8"));
const failures = [];
const same = (a, b) => { try { assert.deepStrictEqual(a, b); return true; } catch (e) { return false; } };

// The cases' types, the same in test_messages.py (cases.json's "about" says what each makes).
const TYPES = {
    money: (value, style) => (style === undefined ? `$${value}` : style === "code" ? `${value} USD` : `${value} (${style})`),
    date: (value) => `${value.slice(5, 7)}/${value.slice(8, 10)}/${value.slice(0, 4)}`,
    bad: () => 5,
};

// A row of cases.json's "numbers" as a case: its number through {n, number} with its style.
function numbered(row) {
    const c = {template: "style" in row ? `{n, number, ${row.style}}` : "{n, number}", values: {n: row.number}};
    if ("error" in row) return {...c, error: row.error};
    return {...c, text: row.text, parts: [{value: "n", text: row.text, type: "number"}]};
}
const cases = data.cases.concat(data.numbers.map(numbered));

// A value as the case means it: {"special": "NaN"} is that number, which JSON can't write.
function special(value) {
    const named = value !== null && typeof value === "object" && !Array.isArray(value) && Object.keys(value).join() === "special";
    return named ? Number(value.special) : value;
}

// Each case as a table of one message, loaded with the case's tags and types: a template the table
// refuses when it loads and values it refuses when asked are both the case's error, in the case's
// words: what each message starts with, a " read as a ', after the code a table puts first.
for (const c of cases) {
    const label = JSON.stringify(c.template) + " " + JSON.stringify(c.values);
    const given = {tags: c.tags, types: Object.fromEntries((c.types || []).map((name) => [name, TYPES[name]]))};
    const values = Object.fromEntries(Object.entries(c.values).map(([name, value]) => [name, special(value)]));
    const refused = [];
    const made = [() => messages({"case": c.template}, given).format("case", values),
                  () => messages({"case": c.template}, given).formatParts("case", values),
                  () => formatTemplate(c.template, values, given)].map((make) => {
        try { return make(); } catch (e) {
            if (!(e instanceof MessageError)) failures.push(`${label}: ${e.name}, not a MessageError: ${e.message}`);
            refused.push(e.message);
            return undefined;
        }
    });
    if ("error" in c) {
        const starts = ["case: " + c.error, "case: " + c.error, c.error];
        if (refused.length !== made.length) failures.push(`${label}: made ${JSON.stringify(made)}, expected an error from each`);
        else if (typeof c.error !== "string" || !c.error) failures.push(`${label}: its "error" is the refusal's words, not ${JSON.stringify(c.error)}`);
        else refused.forEach((message, k) => {
            if (!message.replace(/"/g, "'").startsWith(starts[k])) failures.push(`${label}: refused with ${JSON.stringify(message)}, expected ${JSON.stringify(starts[k])}`);
        });
    } else if (refused.length) failures.push(`${label}: refused (${refused[0]}), expected ${JSON.stringify(c.text)}`);
    else if (made[0] !== c.text) failures.push(`${label}: made ${JSON.stringify(made[0])}, expected ${JSON.stringify(c.text)}`);
    else if (!same(made[1], c.parts)) failures.push(`${label}: made the parts ${JSON.stringify(made[1])}, expected ${JSON.stringify(c.parts)}`);
    else if (made[2] !== c.text) failures.push(`${label}: formatTemplate made ${JSON.stringify(made[2])}, expected ${JSON.stringify(c.text)}`);
}

function expectError(what, fn, part) {
    try { fn(); failures.push(`${what}: no error`); } catch (e) {
        if (!(e instanceof MessageError) || !e.message.includes(part)) failures.push(`${what}: ${e.name}: ${e.message}`);
    }
}
const m = messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}", "named": "{a} {b, select, x {{c}} other {}}",
                    "tagged": "<fix>{d}</fix> {e, plural, other {<b>{f}</b> {g, number} {h, money}}}"}, {tags: ["fix", "b"], types: {money: TYPES.money}});
if (m.format("files-removed", {n: 2}) !== "2 files removed") failures.push("table: format");
if (!same(m.formatParts("files-removed", {n: 2}), [{value: "n", text: "2", type: "number"}, " files removed"])) failures.push("table: formatParts");
if ([...m.names("named")].sort().join(",") !== "a,b,c") failures.push("table: names");
if ([...m.names("tagged")].sort().join(",") !== "d,e,f,g,h") failures.push("table: names, with tags and types, which aren't values");
if (m.codes().join(",") !== "files-removed,named,tagged") failures.push("table: codes");
expectError("table: unknown code", () => m.format("nope", {}), "no message");
expectError("table: unknown code, in parts", () => m.formatParts("nope", {}), "no message");
expectError("table: unknown code, its names", () => m.names("nope"), "no message");
expectError("table: bad template named by its code", () => messages({"bad-one": "{x"}), "bad-one:");
expectError("table: missing value named by its code", () => m.format("files-removed", {}), "files-removed:");
expectError("table: missing value named by its code, in parts", () => m.formatParts("files-removed", {}), "files-removed:");
expectError("table: an unmapped tag named by its code, when the table loads", () => messages({"sync-failed": "<fix>x</fix>"}, {tags: ["b"]}), "sync-failed: tag <fix>");
expectError("a template alone: an unmapped tag", () => formatTemplate("<fix>x</fix>", {}), "tag <fix>");
if (formatTemplate("<fix>x</fix>", {}, {tags: new Set(["fix"])}) !== "x") failures.push("a template alone: its tags as a set");
// one name alone would be read as its letters
expectError("table: tags as one name", () => messages({a: "<f>x</f>"}, {tags: "fix"}), 'tags are a list of names, not "fix"');
expectError("a template alone: tags as one name", () => formatTemplate("<f>x</f>", {}, {tags: "fix"}), "tags are a list of names");

expectError("table: a type with no function named by its code, when the table loads",
            () => messages({ok: "{n, number}", due: "Due {d, date}"}, {types: {money: TYPES.money}}), "due: type \"date\" has no function");
for (const name of ["number", "plural", "select"]) {
    expectError(`table: a project's type named ${name}`, () => messages({}, {types: {[name]: TYPES.money}}), `type "${name}" is built in`);
}
expectError("table: a type that is no function", () => messages({}, {types: {money: "$"}}), 'type "money" is given a function, not "$"');
expectError("table: a type that makes no text", () => messages({c: "{a, bad}"}, {types: TYPES}).format("c", {a: 1}), 'type "bad" made 5 of "a", not text');
const seen = [];
const typed = messages({c: "{a, money}{b, money, in words }"}, {types: {money: (value, style) => { seen.push([value, style]); return ""; }}});
if (typed.format("c", {a: 1.5, b: null}) !== "" || !same(seen, [[1.5, undefined], [null, "in words"]])) failures.push("table: a type's function is given the value as it is, and the style or undefined");

// A type's function that fails by an error of its own: that error, as it is.
try {
    messages({c: "{a, boom}"}, {types: {boom: () => { throw new RangeError("its own"); }}}).format("c", {a: 1});
    failures.push("table: a type's own error: no error");
} catch (e) {
    if (!(e instanceof RangeError) || e.message !== "its own") failures.push(`table: a type's own error came as ${e.name}: ${e.message}`);
}

// As a page's plain <script>, where there is no `module`: the global `messages`.
const page = {};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, "messages.js"), "utf8"), page, {filename: path.join(__dirname, "messages.js")});
if (!page.messages || page.messages.messages({c: "{n, number} <b>rows</b>"}, {tags: ["b"]}).format("c", {n: 1234}) !== "1,234 rows") {
    failures.push("as a page's script: the global `messages`");
}

// What JSON can't write, and what only JavaScript has: each is refused as a MessageError.
for (const template of ["{n}", "{n, number}", "{n, number, ::.00}", "{n, plural, other {#}}"]) {
    for (const never of [NaN, Infinity, -Infinity, true, false, undefined, null, 10n, 2n ** 60n, {}, [], () => 1, Symbol.iterator,
                         2 ** 53, -(2 ** 53), 1e21, Number.MAX_VALUE]) {
        expectError(`${template} with ${String(never)}`, () => formatTemplate(template, {n: never}), "n");
    }
}
if (formatTemplate("{n, number}", {n: Number.MAX_SAFE_INTEGER}) !== "9,007,199,254,740,991") failures.push("the last number taken");
if (formatTemplate("{n, number}", {n: Number.MIN_VALUE}) !== "0." + "0".repeat(323) + "5") failures.push("the smallest number, in plain digits");
if (formatTemplate("{n, number, ::.##}", {n: Number.MIN_VALUE}) !== "0") failures.push("the smallest number, rounded");
if (formatTemplate("{n, number}", {n: 0.1 + 0.2}) !== "0.30000000000000004") failures.push("a number's own digits");
const long = "1" + "0".repeat(5000);
if (formatTemplate("{n, number}", {n: long}) !== "100" + ",000".repeat(1666)) failures.push("a string of 5,001 digits");
if (formatTemplate("{n, number, ::precision-integer rounding-mode-half-up}", {n: long + ".5"}) !== "100" + ",000".repeat(1665) + ",001") {
    failures.push("a string of 5,001 digits, rounded");
}

for (const f of failures) console.log(f);
console.log(`${cases.length} cases, ${failures.length} failures`);
process.exit(failures.length ? 1 : 0);
