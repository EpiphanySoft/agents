// A message's words made from its code (CLAUDE.md, "Messages an app shows"): the same formatter as
// messages.py beside this file, for JavaScript, with the same subset of ICU MessageFormat ({name},
// plural, select, '' and quoted literals) and the same errors. Both pass cases.json
// (test_messages.py runs this one with node). Plural categories come from Intl.PluralRules for the
// locale given, English by default. Standard library only.
//
//   const m = messages.messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}"});
//   m.format("files-removed", {n: 3});      // "3 files removed"
//
// In a browser, as a plain <script>, it defines the global `messages`; in node, module.exports.
// A project copies this file into its own source and keeps a test that the copy matches the one at
// its agents/ pin.
(function (root) {
    "use strict";

    class MessageError extends Error {}

    const NAME = /[A-Za-z_][A-Za-z0-9_-]*/y;
    const KEY = /=-?\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_-]*/y;
    const CATEGORIES = new Set(["zero", "one", "two", "few", "many", "other"]);
    const POUND = {pound: true};

    function match(re, s, i) {
        re.lastIndex = i;
        const m = re.exec(s);
        return m ? m[0] : null;
    }

    function skip(s, i) {
        while (i < s.length && /\s/.test(s[i])) i++;
        return i;
    }

    function parse(template) {
        const [nodes, i] = parseNodes(template, 0, false);
        if (i !== template.length) throw new MessageError(`unmatched '}' at ${i} in ${JSON.stringify(template)}`);
        return nodes;
    }

    function parseNodes(s, i, inPlural) {
        const nodes = [];
        let text = "";
        const flush = () => { if (text) { nodes.push(text); text = ""; } };
        while (i < s.length) {
            const c = s[i];
            if (c === "'") {
                if (s[i + 1] === "'") { text += "'"; i += 2; continue; }
                if (i + 1 < s.length && ("{}".includes(s[i + 1]) || (inPlural && s[i + 1] === "#"))) {
                    let j = i + 1;
                    for (;;) {
                        if (j >= s.length) throw new MessageError(`unclosed quote at ${i} in ${JSON.stringify(s)}`);
                        if (s[j] === "'") {
                            if (s[j + 1] === "'") { text += "'"; j += 2; continue; }
                            break;
                        }
                        text += s[j];
                        j++;
                    }
                    i = j + 1;
                    continue;
                }
                text += "'";
                i++;
            } else if (c === "{") {
                flush();
                let node;
                [node, i] = parseArgument(s, i + 1, inPlural);
                nodes.push(node);
            } else if (c === "}") {
                break;
            } else if (c === "#" && inPlural) {
                flush();
                nodes.push(POUND);
                i++;
            } else {
                text += c;
                i++;
            }
        }
        flush();
        return [nodes, i];
    }

    function parseArgument(s, i, inPlural) {
        const q = JSON.stringify(s);
        i = skip(s, i);
        const name = match(NAME, s, i);
        if (!name) throw new MessageError(`no argument name at ${i} in ${q}`);
        i = skip(s, i + name.length);
        if (s[i] === "}") return [{arg: name}, i + 1];
        if (s[i] !== ",") throw new MessageError(`expected ',' or '}' after ${JSON.stringify(name)} in ${q}`);
        i = skip(s, i + 1);
        const kind = match(NAME, s, i) || "";
        if (kind !== "plural" && kind !== "select") {
            throw new MessageError(`unsupported argument type ${JSON.stringify(kind)} in ${q} (plural or select)`);
        }
        i = skip(s, i + kind.length);
        if (s[i] !== ",") throw new MessageError(`expected ',' after ${JSON.stringify(kind)} in ${q}`);
        i++;
        const options = new Map();
        for (;;) {
            i = skip(s, i);
            if (i >= s.length) throw new MessageError(`unclosed ${kind} in ${q}`);
            if (s[i] === "}") break;
            const key = match(KEY, s, i);
            if (!key) throw new MessageError(`expected a case key at ${i} in ${q}`);
            if (kind === "plural" && !key.startsWith("=") && !CATEGORIES.has(key)) {
                throw new MessageError(`unknown plural category ${JSON.stringify(key)} in ${q}`);
            }
            if (kind === "select" && key.startsWith("=")) {
                throw new MessageError(`a select case is a word, not ${JSON.stringify(key)}, in ${q}`);
            }
            if (options.has(key)) throw new MessageError(`case ${JSON.stringify(key)} given twice in ${q}`);
            i = skip(s, i + key.length);
            if (s[i] !== "{") throw new MessageError(`expected '{' after case ${JSON.stringify(key)} in ${q}`);
            let sub;
            [sub, i] = parseNodes(s, i + 1, inPlural || kind === "plural");
            if (s[i] !== "}") throw new MessageError(`unclosed case ${JSON.stringify(key)} in ${q}`);
            options.set(key, sub);
            i++;
        }
        if (!options.has("other")) throw new MessageError(`${kind} ${JSON.stringify(name)} has no 'other' case in ${q}`);
        return [{[kind]: name, options}, i + 1];
    }

    function isNumber(v) {
        return typeof v === "number" && Number.isFinite(v);
    }

    function text(v) {
        if (typeof v === "string") return v;
        if (isNumber(v)) return String(v);
        throw new MessageError(`a value is text or a number, not ${JSON.stringify(v)}`);
    }

    function value(values, name) {
        if (!Object.prototype.hasOwnProperty.call(values, name)) throw new MessageError(`no value for ${JSON.stringify(name)}`);
        return values[name];
    }

    function format(nodes, values, rules, number) {
        let out = "";
        for (const node of nodes) {
            if (typeof node === "string") out += node;
            else if (node === POUND) out += String(number);
            else if ("arg" in node) out += text(value(values, node.arg));
            else if ("plural" in node) {
                const n = value(values, node.plural);
                if (!isNumber(n)) throw new MessageError(`plural ${JSON.stringify(node.plural)} needs a number, not ${JSON.stringify(n)}`);
                let key = null;
                for (const k of node.options.keys()) if (k.startsWith("=") && Number(k.slice(1)) === n) { key = k; break; }
                key = key || rules.select(n);
                out += format(node.options.get(key) || node.options.get("other"), values, rules, n);
            } else {
                const key = text(value(values, node.select));
                out += format(node.options.get(key) || node.options.get("other"), values, rules, number);
            }
        }
        return out;
    }

    function names(nodes, found) {
        for (const node of nodes) {
            if (typeof node === "string" || node === POUND) continue;
            found.add(node.arg || node.plural || node.select);
            if (node.options) for (const sub of node.options.values()) names(sub, found);
        }
        return found;
    }

    function formatTemplate(template, values, locale) {
        return format(parse(template), values || {}, new Intl.PluralRules(locale || "en"), null);
    }

    // A project's table of codes to templates: every template is parsed when it is loaded.
    function messages(table, locale) {
        const rules = new Intl.PluralRules(locale || "en");
        const parsed = new Map();
        for (const [code, template] of Object.entries(table)) {
            try { parsed.set(code, parse(template)); } catch (e) {
                if (e instanceof MessageError) throw new MessageError(`${code}: ${e.message}`);
                throw e;
            }
        }
        const nodesOf = (code) => {
            if (!parsed.has(code)) throw new MessageError(`no message ${JSON.stringify(code)}`);
            return parsed.get(code);
        };
        return {
            format(code, values) {
                const nodes = nodesOf(code);
                try { return format(nodes, values || {}, rules, null); } catch (e) {
                    if (e instanceof MessageError) throw new MessageError(`${code}: ${e.message}`);
                    throw e;
                }
            },
            names(code) { return names(nodesOf(code), new Set()); },
            codes() { return [...parsed.keys()].sort(); },
        };
    }

    const api = {MessageError, parse, formatTemplate, messages};
    if (typeof module === "object" && module.exports) module.exports = api;
    else root.messages = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
