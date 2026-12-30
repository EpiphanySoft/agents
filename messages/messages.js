// A message's words made from its code (CLAUDE.md, "Messages an app shows"): the same formatter as
// messages.py beside this file, for JavaScript, with the same subset of ICU MessageFormat ({name},
// plural, select, <name>...</name> tags, '' and quoted literals) and the same errors; that file's
// top describes the subset. Both pass cases.json (test_messages.py runs this one with node).
// Plural categories come from Intl.PluralRules for the locale given, English by default. Standard
// library only.
//
//   const m = messages.messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}"});
//   m.format("files-removed", {n: 3});      // "3 files removed"
//
// Tags are FormatJS's rich text (intl-messageformat), an extension, not ICU's own: a name with no
// attributes around words, values and other tags. A template holds no markup, only these names;
// the screen maps each name to a component. The table is given the names its screens map
// (`tags`), and a template with any other tag fails when the table loads.
//
// `format` gives the words as one text, the tags dropped and their words kept. `formatParts` gives
// them in pieces: "text", {value: name, text: "..."} for a value, {tag: name, parts: [...]} for a
// tag, which holds its own pieces.
//
//   const m = messages.messages({"sync-failed": "Sync failed: {cause} (<fix>Change Credentials</fix>)"}, {tags: ["fix"]});
//   m.formatParts("sync-failed", {cause: "credentials expired"});
//   // ["Sync failed: ", {value: "cause", text: "credentials expired"}, " (",
//   //  {tag: "fix", parts: ["Change Credentials"]}, ")"]
//
// The output is text, never markup. A value is never read as a template or as a tag: a value
// "<script>alert(1)</script>" comes out as those characters. So every piece goes to the page as
// text (a text node, textContent, the framework's own escaping), never through an HTML sink
// (innerHTML, dangerouslySetInnerHTML), and what writes HTML escapes each piece as it writes it.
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
        if (i !== template.length) {
            const what = template[i] === "}" ? "'}'" : "closing tag";
            throw new MessageError(`unmatched ${what} at ${i} in ${JSON.stringify(template)}`);
        }
        return nodes;
    }

    // The nodes from s[i] up to where they end: the text's end, a } or a closing tag, which is the
    // caller's to match.
    function parseNodes(s, i, inPlural) {
        const nodes = [];
        let text = "";
        const flush = () => { if (text) { nodes.push(text); text = ""; } };
        while (i < s.length) {
            const c = s[i];
            if (c === "'") {
                if (s[i + 1] === "'") { text += "'"; i += 2; continue; }
                if (i + 1 < s.length && ("{}<".includes(s[i + 1]) || (inPlural && s[i + 1] === "#"))) {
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
            } else if (c === "}" || s.startsWith("</", i)) {
                break;
            } else if (c === "<") {
                flush();
                let node;
                [node, i] = parseTag(s, i, inPlural);
                nodes.push(node);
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

    function parseTag(s, i, inPlural) {
        const q = JSON.stringify(s);
        const name = match(NAME, s, i + 1);
        if (!name || s[i + 1 + name.length] !== ">") {
            throw new MessageError(`'<' at ${i} starts no tag in ${q} (a literal < is quoted: '<')`);
        }
        const [sub, j] = parseNodes(s, i + name.length + 2, inPlural);
        const close = `</${name}>`;
        if (!s.startsWith(close, j)) throw new MessageError(`tag <${name}> at ${i} has no ${close} where it ends in ${q}`);
        return [{tag: name, nodes: sub}, j + close.length];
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

    // What holds nodes of its own: a tag's, or each case's of a plural or select.
    function held(node) {
        if (typeof node === "string" || node === POUND) return [];
        if ("tag" in node) return [node.nodes];
        return node.options ? [...node.options.values()] : [];
    }

    function tagsOf(nodes, found) {
        for (const node of nodes) {
            if (typeof node === "object" && "tag" in node) found.add(node.tag);
            for (const sub of held(node)) tagsOf(sub, found);
        }
        return found;
    }

    // The template's nodes, every tag in them one of `tags`.
    function checked(template, tags) {
        const nodes = parse(template);
        const mapped = new Set(tags || []);
        const unmapped = [...tagsOf(nodes, new Set())].filter((t) => !mapped.has(t)).sort();
        if (unmapped.length) {
            throw new MessageError(`tag <${unmapped[0]}> isn't one of the table's tags in ${JSON.stringify(template)}`);
        }
        return nodes;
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

    // The nodes' pieces for these values: text, {value, text} and {tag, parts}, text beside text
    // made one piece. `pound` is the [name, number] of the plural a # stands for.
    function pieces(nodes, values, rules, pound) {
        const out = [];
        const add = (piece) => {
            if (typeof piece === "string" && out.length && typeof out[out.length - 1] === "string") out[out.length - 1] += piece;
            else if (piece !== "") out.push(piece);
        };
        for (const node of nodes) {
            if (typeof node === "string") add(node);
            else if (node === POUND) add({value: pound[0], text: String(pound[1])});
            else if ("arg" in node) add({value: node.arg, text: text(value(values, node.arg))});
            else if ("tag" in node) add({tag: node.tag, parts: pieces(node.nodes, values, rules, pound)});
            else if ("plural" in node) {
                const n = value(values, node.plural);
                if (!isNumber(n)) throw new MessageError(`plural ${JSON.stringify(node.plural)} needs a number, not ${JSON.stringify(n)}`);
                let key = null;
                for (const k of node.options.keys()) if (k.startsWith("=") && Number(k.slice(1)) === n) { key = k; break; }
                key = key || rules.select(n);
                pieces(node.options.get(key) || node.options.get("other"), values, rules, [node.plural, n]).forEach(add);
            } else {
                const key = text(value(values, node.select));
                pieces(node.options.get(key) || node.options.get("other"), values, rules, pound).forEach(add);
            }
        }
        return out;
    }

    // The pieces' words as one text: the tags dropped, their words kept.
    function joined(parts) {
        return parts.map((p) => (typeof p === "string" ? p : "text" in p ? p.text : joined(p.parts))).join("");
    }

    function names(nodes, found) {
        for (const node of nodes) {
            if (typeof node === "object" && node !== POUND && !("tag" in node)) found.add(node.arg || node.plural || node.select);
            for (const sub of held(node)) names(sub, found);
        }
        return found;
    }

    // The template's words for these values, as one text. `options`: {locale, tags}.
    function formatTemplate(template, values, options) {
        const {locale, tags} = options || {};
        return joined(pieces(checked(template, tags), values || {}, new Intl.PluralRules(locale || "en"), null));
    }

    // A project's table of codes to templates: every template is parsed when it is loaded.
    // `options`: {locale, tags}, the tags being the names the project's screens map.
    function messages(table, options) {
        const {locale, tags} = options || {};
        const rules = new Intl.PluralRules(locale || "en");
        const parsed = new Map();
        const named = (code, fn) => {
            try { return fn(); } catch (e) {
                if (e instanceof MessageError) throw new MessageError(`${code}: ${e.message}`);
                throw e;
            }
        };
        for (const [code, template] of Object.entries(table)) named(code, () => parsed.set(code, checked(template, tags)));
        const nodesOf = (code) => {
            if (!parsed.has(code)) throw new MessageError(`no message ${JSON.stringify(code)}`);
            return parsed.get(code);
        };
        const formatParts = (code, values) => {
            const nodes = nodesOf(code);
            return named(code, () => pieces(nodes, values || {}, rules, null));
        };
        return {
            // The words in pieces: text, {value, text} for a value, {tag, parts} for a tag.
            formatParts,
            // The words as one text: the tags dropped, their words kept.
            format(code, values) { return joined(formatParts(code, values)); },
            names(code) { return names(nodesOf(code), new Set()); },
            codes() { return [...parsed.keys()].sort(); },
        };
    }

    const api = {MessageError, parse, formatTemplate, messages};
    if (typeof module === "object" && module.exports) module.exports = api;
    else root.messages = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
