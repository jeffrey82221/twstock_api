"""The text of an EDGAR document as paragraphs, and the sentences around a name. No request, no model: rules only."""
from __future__ import annotations

import re
from typing import Optional

from lxml import etree, html

BLOCKS = {"address", "blockquote", "body", "center", "dd", "div", "dl", "dt", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
          "li", "ol", "p", "pre", "table", "title", "ul", "page"}
SKIPPED = {"script", "style", "head", "header"}      # lxml reads the hidden facts of inline XBRL, <ix:header>, as "header"
_HIDDEN = re.compile(r"display\s*:\s*none", re.I)
ROW_AS_ONE_PARAGRAPH = 1500           # characters; a longer table row is page layout, not a row of data
EVIDENCE_LIMIT = 400
_ITEM = re.compile(r"\s*(?:items?|section(?=\s*\d\.\d\d))\s*(\d{1,2}(?:\.\s?\d{2})?)(?!\d)(?:\s?([a-c])(?![a-z]))?", re.I)
_SIGNATURE = re.compile(r"\s*signatures?\s*[.:]?\s*", re.I)
_ABBREVIATION = re.compile(r"(?:\b(?:Inc|Corp|Co|Cos|Ltd|Pte|No|Nos|Mr|Ms|Mrs|Dr|Jr|Sr|St|vs|e\.g|i\.e|etc|approx|Fig|Sec|U\.S|R\.O\.C|P\.R\.C"
                           r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)|\b[A-Z])\.$")

# Words that begin a new sentence even after "Ltd." or "Inc."
_STARTER = re.compile(r"(?:Our|We|The|These|This|Those|In|As|If|For|During|Additionally|Moreover|However|Although|Both|Each|It|"
                      r"Such|Final|Under|On|At|To|While|When)\b")


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


# "&#146;" in an old filing means the Windows apostrophe, as browsers show it; lxml gives the control character U+0092.
_WINDOWS = {code: bytes([code]).decode("cp1252", "ignore") or " " for code in range(0x80, 0xA0)} | {0x200B: "", 0xAD: ""}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_WINDOWS)).strip(" |")


def _walk(node, out: list[str]) -> None:
    """Append text to `out`; "\\n" ends a paragraph."""
    if not isinstance(node.tag, str):                     # a comment
        return
    tag = node.tag.lower()
    if tag in SKIPPED or _HIDDEN.search(node.get("style") or ""):
        return
    if tag == "tr":
        cells = [_clean("".join(_texts(cell))) for cell in node]
        if sum(map(len, cells)) <= ROW_AS_ONE_PARAGRAPH:
            out.append("\n" + " | ".join(c for c in cells if c).replace("\n", " ") + "\n")
            return
    edge = "\n" if tag in BLOCKS or tag in ("tr", "td", "th") else " " if tag == "br" else ""
    out.append(edge)
    if tag == "pre" and node.text:
        out.append(re.sub(r"\n[ \t]*\n", "\0", node.text).replace("\n", " ").replace("\0", "\n"))
    else:
        out.append((node.text or "").replace("\n", " "))
    previous_br = tag == "br"
    for child in node:
        is_br = child.tag == "br"
        if is_br and previous_br:
            out.append("\n")                              # two line breaks in a row separate paragraphs
        _walk(child, out)
        tail = (child.tail or "").replace("\n", " ")
        out.append(tail)
        previous_br = is_br and not tail.strip()
    out.append(edge if tag != "br" else "")


def _texts(node) -> list[str]:
    out: list[str] = []
    _walk(node, out)
    return [" " if piece == "\n" else piece for piece in out]


def paragraphs(raw: bytes) -> list[str]:
    """Every non-empty paragraph in document order. Plain text (most filings before 2001) is split at blank lines."""
    text = decode(raw)
    if not re.search(r"<(?:html|body|p|div|table)\b", text[:200_000], re.I):
        parts = re.split(r"\n[ \t\r]*\n", re.sub(r"<[^>\n]{1,80}>", " ", text))
    else:
        text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
        try:
            root = html.fromstring(text)
        except (etree.ParserError, etree.XMLSyntaxError, ValueError) as exc:
            raise ValueError(f"cannot read the document: {type(exc).__name__}") from None
        out: list[str] = []
        _walk(root, out)
        parts = "".join(out).split("\n")
    return [p for p in map(_clean, parts) if p]


def sections(parts: list[str]) -> list[Optional[str]]:
    """For each paragraph, the Item heading it stands under (`1A`, `1.01`), as printed in the document."""
    out, now = [], None
    for part in parts:
        match = _ITEM.match(part) if len(part) < 300 else None
        if match:
            now = match.group(1).replace(" ", "") + (match.group(2) or "").upper()
        elif _SIGNATURE.fullmatch(part):
            now = None
        out.append(now)
    return out


def sentence_at(paragraph: str, start: int, end: int) -> tuple[str, int]:
    """The sentence holding paragraph[start:end], and where that name starts in it."""
    left, right = 0, len(paragraph)
    for match in re.finditer(r"[.!?;][\"”’)]*\s+(?=[\"“(]?[A-Z0-9•])", paragraph):
        if (_ABBREVIATION.search(paragraph[max(0, match.start() - 12):match.start() + 1])
                and not _STARTER.match(paragraph, match.end())):
            continue
        if match.end() <= start:
            left = match.end()
        elif match.start() >= end:
            right = match.end()
            break
    return paragraph[left:right].strip(), start - left


def shorten(sentence: str, start: int, end: int, limit: int = EVIDENCE_LIMIT) -> str:
    """At most `limit` characters around the name; "…" marks what was cut."""
    if len(sentence) <= limit:
        return sentence
    left = max(0, min(start - (limit - (end - start)) // 2, len(sentence) - limit))
    right = left + limit
    if left:
        left = sentence.find(" ", left, start) + 1 or left
    if right < len(sentence):
        right = max(sentence.rfind(" ", end, right), end)
    return ("…" if left else "") + sentence[left:right].strip() + ("…" if right < len(sentence) else "")
