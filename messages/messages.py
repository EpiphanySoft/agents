"""A message's words made from its code (CLAUDE.md, "Messages an app shows"): a table of codes to
templates, in a subset of ICU MessageFormat, and the formatter for it. messages.js beside this file
is the same formatter for JavaScript; both pass cases.json (test_messages.py runs them).

The subset:
    {name}                                  the value, as text
    {n, number}                             the number, grouped: 1,234.5
    {n, number, ::.00}                      at a skeleton's places, rounded: 1,234.50
    {d, date} {a, money, code}              a type of the project's own, written by its function
    {n, plural, =0 {...} one {...} other {...}}   by exact value, then plural category; # inside is
                                            n, as {n, number} writes it
    {x, select, a {...} b {...} other {...}}      by the value as text
    <name>...</name>                        a tag: its words, marked for the screen that shows them
    ''                                      a literal '
    '{' ... '}', '<', '>' (or '#' in a plural)   a quoted literal, as ICU's default apostrophe mode
                                            reads it, with < and > as FormatJS's rich text adds them
A ' starts a quote only before a character that needs one ({, }, <, >, and # in a plural); any other '
is a literal ' ("can't"), so only a ' meant literally before one of those is written ''. Every
plural and select has an `other` case. A value missing from the values given is an error, never a
blank.

Numbers. A number is an int or a float, never a bool, and is written in plain digits, the same on
both sides: its shortest form, with no exponent (1e-05 as "0.00001"), 2.0 as "2" and -0.0 as "0".
NaN and the infinities are errors. So is a number past 2^53 (9,007,199,254,740,991 is the last
one taken): JavaScript can't hold every integer from there on, so a larger one is given as a
string of digits on both sides. A plain {n} writes those digits and no more, so a year or an id
gets no comma.

{n, number} never rounds: it writes the value's own digits, grouped by thousands, English's way
(1,234.5). It also takes a decimal given as a string of digits ("-1234.50", written as given) and
a Decimal. A skeleton (ICU's number skeletons, the parts here only) gives it places:
    ::.00                           exactly two places          1,234.50
    ::.##                           at most two                 1,234.5
    ::.0#                           one or two
    ::precision-integer             none
    ::.00 rounding-mode-half-up     ties away from zero, not to the even digit
Rounding is done on those decimal digits, never on the binary value behind a float (1.005 is
1.00499999... in binary, and a tie here), half-even by default, as ICU's is: 0.125 is 0.12, and
0.13 with rounding-mode-half-up. A zero has no sign (-0.001 at ::.00 is 0.00).

A project's own types are written by functions it passes, `types={"money": fn}`: fn(value, style)
gives the text, `style` being what follows the type in the template (None when nothing does). A
template with a type that has no function fails when the table loads. Money computed by an app's
own rules is such a type; the rounding above is for the plain numbers a message holds (2.5 hours).

A typed value has one type and style in its template, wherever it is written (in every case of a
plural or select): a screen that draws it its own way keys its style by the value's name, so a
template that writes it two ways ({a, money} in one case, {a, money, whole} in another) fails when
the table loads. A plain {a} beside them is text, not drawn by a style, and is fine.

Tags are FormatJS's rich text (intl-messageformat), an extension, not ICU's own: a name between
< and >, with no attributes, closed by </name>, around words, values and other tags. A template
holds no markup, only these names: what a tag looks like or does (a link that opens a dialog, a
warning's color) is the screen's, which maps each name to a component and takes what a link needs
from that mapping or a value. The table is given the names its screens map (`tags`), and a
template with any other tag fails when the table loads. A literal < is quoted ('<'); a > alone is
text, and '>' is a quoted >, as FormatJS reads it.

`format` gives the words as one text, the tags dropped and their words kept (for a log, a mail's
text body, an API's words). `format_parts` gives them in pieces, for a screen that draws a value
its own way (an amount colored by its sign, a name as a link) or maps the tags:
    "text"                                  the template's own words
    {"value": name, "text": "..."}          a value, as the text `format` shows; a typed one (and
                                            a plural's #) also has "type": "number", "money"
    {"tag": name, "parts": [...]}           a tag, holding its own pieces

    m = Messages({"sync-failed": "Sync failed: {cause} (<fix>Change Credentials</fix>)"}, tags=["fix"])
    m.format("sync-failed", {"cause": "credentials expired"})
        # "Sync failed: credentials expired (Change Credentials)"
    m.format_parts("sync-failed", {"cause": "credentials expired"})
        # ["Sync failed: ", {"value": "cause", "text": "credentials expired"}, " (",
        #  {"tag": "fix", "parts": ["Change Credentials"]}, ")"]

The output is text, never markup. A value is never read as a template or as a tag: a value
"<script>alert(1)</script>" comes out as those characters. So every piece goes to the screen as
text (a text node, the framework's own escaping; in QML a Text with `textFormat: Text.PlainText`,
since its default reads HTML-like text), never through an HTML sink, and what writes HTML (a mail's
HTML body) escapes each piece as it writes it.

Plural categories come from `plural_rule`, English's by default (one for 1, other otherwise): the
standard library has no CLDR data. A project in another language passes its own rule, as
messages.js uses the browser's Intl.PluralRules.

    m = Messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}"})
    m.format("files-removed", {"n": 3})     # "3 files removed"

A project copies this file into its own source and keeps a test that the copy matches the one at
its agents/ pin, since an app's build doesn't ship the submodule.
"""

import re
from decimal import MAX_EMAX, MIN_EMIN, ROUND_HALF_EVEN, ROUND_HALF_UP, Context, Decimal

__all__ = ["MessageError", "Messages", "english_plural", "format_template", "parse"]

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_KEY = re.compile(r"=-?[0-9]+(?:\.[0-9]+)?|[A-Za-z_][A-Za-z0-9_-]*")
_CATEGORIES = {"zero", "one", "two", "few", "many", "other"}
_BUILT_IN = ("number", "plural", "select")
_POUND = object()
_SAFE = 2**53 - 1  # the last integer before which a float (JavaScript's number) holds every one
_DIGITS = re.compile(r"(-?)([0-9]+)(?:\.([0-9]+))?")
_EXPONENT = re.compile(r"(-?)([0-9])(?:\.([0-9]+))?e-([0-9]+)")  # repr's form of a float below 0.0001
_PLACES = re.compile(r"\.(0*)(#*)")
_ROUNDING = {"rounding-mode-half-even": ROUND_HALF_EVEN, "rounding-mode-half-up": ROUND_HALF_UP}


class MessageError(ValueError):
    """A template that doesn't parse, or values that don't fit it."""


def english_plural(n):
    """English's cardinal plural category (CLDR): one for 1, other for every other number."""
    return "one" if n == 1 else "other"


def parse(template):
    """The template's nodes: text, ("arg", name), ("typed", name, type, style, places),
    ("plural"|"select", name, {key: nodes}), ("tag", name, nodes), and the plural's # mark. Raises
    MessageError for a template outside the subset."""
    nodes, i = _nodes(template, 0, False)
    if i != len(template):
        what = "'}'" if template[i] == "}" else "closing tag"
        raise MessageError(f"unmatched {what} at {i} in {template!r}")
    return nodes


def _skip(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _nodes(s, i, in_plural):
    """The nodes from s[i] up to where they end: the text's end, a } or a closing tag, which is the
    caller's to match."""
    nodes, text, n = [], [], len(s)
    while i < n:
        c = s[i]
        if c == "'":
            if i + 1 < n and s[i + 1] == "'":
                text.append("'")
                i += 2
                continue
            if i + 1 < n and (s[i + 1] in "{}<>" or (in_plural and s[i + 1] == "#")):
                j = i + 1
                while True:
                    if j >= n:
                        raise MessageError(f"unclosed quote at {i} in {s!r}")
                    if s[j] == "'":
                        if j + 1 < n and s[j + 1] == "'":
                            text.append("'")
                            j += 2
                            continue
                        break
                    text.append(s[j])
                    j += 1
                i = j + 1
                continue
            text.append("'")
            i += 1
        elif c == "{":
            if text:
                nodes.append("".join(text))
                text = []
            node, i = _argument(s, i + 1, in_plural)
            nodes.append(node)
        elif c == "}" or s.startswith("</", i):
            break
        elif c == "<":
            if text:
                nodes.append("".join(text))
                text = []
            node, i = _tag(s, i, in_plural)
            nodes.append(node)
        elif c == "#" and in_plural:
            if text:
                nodes.append("".join(text))
                text = []
            nodes.append(_POUND)
            i += 1
        else:
            text.append(c)
            i += 1
    if text:
        nodes.append("".join(text))
    return nodes, i


def _tag(s, i, in_plural):
    m = _NAME.match(s, i + 1)
    if not m or not s.startswith(">", m.end()):
        raise MessageError(f"'<' at {i} starts no tag in {s!r} (a literal < is quoted: '<')")
    name = m.group()
    sub, j = _nodes(s, m.end() + 1, in_plural)
    close = f"</{name}>"
    if not s.startswith(close, j):
        raise MessageError(f"tag <{name}> at {i} has no {close} where it ends in {s!r}")
    return ("tag", name, sub), j + len(close)


def _argument(s, i, in_plural):
    i = _skip(s, i)
    m = _NAME.match(s, i)
    if not m:
        raise MessageError(f"no argument name at {i} in {s!r}")
    name, i = m.group(), _skip(s, m.end())
    if i < len(s) and s[i] == "}":
        return ("arg", name), i + 1
    if i >= len(s) or s[i] != ",":
        raise MessageError(f"expected ',' or '}}' after {name!r} in {s!r}")
    i = _skip(s, i + 1)
    m = _NAME.match(s, i)
    if not m:
        raise MessageError(f"no argument type after {name!r} in {s!r}")
    kind, i = m.group(), _skip(s, m.end())
    if kind not in ("plural", "select"):
        return _typed(s, i, name, kind)
    if i >= len(s) or s[i] != ",":
        raise MessageError(f"expected ',' after {kind!r} in {s!r}")
    i, options = i + 1, {}
    while True:
        i = _skip(s, i)
        if i >= len(s):
            raise MessageError(f"unclosed {kind} in {s!r}")
        if s[i] == "}":
            break
        m = _KEY.match(s, i)
        if not m:
            raise MessageError(f"expected a case key at {i} in {s!r}")
        key = m.group()
        if kind == "plural" and not key.startswith("=") and key not in _CATEGORIES:
            raise MessageError(f"unknown plural category {key!r} in {s!r}")
        if kind == "select" and key.startswith("="):
            raise MessageError(f"a select case is a word, not {key!r}, in {s!r}")
        if key in options:
            raise MessageError(f"case {key!r} given twice in {s!r}")
        i = _skip(s, m.end())
        if i >= len(s) or s[i] != "{":
            raise MessageError(f"expected '{{' after case {key!r} in {s!r}")
        sub, i = _nodes(s, i + 1, in_plural or kind == "plural")
        if i >= len(s) or s[i] != "}":
            raise MessageError(f"unclosed case {key!r} in {s!r}")
        options[key] = sub
        i += 1
    if "other" not in options:
        raise MessageError(f"{kind} {name!r} has no 'other' case in {s!r}")
    return (kind, name, options), i + 1


def _typed(s, i, name, kind):
    """A typed argument from after its type: {n, number}, or with a style, which runs to the
    argument's end and is the type's to read: {n, number, ::.00}, {d, date, short}."""
    style = None
    if i < len(s) and s[i] == ",":
        end = s.find("}", i)
        style = s[i + 1 : len(s) if end < 0 else end].strip()
        if not style or any(c in style for c in "{'<"):
            raise MessageError(f"type {kind!r} has no style, or one with a {{, ' or <, after its ',' in {s!r}")
        i = end
    if not 0 <= i < len(s) or s[i] != "}":
        raise MessageError(f"expected ',' or '}}' after type {kind!r} in {s!r}")
    places = _skeleton(style, s) if kind == "number" and style is not None else None
    return ("typed", name, kind, style, places), i + 1


def _skeleton(style, s):
    """What a number's skeleton asks: (the least places, the most, the rounding)."""
    if not style.startswith("::"):
        raise MessageError(f"number style {style!r} isn't a skeleton ('::.00') in {s!r}")
    places = rounding = None
    for part in style[2:].split():
        m = _PLACES.fullmatch(part)
        if part == "precision-integer" or (m and part != "."):
            if places is not None:
                raise MessageError(f"number skeleton {style!r} gives its places twice in {s!r}")
            places = (len(m[1]), len(m[1]) + len(m[2])) if m else (0, 0)
        elif part in _ROUNDING:
            if rounding is not None:
                raise MessageError(f"number skeleton {style!r} gives its rounding twice in {s!r}")
            rounding = _ROUNDING[part]
        else:
            raise MessageError(f"unsupported number skeleton part {part!r} in {s!r}")
    if places is None:
        raise MessageError(f"number skeleton {style!r} gives no places in {s!r}")
    return (*places, rounding or ROUND_HALF_EVEN)


def _walk(nodes):
    """Every node that isn't text or a #, then those in what it holds: a tag's nodes, and each
    case's of a plural or select."""
    for node in nodes:
        if isinstance(node, tuple):
            yield node
            held = [node[2]] if node[0] == "tag" else node[2].values() if node[0] in ("plural", "select") else []
            for sub in held:
                yield from _walk(sub)


def _shape(name, kind, style):
    """A typed argument as a template writes it: {a, money} or {a, money, whole}."""
    return "{" + name + ", " + kind + ("" if style is None else ", " + style) + "}"


def _checked(template, tags, types):
    """The template's nodes, every tag in them one of `tags`, every type `number` or one of `types`,
    and each typed value given one type and style wherever it is written: a screen keys a value's
    style by its name, so a value written two ways would be drawn one of them wrongly."""
    nodes = parse(template)
    typed = {}
    for node in _walk(nodes):
        if node[0] == "tag" and node[1] not in tags:
            raise MessageError(f"tag <{node[1]}> isn't one of the table's tags in {template!r}")
        if node[0] == "typed":
            _, name, kind, style, _ = node
            if kind != "number" and kind not in types:
                raise MessageError(f"type {kind!r} has no function in {template!r} (number is built in)")
            first = typed.setdefault(name, (kind, style))
            if first != (kind, style):
                two = f"{_shape(name, *first)} and {_shape(name, kind, style)}"
                raise MessageError(f"value {name!r} is drawn in two styles, {two}, in {template!r}")
    return nodes


def _types(types):
    """The project's types as given, each a function and none a built-in's name."""
    types = dict(types or {})
    for kind, function in types.items():
        if kind in _BUILT_IN:
            raise MessageError(f"type {kind!r} is built in: a project's type has a name of its own")
        if not callable(function):
            raise MessageError(f"type {kind!r} is given a function, not {function!r}")
    return types


def _tags(tags):
    """The tag names as given: a list or a set of them, never one name alone."""
    if isinstance(tags, str):
        raise MessageError(f"tags are a list of names, not {tags!r}")
    return frozenset(tags)


def _digits(n):
    """A number in plain digits, the same on both sides: its shortest form with no exponent, as
    JavaScript's String() shows a number that needs none (2.0 as "2", -0.0 as "0")."""
    if isinstance(n, bool) or not isinstance(n, (int, float)):
        raise MessageError(f"a number is needed, not {n!r}")
    if n != n or n in (float("inf"), float("-inf")):
        raise MessageError(f"a number is finite, not {n!r}")
    if abs(n) > _SAFE:
        raise MessageError(f"a number past 2^53 is given as a string of digits, not {n!r}")
    if isinstance(n, int):
        return str(n)
    s = repr(n)
    m = _EXPONENT.fullmatch(s)
    if m:
        s = f"{m[1]}0.{'0' * (int(m[4]) - 1)}{m[2]}{m[3] or ''}"
    elif s.endswith(".0"):
        s = s[:-2]
    return "0" if s == "-0" else s


def _decimal(d):
    if not d.is_finite():
        raise MessageError(f"a number is finite, not {d!r}")
    return format(d, "f")


def _number(v, places=None):
    """What {n, number} writes: the value's own digits, grouped by thousands, at the skeleton's
    places when it has one. The value is a number, a Decimal, or a decimal as a string of digits."""
    s = _decimal(v) if isinstance(v, Decimal) else v if isinstance(v, str) else _digits(v)
    if not _DIGITS.fullmatch(s):
        raise MessageError(f"a number given as text is digits ('-1234.50'), not {v!r}")
    if places:
        least, most, rounding = places
        # on the decimal digits, with room for every one of them: the default context keeps 28
        room = Context(prec=len(s) + most + 1, Emax=MAX_EMAX, Emin=MIN_EMIN)
        rounded = Decimal(s).quantize(Decimal((0, (1,), -most)), rounding=rounding, context=room)
        whole, _, fraction = format(rounded, "f").partition(".")
        fraction = fraction[:least] + fraction[least:].rstrip("0")
        s = whole + ("." + fraction if fraction else "")
    sign, whole, fraction = _DIGITS.fullmatch(s).groups()
    whole = whole.lstrip("0") or "0"
    if not (whole + (fraction or "")).strip("0"):
        sign = ""  # a zero has no sign
    # grouped as text: int() refuses a string of more than a few thousand digits
    first = len(whole) % 3 or 3
    groups = [whole[:first], *(whole[i : i + 3] for i in range(first, len(whole), 3))]
    return sign + ",".join(groups) + ("." + fraction if fraction else "")


def _text(v):
    if isinstance(v, bool) or v is None:
        raise MessageError(f"a value is text or a number, not {v!r}")
    if isinstance(v, Decimal):
        return _decimal(v)
    return _digits(v) if isinstance(v, (int, float)) else str(v)


def _value(values, name):
    if name not in values:
        raise MessageError(f"no value for {name!r}")
    return values[name]


def _pieces(nodes, values, plural_rule, types, pound):
    """The nodes' pieces for these values: text, {"value", "text"} and {"tag", "parts"}, text beside
    text made one piece. `pound` is the piece a # stands for: its plural's number."""
    out = []

    def add(piece):
        if isinstance(piece, str) and out and isinstance(out[-1], str):
            out[-1] += piece
        else:
            out.append(piece)

    for node in nodes:
        if isinstance(node, str):
            add(node)
        elif node is _POUND:
            add(dict(pound))
        elif node[0] == "arg":
            add({"value": node[1], "text": _text(_value(values, node[1]))})
        elif node[0] == "typed":
            _, name, kind, style, places = node
            v = _value(values, name)
            text = _number(v, places) if kind == "number" else types[kind](v, style)
            if not isinstance(text, str):
                raise MessageError(f"type {kind!r} made {text!r} of {name!r}, not text")
            add({"value": name, "text": text, "type": kind})
        elif node[0] == "tag":
            add({"tag": node[1], "parts": _pieces(node[2], values, plural_rule, types, pound)})
        elif node[0] == "plural":
            n = _value(values, node[1])
            if isinstance(n, bool) or not isinstance(n, (int, float)):
                raise MessageError(f"plural {node[1]!r} needs a number, not {n!r}")
            shown = {"value": node[1], "text": _number(n), "type": "number"}
            options = node[2]
            exact = next((k for k in options if k.startswith("=") and float(k[1:]) == n), None)
            key = exact or plural_rule(n)
            for piece in _pieces(options.get(key, options["other"]), values, plural_rule, types, shown):
                add(piece)
        else:
            options = node[2]
            key = _text(_value(values, node[1]))
            for piece in _pieces(options.get(key, options["other"]), values, plural_rule, types, pound):
                add(piece)
    return out


def _joined(pieces):
    """The pieces' words as one text: the tags dropped, their words kept."""
    return "".join(p if isinstance(p, str) else p["text"] if "text" in p else _joined(p["parts"])
                   for p in pieces)  # fmt: skip


def format_template(template, values=None, plural_rule=english_plural, types=None, tags=()):
    """The template's words for these values, as one text."""
    types = _types(types)
    return _joined(_pieces(_checked(template, _tags(tags), types), values or {}, plural_rule, types, None))


class Messages:
    """A project's table of codes to templates. Every template is parsed when the table is loaded, so
    a bad one fails at once (and in the project's test that loads it), not when it is first shown.
    `types` are the functions that write the project's own types ({"money": fn}, fn(value, style)
    giving text), and `tags` the tag names its screens map: a template with any other type or tag
    fails then too."""

    def __init__(self, table, plural_rule=english_plural, types=None, tags=()):
        self._plural_rule = plural_rule
        self._types = _types(types)
        tags = _tags(tags)
        self._parsed = {}
        for code, template in table.items():
            try:
                self._parsed[code] = _checked(template, tags, self._types)
            except MessageError as e:
                raise MessageError(f"{code}: {e}") from None

    def format(self, code, values=None):
        """The words for this code and values, as one text: the tags dropped, their words kept."""
        return _joined(self.format_parts(code, values))

    def format_parts(self, code, values=None):
        """The words for this code and values in pieces: text, {"value": name, "text": ...} for a
        value (with "type" when it is typed) and {"tag": name, "parts": [...]} for a tag. Text,
        never markup: see the top."""
        if code not in self._parsed:
            raise MessageError(f"no message {code!r}")
        try:
            return _pieces(self._parsed[code], values or {}, self._plural_rule, self._types, None)
        except MessageError as e:
            raise MessageError(f"{code}: {e}") from None

    def names(self, code):
        """The argument names the code's template uses, for a project's test of its call sites."""
        if code not in self._parsed:
            raise MessageError(f"no message {code!r}")
        return {node[1] for node in _walk(self._parsed[code]) if node[0] != "tag"}

    def codes(self):
        return sorted(self._parsed)
