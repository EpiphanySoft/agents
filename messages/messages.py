"""A message's words made from its code (CLAUDE.md, "Messages an app shows"): a table of codes to
templates, in a subset of ICU MessageFormat, and the formatter for it. messages.js beside this file
is the same formatter for JavaScript; both pass cases.json (test_messages.py runs them).

The subset:
    {name}                                  the value, as text
    {n, plural, =0 {...} one {...} other {...}}   by exact value, then plural category; # inside is n
    {x, select, a {...} b {...} other {...}}      by the value as text
    ''                                      a literal '
    '{' ... '}' (or '#' in a plural)        a quoted literal, as ICU's default apostrophe mode reads it
Any other ' is a literal ' ("can't"). Every plural and select has an `other` case. A value missing
from the values given is an error, never a blank. A number is shown as JavaScript's String() shows it
(2.0 as "2"), so both sides make the same words.

Plural categories come from `plural_rule`, English's by default (one for 1, other otherwise): the
standard library has no CLDR data. A project in another language passes its own rule, as
messages.js uses the browser's Intl.PluralRules.

    m = Messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}"})
    m.format("files-removed", {"n": 3})     # "3 files removed"

A project copies this file into its own source and keeps a test that the copy matches the one at
its agents/ pin, since an app's build doesn't ship the submodule.
"""

import re

__all__ = ["MessageError", "Messages", "english_plural", "format_template", "parse"]

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_KEY = re.compile(r"=-?\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_-]*")
_CATEGORIES = {"zero", "one", "two", "few", "many", "other"}
_POUND = object()


class MessageError(ValueError):
    """A template that doesn't parse, or values that don't fit it."""


def english_plural(n):
    """English's cardinal plural category (CLDR): one for 1, other for every other number."""
    return "one" if n == 1 else "other"


def parse(template):
    """The template's nodes: text, ("arg", name), ("plural"|"select", name, {key: nodes}), and the
    plural's # mark. Raises MessageError for a template outside the subset."""
    nodes, i = _nodes(template, 0, False)
    if i != len(template):
        raise MessageError(f"unmatched '}}' at {i} in {template!r}")
    return nodes


def _skip(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _nodes(s, i, in_plural):
    nodes, text, n = [], [], len(s)
    while i < n:
        c = s[i]
        if c == "'":
            if i + 1 < n and s[i + 1] == "'":
                text.append("'")
                i += 2
                continue
            if i + 1 < n and (s[i + 1] in "{}" or (in_plural and s[i + 1] == "#")):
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
        elif c == "}":
            break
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
    kind = m.group() if m else ""
    if kind not in ("plural", "select"):
        raise MessageError(f"unsupported argument type {kind!r} in {s!r} (plural or select)")
    i = _skip(s, m.end())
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


def _number(n):
    """A number as JavaScript's String() shows it, for the plain numbers a message holds."""
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


def _text(v):
    if isinstance(v, bool) or v is None:
        raise MessageError(f"a value is text or a number, not {v!r}")
    return _number(v) if isinstance(v, (int, float)) else str(v)


def _value(values, name):
    if name not in values:
        raise MessageError(f"no value for {name!r}")
    return values[name]


def _format(nodes, values, plural_rule, number):
    out = []
    for node in nodes:
        if isinstance(node, str):
            out.append(node)
        elif node is _POUND:
            out.append(_number(number))
        elif node[0] == "arg":
            out.append(_text(_value(values, node[1])))
        elif node[0] == "plural":
            n = _value(values, node[1])
            if isinstance(n, bool) or not isinstance(n, (int, float)):
                raise MessageError(f"plural {node[1]!r} needs a number, not {n!r}")
            options = node[2]
            exact = next((k for k in options if k.startswith("=") and float(k[1:]) == n), None)
            key = exact or plural_rule(n)
            out.append(_format(options.get(key, options["other"]), values, plural_rule, n))
        else:
            options = node[2]
            key = _text(_value(values, node[1]))
            out.append(_format(options.get(key, options["other"]), values, plural_rule, number))
    return "".join(out)


def _names(nodes, found):
    for node in nodes:
        if isinstance(node, tuple):
            found.add(node[1])
            if node[0] != "arg":
                for sub in node[2].values():
                    _names(sub, found)
    return found


def format_template(template, values=None, plural_rule=english_plural):
    """The template's words for these values."""
    return _format(parse(template), values or {}, plural_rule, None)


class Messages:
    """A project's table of codes to templates. Every template is parsed when the table is loaded, so
    a bad one fails at once (and in the project's test that loads it), not when it is first shown."""

    def __init__(self, table, plural_rule=english_plural):
        self._plural_rule = plural_rule
        self._parsed = {}
        for code, template in table.items():
            try:
                self._parsed[code] = parse(template)
            except MessageError as e:
                raise MessageError(f"{code}: {e}") from None

    def format(self, code, values=None):
        """The words for this code and values."""
        if code not in self._parsed:
            raise MessageError(f"no message {code!r}")
        try:
            return _format(self._parsed[code], values or {}, self._plural_rule, None)
        except MessageError as e:
            raise MessageError(f"{code}: {e}") from None

    def names(self, code):
        """The argument names the code's template uses, for a project's test of its call sites."""
        if code not in self._parsed:
            raise MessageError(f"no message {code!r}")
        return _names(self._parsed[code], set())

    def codes(self):
        return sorted(self._parsed)
