// A message's words made from its code (CLAUDE.md, "Messages an app shows"): the same formatter as
// messages.py beside this file, for JavaScript, with the same subset of ICU MessageFormat ({name},
// {n, number} with its skeletons, a project's own types, plural, select, <name>...</name> tags, ''
// and quoted literals) and the same errors; that file's top describes the subset. Both pass
// cases.json (test_messages.py runs this one with node). Plural categories come from
// Intl.PluralRules for the locale given, English by default. Standard library only.
//
//   const m = messages.messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}"});
//   m.format("files-removed", {n: 3});      // "3 files removed"
//
// Numbers. A number is written in plain digits, the same on both sides: its shortest form (what
// String() gives), with no exponent (1e-7 as "0.0000001"). NaN, the infinities and booleans are
// errors. So is a number past 2^53 (Number.MAX_SAFE_INTEGER is the last one taken): a number
// can't hold every integer from there on, so a larger one is given as a string of digits. A plain
// {n} writes those digits and no more, so a year or an id gets no comma.
//
// {n, number} never rounds: it writes the value's own digits, grouped by thousands, English's way
// (1,234.5), and also takes a decimal given as a string of digits ("-1234.50", written as given).
// A skeleton gives it places: ::.00 exactly two, ::.## at most two, ::.0# one or two,
// ::precision-integer none; and its rounding, half-even by default, as ICU's is, or
// "::.00 rounding-mode-half-up". Rounding is done on those decimal digits, never on the binary
// value behind a number (1.005 is 1.00499999... in binary, and a tie here). A zero has no sign.
//
// The digits, the rounding and the grouping are this file's own code, with no Intl.NumberFormat,
// so every runtime writes the same: an Intl.NumberFormat that takes a string of digits as an exact
// decimal and has a roundingMode isn't in node 18 (it rounds 2.5 to 3 whatever is asked, and reads
// "9007199254740993" as 9,007,199,254,740,992). The newest thing this file uses is
// Intl.PluralRules, which makes its lowest runtimes node 10, Chrome 63, Firefox 58 and Safari 13.
// The cases run on node 18 and on CI's node, and on nothing older.
//
// A project's own types ({d, date}, {a, money, code}) are written by functions it passes,
// {types: {money: fn}}: fn(value, style) gives the text, `style` being what follows the type in
// the template (undefined when nothing does). A template with a type that has no function fails
// when the table loads. A typed value has one type and style in its template, wherever it is
// written (in every case of a plural or select): a screen keys its style by the value's name, so a
// template that writes it two ways fails when the table loads too. A plain {a} beside it is fine.
//
// Tags are FormatJS's rich text (intl-messageformat), an extension, not ICU's own: a name with no
// attributes around words, values and other tags. A template holds no markup, only these names;
// the screen maps each name to a component. The table is given the names its screens map
// (`tags`), and a template with any other tag fails when the table loads.
//
// `format` gives the words as one text, the tags dropped and their words kept. `formatParts` gives
// them in pieces: "text", {value: name, text: "..."} for a value (a typed one, and a plural's #,
// also has type: "number", "money"), {tag: name, parts: [...]} for a tag, which holds its own
// pieces.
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
    const KEY = /=-?[0-9]+(?:\.[0-9]+)?|[A-Za-z_][A-Za-z0-9_-]*/y;
    const CATEGORIES = new Set(["zero", "one", "two", "few", "many", "other"]);
    const BUILT_IN = ["number", "plural", "select"];
    const POUND = {pound: true};
    const DIGITS = /^(-?)([0-9]+)(?:\.([0-9]+))?$/;
    const EXPONENT = /^(-?)([0-9])(?:\.([0-9]+))?e-([0-9]+)$/;  // String()'s form of a number below 0.000001
    const PLACES = /^\.(0*)(#*)$/;

    function match(re, s, i) {
        re.lastIndex = i;
        const m = re.exec(s);
        return m ? m[0] : null;
    }

    function skip(s, i) {
        while (i < s.length && /\s/.test(s[i])) i++;
        return i;
    }

    // A value as an error names it: JSON's form where it has one.
    function shown(v) {
        return typeof v === "string" || Array.isArray(v) || v === null ? JSON.stringify(v) : String(v);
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
                if (i + 1 < s.length && ("{}<>".includes(s[i + 1]) || (inPlural && s[i + 1] === "#"))) {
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
        const kind = match(NAME, s, i);
        if (!kind) throw new MessageError(`no argument type after ${JSON.stringify(name)} in ${q}`);
        i = skip(s, i + kind.length);
        if (kind !== "plural" && kind !== "select") return parseTyped(s, i, name, kind);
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

    // A typed argument from after its type: {n, number}, or with a style, which runs to the
    // argument's end and is the type's to read: {n, number, ::.00}, {d, date, short}.
    function parseTyped(s, i, name, kind) {
        const q = JSON.stringify(s);
        const node = {typed: name, type: kind};
        if (s[i] === ",") {
            const end = s.indexOf("}", i);
            node.style = s.slice(i + 1, end < 0 ? s.length : end).trim();
            if (!node.style || /[{'<]/.test(node.style)) {
                throw new MessageError(`type ${JSON.stringify(kind)} has no style, or one with a {, ' or <, after its ',' in ${q}`);
            }
            i = end;
        }
        if (i < 0 || s[i] !== "}") throw new MessageError(`expected ',' or '}' after type ${JSON.stringify(kind)} in ${q}`);
        if (kind === "number" && node.style !== undefined) node.places = skeleton(node.style, q);
        return [node, i + 1];
    }

    // What a number's skeleton asks: the least places, the most, and whether a tie rounds half-up.
    function skeleton(style, q) {
        const named = JSON.stringify(style);
        if (!style.startsWith("::")) throw new MessageError(`number style ${named} isn't a skeleton ('::.00') in ${q}`);
        let places = null;
        let halfUp = null;
        for (const part of style.slice(2).split(/\s+/).filter(Boolean)) {
            const m = PLACES.exec(part);
            if (part === "precision-integer" || (m && part !== ".")) {
                if (places) throw new MessageError(`number skeleton ${named} gives its places twice in ${q}`);
                places = m ? [m[1].length, m[1].length + m[2].length] : [0, 0];
            } else if (part === "rounding-mode-half-even" || part === "rounding-mode-half-up") {
                if (halfUp !== null) throw new MessageError(`number skeleton ${named} gives its rounding twice in ${q}`);
                halfUp = part === "rounding-mode-half-up";
            } else {
                throw new MessageError(`unsupported number skeleton part ${JSON.stringify(part)} in ${q}`);
            }
        }
        if (!places) throw new MessageError(`number skeleton ${named} gives no places in ${q}`);
        return {least: places[0], most: places[1], halfUp: halfUp === true};
    }

    // Every node that isn't text or a #, then those in what it holds: a tag's nodes, and each
    // case's of a plural or select.
    function walk(nodes, seen) {
        for (const node of nodes) {
            if (typeof node === "string" || node === POUND) continue;
            seen(node);
            if ("tag" in node) walk(node.nodes, seen);
            else if (node.options) for (const sub of node.options.values()) walk(sub, seen);
        }
    }

    // A typed argument as a template writes it: {a, money} or {a, money, whole}.
    function shape(name, kind, style) {
        return `{${name}, ${kind}${style === undefined ? "" : ", " + style}}`;
    }

    // The template's nodes, every tag in them one of `tags`, every type `number` or one of `types`,
    // and each typed value given one type and style wherever it is written: a screen keys a value's
    // style by its name, so a value written two ways would be drawn one of them wrongly.
    function checked(template, tags, types) {
        const nodes = parse(template);
        const q = JSON.stringify(template);
        const typed = new Map();
        walk(nodes, (node) => {
            if ("tag" in node && !tags.has(node.tag)) throw new MessageError(`tag <${node.tag}> isn't one of the table's tags in ${q}`);
            if (!("typed" in node)) return;
            if (node.type !== "number" && !types.has(node.type)) {
                throw new MessageError(`type ${JSON.stringify(node.type)} has no function in ${q} (number is built in)`);
            }
            if (!typed.has(node.typed)) typed.set(node.typed, node);
            const first = typed.get(node.typed);
            if (first.type !== node.type || first.style !== node.style) {
                const two = `${shape(node.typed, first.type, first.style)} and ${shape(node.typed, node.type, node.style)}`;
                throw new MessageError(`value ${JSON.stringify(node.typed)} is drawn in two styles, ${two}, in ${q}`);
            }
        });
        return nodes;
    }

    // The project's types as given, each a function and none a built-in's name.
    function typesOf(types) {
        const out = new Map();
        for (const [kind, fn] of Object.entries(types || {})) {
            if (BUILT_IN.includes(kind)) throw new MessageError(`type ${JSON.stringify(kind)} is built in: a project's type has a name of its own`);
            if (typeof fn !== "function") throw new MessageError(`type ${JSON.stringify(kind)} is given a function, not ${shown(fn)}`);
            out.set(kind, fn);
        }
        return out;
    }

    // The tag names as given: an array or a set of them, never one name alone.
    function tagsOf(tags) {
        if (typeof tags === "string") throw new MessageError(`tags are a list of names, not ${shown(tags)}`);
        return new Set(tags || []);
    }

    // A number in plain digits, the same on both sides: its shortest form with no exponent.
    function digits(n) {
        if (typeof n !== "number") throw new MessageError(`a number is needed, not ${shown(n)}`);
        if (!Number.isFinite(n)) throw new MessageError(`a number is finite, not ${n}`);
        if (Math.abs(n) > Number.MAX_SAFE_INTEGER) throw new MessageError(`a number past 2^53 is given as a string of digits, not ${n}`);
        const s = String(n);
        const m = EXPONENT.exec(s);
        return m ? `${m[1]}0.${"0".repeat(Number(m[4]) - 1)}${m[2]}${m[3] || ""}` : s;
    }

    // A string of digits and one more: "099" is "100", "999" is "1000".
    function increment(d) {
        let i = d.length - 1;
        while (i >= 0 && d[i] === "9") i--;
        const zeros = "0".repeat(d.length - 1 - i);
        return (i < 0 ? "1" : d.slice(0, i) + (Number(d[i]) + 1)) + zeros;
    }

    // What {n, number} writes: the value's own digits, grouped by thousands, at the skeleton's
    // places when it has one. The value is a number, or a decimal as a string of digits.
    function number(v, places) {
        const m = DIGITS.exec(typeof v === "string" ? v : digits(v));
        if (!m) throw new MessageError(`a number given as text is digits ('-1234.50'), not ${shown(v)}`);
        let sign = m[1];
        let whole = m[2];
        let fraction = m[3] || "";
        if (places) {
            if (fraction.length > places.most) {
                // on the decimal digits: what is cut off against a half, a tie by the mode
                const cut = fraction.slice(places.most);
                let kept = whole + fraction.slice(0, places.most);
                const tie = cut[0] === "5" && /^0*$/.test(cut.slice(1));
                if (tie ? places.halfUp || "13579".includes(kept[kept.length - 1]) : cut[0] >= "5") kept = increment(kept);
                whole = kept.slice(0, kept.length - places.most);
                fraction = kept.slice(kept.length - places.most);
            }
            fraction = fraction.padEnd(places.least, "0");
            let end = fraction.length;
            while (end > places.least && fraction[end - 1] === "0") end--;
            fraction = fraction.slice(0, end);
        }
        whole = whole.replace(/^0+(?=[0-9])/, "");
        if (/^0*$/.test(whole + fraction)) sign = "";  // a zero has no sign
        const first = whole.length % 3 || 3;
        let grouped = whole.slice(0, first);
        for (let i = first; i < whole.length; i += 3) grouped += "," + whole.slice(i, i + 3);
        return sign + grouped + (fraction ? "." + fraction : "");
    }

    function text(v) {
        if (typeof v === "string") return v;
        if (typeof v === "number") return digits(v);
        throw new MessageError(`a value is text or a number, not ${shown(v)}`);
    }

    function value(values, name) {
        if (!Object.prototype.hasOwnProperty.call(values, name)) throw new MessageError(`no value for ${JSON.stringify(name)}`);
        return values[name];
    }

    // The nodes' pieces for these values: text, {value, text} and {tag, parts}, text beside text
    // made one piece. `at` is what every node of a message is formatted with: its values, plural
    // rules and types; `pound` is the piece a # stands for: its plural's number.
    function pieces(nodes, at, pound) {
        const out = [];
        const add = (piece) => {
            if (typeof piece === "string" && out.length && typeof out[out.length - 1] === "string") out[out.length - 1] += piece;
            else out.push(piece);
        };
        for (const node of nodes) {
            if (typeof node === "string") add(node);
            else if (node === POUND) add({...pound});
            else if ("arg" in node) add({value: node.arg, text: text(value(at.values, node.arg))});
            else if ("typed" in node) {
                const v = value(at.values, node.typed);
                const made = node.type === "number" ? number(v, node.places) : at.types.get(node.type)(v, node.style);
                if (typeof made !== "string") {
                    throw new MessageError(`type ${JSON.stringify(node.type)} made ${shown(made)} of ${JSON.stringify(node.typed)}, not text`);
                }
                add({value: node.typed, text: made, type: node.type});
            } else if ("tag" in node) add({tag: node.tag, parts: pieces(node.nodes, at, pound)});
            else if ("plural" in node) {
                const n = value(at.values, node.plural);
                if (typeof n !== "number") throw new MessageError(`plural ${JSON.stringify(node.plural)} needs a number, not ${shown(n)}`);
                const own = {value: node.plural, text: number(n), type: "number"};
                let key = null;
                for (const k of node.options.keys()) if (k.startsWith("=") && Number(k.slice(1)) === n) { key = k; break; }
                key = key || at.rules.select(n);
                pieces(node.options.get(key) || node.options.get("other"), at, own).forEach(add);
            } else {
                const key = text(value(at.values, node.select));
                pieces(node.options.get(key) || node.options.get("other"), at, pound).forEach(add);
            }
        }
        return out;
    }

    // The pieces' words as one text: the tags dropped, their words kept.
    function joined(parts) {
        return parts.map((p) => (typeof p === "string" ? p : "text" in p ? p.text : joined(p.parts))).join("");
    }

    // The template's words for these values, as one text. `options`: {locale, types, tags}.
    function formatTemplate(template, values, options) {
        const {locale, types, tags} = options || {};
        const made = typesOf(types);
        const nodes = checked(template, tagsOf(tags), made);
        return joined(pieces(nodes, {values: values || {}, rules: new Intl.PluralRules(locale || "en"), types: made}, null));
    }

    // A project's table of codes to templates: every template is parsed when it is loaded.
    // `options`: {locale, types, tags}. `types` are the functions that write the project's own
    // types ({money: fn}, fn(value, style) giving text), and `tags` the tag names its screens map:
    // a template with any other type or tag fails when the table loads.
    function messages(table, options) {
        const {locale, types, tags} = options || {};
        const rules = new Intl.PluralRules(locale || "en");
        const made = typesOf(types);
        const mapped = tagsOf(tags);
        const parsed = new Map();
        const named = (code, fn) => {
            try { return fn(); } catch (e) {
                if (e instanceof MessageError) throw new MessageError(`${code}: ${e.message}`);
                throw e;
            }
        };
        for (const [code, template] of Object.entries(table)) named(code, () => parsed.set(code, checked(template, mapped, made)));
        const nodesOf = (code) => {
            if (!parsed.has(code)) throw new MessageError(`no message ${JSON.stringify(code)}`);
            return parsed.get(code);
        };
        const formatParts = (code, values) => {
            const nodes = nodesOf(code);
            return named(code, () => pieces(nodes, {values: values || {}, rules, types: made}, null));
        };
        return {
            // The words in pieces: text, {value, text} for a value (with its type when it is
            // typed), {tag, parts} for a tag.
            formatParts,
            // The words as one text: the tags dropped, their words kept.
            format(code, values) { return joined(formatParts(code, values)); },
            // The argument names the code's template uses.
            names(code) {
                const found = new Set();
                walk(nodesOf(code), (node) => { if (!("tag" in node)) found.add(node.arg || node.typed || node.plural || node.select); });
                return found;
            },
            codes() { return [...parsed.keys()].sort(); },
        };
    }

    const api = {MessageError, parse, formatTemplate, messages};
    if (typeof module === "object" && module.exports) module.exports = api;
    else root.messages = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
