"""Two parts of an annual report (10-K): the text of "Item 1. Business", and the subsidiaries listed in Exhibit 21.

Rules only, no request and no model. Every answer has a `status`; only `extracted` (and, for the business section,
`combined`) has content. Whatever cannot be cut out with certainty is reported as such, never guessed:

business section   combined          one section covers Items 1 and 2 ("Business and Properties")
                   refers_elsewhere  the heading is there, but only points to another place or document
                   index_only        only a table of contents or a cross-reference index names the Item (Intel since 2018)
                   not_found         no heading for Item 1
subsidiaries       partly_read       some names were recognised, but others stand in a block of text without line breaks
                   no_names          the exhibit was read, but no list was recognised in it
                   names_omitted     it only says that the names are left out, as the rules allow
                   no_subsidiaries   it says that there are none
"""
from __future__ import annotations

import html
import re
from typing import Optional

from lxml import html as lxml_html

from . import sec_places, sec_text
from .sec_edgar_source import ARCHIVES_URL

# ---------- Item 1 ----------
_DASH = r"[\s.:;|,()\-–—•]*"
_TITLES = {"1A": r"(?:certain )?risk factors|factors (?:that|which) (?:may|could)", "1B": r"unresolved staff", "1C": r"cyber ?security",
           "2": r"(?:description of )?propert(?:y|ies)", "3": r"legal proceedings", "4": r"submission of matters|mine safety|\(?removed|\(?reserved|executive officers",
           "5": r"market for", "6": r"selected|\(?reserved", "7": r"management", "8": r"financial statements"}
_START = re.compile(rf"(?:part i{_DASH})?items?{_DASH}(?:1(?![\dA-C])|I(?=[ .])){_DASH}(?P<both>(?:and|&|,){_DASH}(?:item{_DASH})?2{_DASH})?(?:(?:and|&){_DASH}3{_DASH})?"
                    r"(?P<title>(?:description of |our |general )*business\b.*)?", re.I | re.S)
_BARE_START = re.compile(rf"(?:part i{_DASH})?items?{_DASH}1{_DASH}", re.I)
_END = re.compile(rf"(?:part i{_DASH})?items?{_DASH}(?:" + "|".join(rf"{n}{_DASH}(?:{t})" for n, t in _TITLES.items()) + ")", re.I)
_BARE_END = re.compile(rf"items?{_DASH}(1[ABC]|[2-9]){_DASH}", re.I)
_PART = re.compile(rf"part{_DASH}(?:ii|iii|iv)\b{_DASH}\d*", re.I)
_NOISE = re.compile(rf"(?:table of contents|index|{_DASH}\d{{1,3}}{_DASH}|(?:page|f-){_DASH}\d+)", re.I)
_ELSEWHERE = re.compile(r"incorporated (?:herein )?by reference|(?:is|are) (?:set forth|included|contained|presented) (?:in|under|on)|see (?:page|item|part)|refer(?:ence is made)? to", re.I)
HEADING_LIMIT = 200
MIN_SECTION = 1500                   # characters; the shortest real section seen is far above, a list of contents far below


def is_html(raw: bytes) -> bool:
    """Plain-text filings use a few tags of their own (<PAGE>, <TABLE>, <S>, <C>), so those prove nothing."""
    return bool(re.search(rb"<(?:html|body|div|font|br)\b|</(?:td|p)>", raw[:200_000], re.I))


def _paragraphs(raw: bytes) -> list[str]:
    if is_html(raw):
        return sec_text.paragraphs(raw)
    text = re.sub(r"<[^>\n]{1,80}>", "", sec_text.decode(raw))
    # a heading is often not followed by an empty line
    text = re.sub(r"(?im)^([ \t]*(?:items?[ \t]+\d{1,2}[a-c]?\b|part[ \t]+i+v?\b)[^\n]{0,120})$", r"\n\1\n", text)
    return [p for p in map(sec_text._clean, re.split(r"\n[ \t\r]*\n", text)) if p]


def _is_start(parts: list[str], at: int) -> Optional[str]:
    part = parts[at]
    if len(part) > HEADING_LIMIT:
        return None
    match = _START.fullmatch(part)
    if not match:
        return None
    if match["title"] is None:                        # "Item 1." alone; the title is the next paragraph
        following = parts[at + 1] if at + 1 < len(parts) else ""
        if len(following) > HEADING_LIMIT or not re.match(r"(?:description of |our |general )*business\b", following, re.I):
            return None
        return "combined" if match["both"] or re.search(r"\bpropert", following, re.I) else "extracted"
    return "combined" if match["both"] or re.search(r"business and propert", match["title"], re.I) else "extracted"


def _is_end(parts: list[str], at: int, combined: bool) -> bool:
    part = parts[at]
    if len(part) > HEADING_LIMIT:
        return False
    if _PART.fullmatch(part):
        return True
    bare = _BARE_END.fullmatch(part)
    if bare and at + 1 < len(parts):
        part = f"{part} {parts[at + 1]}"
    match = _END.match(part)
    return bool(match) and not (combined and re.match(rf"items?{_DASH}2\b", part, re.I))


def business_section(raw: bytes) -> dict:
    """The text under "Item 1. Business", one paragraph a line. Page numbers and running heads are left out."""
    parts = _paragraphs(raw)
    starts = {i: kind for i in range(len(parts)) if (kind := _is_start(parts, i))}
    best: Optional[tuple[int, int, str, str]] = None
    at = 0
    order = sorted(starts)
    while order:
        at = order[0]
        kind = starts[at]
        end = next((i for i in range(at + 1, len(parts)) if _is_end(parts, i, kind == "combined")), None)
        stop = len(parts) if end is None else end
        body = [p for i, p in enumerate(parts[at + 1:stop], at + 1) if i not in starts and not _NOISE.fullmatch(p)]
        text = "\n".join(body)
        if end is not None and (best is None or len(text) > len(best[2])):
            best = (at, stop, text, kind)
        order = [i for i in order if i >= stop]
    if best is None or len(best[2]) < MIN_SECTION:             # only the list of contents says "Item 1"
        top = next((i for i in range(max(starts, default=0), len(parts)) if re.fullmatch(r"business[\W_]*", parts[i], re.I)), None)
        end = top and next((i for i in range(top + 1, len(parts)) if re.fullmatch(r"(?:description of )?properties[\W_]*", parts[i], re.I)), None)
        text = "\n".join(p for p in parts[top + 1:end] if not _NOISE.fullmatch(p)) if end else ""
        if len(text) >= MIN_SECTION:
            best = (top, end, text, "extracted")
    empty = {"text": None, "text_length": 0, "heading": None, "next_heading": None}
    if not best:
        return {"status": "not_found", **empty}
    at, stop, text, kind = best
    if len(text) < MIN_SECTION:
        return {"status": "refers_elsewhere" if len(text) > 60 and _ELSEWHERE.search(text) else "index_only", **empty}
    return {"status": kind, "text": text, "text_length": len(text), "heading": parts[at], "next_heading": parts[stop]}


# ---------- Exhibit 21 ----------
SUBSIDIARY_EXHIBIT = re.compile(r"EX-?21(?:\.\w+)*", re.I)
_HEADING = re.compile(r"subsidiaries\b|^(?:(?:an? )?(?:wholly[- ]owned )?(?:consolidated |domestic |foreign )?subsidiary of|also does business|which incorporated|(?-i:[a-z]+) (?:of|and|in)\b|owned \d|exhibit|ex-?\s?21|list of|schedule|as of|the following|page \d|(?:company |legal |entity )?names?(?: and\b| of\b| under\b|$)|jurisdiction|state (?:or|of)|country|place of|percent|ownership"
                      r"|incorporat|organi[sz]ed (?:in|under)|registrant|entity|legal (?:entity )?name|doing business)", re.I)
_MARK = re.compile(r"[\W\d_]*(?:%|percent)?[\W\d_]*|(?:[(\[]\s*\w{1,3}\s*[)\]]\s*,?\s*)+|(?:\d{1,3}|[A-Za-z]|[ivx]{1,4})[.)]", re.I)     # "(1) (a)", "100%", "B."
_COLUMNS = re.compile(r"\s*\|\s*|\t+|[ \xa0]{2,}|\s*\.{3,}\s*|(?:\s\.){3,}\s*|_{3,}")
_FORM_WORD = re.compile(r"\b(?:inc|incorporated|corp|corporation|company|co|llc|l\.l\.c|ltd|limited|lp|l\.p|llp|gmbh|mbh|ag|sa|s\.a|srl|s\.r\.l|s\.a\.r\.l|sarl|s\.?\s?à\.?\s?r\.?\s?l|sas|s\.a\.s|bv|b\.v|nv|n\.v|k\.?k|kft|spa|s\.p\.a|ab|oy|a/s|aps|as|a\.s|pty|pte|pvt|plc|"
                        r"sdn|bhd|s\.?\s?de\s?r\.?\s?l|c\.v|ltda|s\.r\.o|sp\.? z|o\.o|kg|trust|partnership|holdings?|unlimited|ulc|branch|e\.?u\.?r\.?l|limitada|eood|doo|d\.o\.o|sl|s\.l|ooo|bvba|godo kaisha|kabushiki kaisha|yuhan hoesa|gesmbh|ges\.\s?m\.\s?b\.\s?h|c\.a|p\.t|pt|fze|fzco|d\.d|sp\.?\s?z\.?\s?o\.?\s?o|zrt|spol|lda|eurl|snc|aktiebolag|unipessoal)\b", re.I)
_SENTENCE = re.compile(r"^(?P<name>.{2,120}?)[,;]?\s*(?:[-–—(]\s*)?\b(?:an?|organi[sz]ed|incorporated|registered|formed|existing)\s+(?P<rest>.*)$")
_LAWS_OF = re.compile(r"(?:laws? of|(?:incorporated|registered|organi[sz]ed|formed|located|based|domiciled) in)\s+(?:the\s+)?(?P<place>[A-Z][\w.'’& ]*?(?:,\s*[A-Z][\w.' ]+?)?)\s*(?=[,;()]|\.(?:\s|$)|$|\s(?:and|is|with|which|on|as|in|under)\b)")
_KIND = re.compile(r"\s+(?:(?:private|public|simplified|exempted|registered|non-?profit|professional|wholly[- ]owned|general|statutory|business|foreign)\s+)*(?:limited|liability|corporation|company|partnership|trust|stock|entity|subsidiary|unlimited|joint|branch|private|public|simplified|exempted|general|statutory|business|llc|llp|l\.l\.c|insurance|captive)\b", re.I)
_BRACKET = re.compile(r"^(?P<name>.*\S)\s*(?:[(\[{]\s*(?P<in>[^()\[\]{}]{2,60}?)\s*[)\]}]|\s[-–—]\s*(?P<dash>[^()\[\]{}]{2,60}?)|,\s*(?P<comma>[^,()\[\]{}]{2,60}?))\.?$")
_VERB = re.compile(r"\b(?:is|are|were|was|which|that|have|has|owns?|(?<!wholly )(?<!wholly-)owned|pursuant|following|included|omitted)\b")
_ADDRESS = re.compile(r"\d{2,}|\b(?:road|rd|street|avenue|boulevard|district|county|floor|fl|suite|building|town)\b", re.I)
_NONE = re.compile(r"(?:\bno|not have any|has no)\s+(?:\w+\s+){0,2}subsidiar", re.I)
_LEFT_OUT = re.compile(r"omitted|not (?:listed|included|named)|601\s*\(b\)", re.I)
_OMITTED = re.compile(r"(?:omitted|excluded|not (?:listed|included|named)|do(?:es)? not (?:include|list)|601\s*\(b\)|significant subsidiar|principal subsidiar|not constitute a)", re.I)


def _rows(raw: bytes) -> list[list[str]]:
    """The exhibit as rows of cells."""
    if is_html(raw):
        lines = sec_text.paragraphs(raw)
    else:
        lines = []
        for line in re.sub(r"<[^>\n]{1,80}>", " ", sec_text.decode(raw)).splitlines():
            if lines and re.match(r"\s*[a-z]", line) and lines[-1].strip() and _FORM_WORD.search(lines[-1]) and not re.search(r"\S {2,}\S", line.strip()):
                lines[-1] = f"{lines[-1].rstrip()} {line.strip()}"            # a sentence that goes on
            else:
                lines.append(line)
    return [cells for line in lines if (cells := [c.strip(" \t|") for c in _COLUMNS.split(line.strip()) if c.strip(" \t|.")])]


_ONLY_FORM = re.compile(rf"(?:{_FORM_WORD.pattern}|(?:de|et)\b|[\W\d])+", re.I)


def _join_wrapped(rows: list[list[str]]) -> list[list[str]]:
    """A name that goes on in the next line of its column: "Alpha Power Semiconductor | Taiwan", then "Corporation"."""
    out: list[list[str]] = []
    for cells in rows:
        cells = [c for c in cells if not _MARK.fullmatch(c)]
        if not cells:
            continue
        if len(cells) > 1 and not _FORM_WORD.search(cells[0]) and _ONLY_FORM.fullmatch(cells[1]) and re.search(r"[a-z]{2}", cells[1], re.I) and not sec_places.find(cells[1]):  # "Alpha Australia | Ltd"
            cells = [f"{cells[0]} {cells[1]}", *cells[2:]]
        first, last = cells[0], out[-1] if out else None
        if last and len(last[0]) < 120 and not _HEADING.search(first) and not _HEADING.search(last[0]) and not sec_places.find(last[0]) and not sec_places.find(first):
            placed, here = any(sec_places.find(c) for c in last[1:]), any(sec_places.find(c) for c in cells[1:])
            if _ONLY_FORM.fullmatch(first):
                goes_on = placed and not here and (len(cells) == 1 or first.endswith(".")) or len(last) == 1 and (here or "." in first or last[0].endswith(","))
            else:                                              # "Alpha International | France", then "Services, Inc."
                goes_on = placed and len(cells) == 1 and bool(_FORM_WORD.search(first)) and not _FORM_WORD.search(last[0]) and not _VERB.search(first)
            if goes_on:
                out[-1] = [f"{last[0]} {first}", *last[1:], *cells[1:]]
                continue
        out.append(cells)
    return out


_DESCRIPTION = re.compile(r"^\(|^an? |incorporated|organi[sz]ed|corporation|company", re.I)   # "(Incorporated in Germany)" is about the company above it


def _place_lines(rows: list[list[str]]) -> Optional[str]:
    """Where a bare place on a line of its own belongs: "after" its company or "before" a group of companies. None when
    the order of the lines does not tell; such places are not used, because a wrong guess moves every place by one company."""
    order = ""
    for cells in rows:
        if len(cells) == 1 and not _HEADING.search(cells[0]):
            if sec_places.find(cells[0]) or _kind_of_company(cells[0]):
                order += "" if _DESCRIPTION.search(cells[0]) else "P"
            elif _FORM_WORD.search(cells[0]) and not _VERB.search(cells[0]) and len(cells[0]) < 200 and not _read_line(_name(cells[0]))[2]:
                order += "C"
    if "P" not in order or "C" not in order:
        return "after" if order else None
    if order[0] == "P":
        return "before" if order[-1] == "C" or "CC" in order else None
    if order[-1] == "P":
        return "after"
    return "before" if "CC" in order and order.count("C") > 1.5 * order.count("P") else None


def _name(text: str) -> str:
    text = re.sub(r"(?:\s*(?:[(\[]\s*(?:\d{1,2}|[a-z]|\d{1,3}(?:\.\d+)?\s*%)\s*[)\]]|[*†‡§]+))+\s*$", "", re.sub(r"\s+", " ", text))
    text = re.sub(r"^[(\[]?\d+(?:\.\d+)?%\s+(?:(?:owner(?:ship)?|owned|interest)[)\]]?\s+)?(?:(?:of|in)\s+)?", "", text)
    return re.sub(r"^(?:[(\[]?\d{1,3}[.)\]]\s+|[(\[]?(?:[a-z]|[ivx]{2,4})[)\]]\s+|[•·●○▪*–—-]+\s*)", "", text).strip(" ,;:-–—")


def _kind_of_company(cell: str) -> Optional[tuple[str, str]]:
    """The place in "a Delaware limited liability company (Parent)"."""
    if not re.match(r"an?\s", cell, re.I):
        return None
    rest = re.sub(r"\s*\([^)]*\)$", "", cell).split(" ", 1)[-1]
    kind = _KIND.search(" " + rest)
    return sec_places.find(rest[:max(kind.start() - 1, 0)], adjectives=True) if kind else None


def _place_at_the_end(text: str) -> tuple[str, Optional[str], Optional[tuple[str, str]]]:
    """"Example Pte Ltd Singapore": the last one to four words are a place, and a company's name ends before them."""
    words = text.split(" ")
    cuts = [(" ".join(words[:-n]), " ".join(words[-n:])) for n in range(min(4, len(words) - 2), 0, -1)]
    cuts += [(text[:m.end()], text[m.end():]) for m in re.finditer(r"[a-z.)](?=[A-Z])", text)]        # "Example Ltd.Korea"
    for name, written in cuts:
        if len(written) > 2 and re.search(rf"(?:{_FORM_WORD.pattern})[.)]*$", name, re.I) and (found := sec_places.find(written)):
            return name, written, found
    return text, None, None


def _read_line(text: str) -> tuple[str, Optional[str], Optional[tuple[str, str]]]:
    """(name, place as written, place) of a company described in one line: "X, a Delaware corporation", "X (Japan)",
    "X, organized under the laws of France"."""
    text = re.sub(r"\b(an?) wholly[- ]owned (?!subsid)", r"\1 ", text)
    sentence = _SENTENCE.match(text)
    if sentence:
        rest = sentence["rest"]
        laws = _LAWS_OF.search(text, sentence.end("name"))
        if laws and (found := sec_places.find(laws["place"])):
            return sentence["name"], laws["place"], found
        kind = _KIND.search(" " + rest)
        if kind and (found := sec_places.find(rest[:max(kind.start() - 1, 0)], adjectives=True)):
            return sentence["name"], rest[:kind.start() - 1], found
    bracket = _BRACKET.match(text)
    if bracket:
        written = bracket["in"] or bracket["dash"] or bracket["comma"]
        if found := sec_places.find(written):
            return bracket["name"], written, found
    return _place_at_the_end(text)


_INCORPORATED = re.compile(r",?\s+(?:incorporated|registered|organi[sz]ed|formed) (?:in|under the laws of)\s+(?:the\s+)?(?:state of\s+)?(?P<place>[A-Z][^,;.]*?)(?=\s*[,;.]|\s+and\s|\s+do(?:es)?\s|$)")
_JOINED = re.compile(r"\b(?:Inc\.?|LLC|L\.L\.C\.|Ltd\.?|Limited|GmbH|B\.V\.|K\.K\.|Corporation)(?: \([^)]*\))? (?=[A-Z][\w&-]+)(?!(?:Inc|LLC|Ltd|Limited|Liability|GmbH|Corp|Corporation|Co|Company|SA|KK|Pte|Pty|LP|PLC|Sdn|Bhd)\b)")
_COMPANY = re.compile(r"((?:[\w&().'’-]+,?\s+){1,3})(?:[Ii]nc|INC|Incorporated|Corp|Corporation|LLC|L\.L\.C|Ltd|LTD|Limited|G[Mm][Bb][Hh]|B\.?V|S\.A|S\.?[Rr]\.?[Ll]|SARL|K\.?K|O[Yy]|AB|PLC|plc)\b")


def _several(name: str) -> bool:
    """A cell with more than one company in it ("Alpha, Inc. Beta GmbH Gamma, LLC"), read as one name. A branch or a former name is not another company."""
    name = re.sub(r"\s*\((?:f/?k/?a|formerly)\b.*", "", name, flags=re.I)
    if re.search(r"\b(?:Branch|Office)\)?$", name):
        return False
    joined = len(_JOINED.findall(name))
    return joined >= 2 or (joined == 1 and bool(re.search(r"(?:LLC|L\.L\.C\.) [A-Z]\w+.*(?:Inc|LLC|Ltd|Limited|Corporation)\.?$", name)))


def _paragraph(text: str) -> Optional[tuple[list[tuple[str, str, tuple[str, str]]], bool]]:
    """Companies listed in running text: "Alpha, Inc., a Delaware corporation, is a subsidiary of the Company. Alpha and its
    subsidiaries, Beta Ltd., incorporated in Taiwan, and Gamma GmbH, incorporated in Germany, do business ...", and
    whether every one was read. None if the text is not such a list."""
    found = list(_INCORPORATED.finditer(text))
    start = 0 if not found else max((m.end() for m in re.finditer(r"\bsubsidiar(?:y|ies),\s+", text[:found[0].start()])), default=0)
    if len(found) < (1 if start else 2):
        return None
    out, complete = [], True
    if start:
        owner = _read_line(_name(re.split(r",\s+(?:is|are)\s", text[:start], maxsplit=1)[0]))
        if owner[2]:
            out.append(owner)
        else:
            complete = False
    for match in found:
        name = _name(re.sub(r"^[\s,;]*(?:and\s+)?", "", text[start:match.start()]))
        place = sec_places.find(match["place"])
        start = match.end()
        if place and 2 <= len(name) <= 150 and not _VERB.search(name) and not re.search(r"[;]|\.\s+[A-Z][a-z]+ (?:and|does|do)\b", name):
            out.append((name, match["place"], place))
        else:
            complete = False
    return out, complete


def _fit(items: list[dict]) -> tuple[int, int]:
    """How many names of companies agree with the place that stood on a line of its own, and how many do not."""
    hints = [(i["found"][1] in countries) for i in items if i["alone"] and i["found"] and (countries := sec_places.hinted(i["name"]))]
    return sum(hints), len(hints) - sum(hints)


def _companies(rows: list[list[str]], layout: Optional[str]) -> tuple[list[dict], bool]:
    """The companies, and whether part of the exhibit is text in one piece. layout: see _place_lines."""
    group: Optional[tuple[str, tuple[str, str]]] = None        # a place, followed by its companies
    items: list[dict] = []
    by_place = sum(len(cells) > 1 and not cells[0].startswith("(") and sec_places.find(cells[0]) is not None and bool(_FORM_WORD.search(cells[1]))
                   for cells in rows) >= 3                     # "Austria | Alpha", a table with the place first
    run_together = in_address = False                          # in_address: below a name stand its street and city
    pending: Optional[dict] = None                             # a name on a line of its own; the place may be the next line

    def add(name: str, place_text: Optional[str], found: Optional[tuple[str, str]], alone: bool = False) -> Optional[dict]:
        if _ONLY_FORM.fullmatch(name):                         # what is left of a name that was cut in two
            return None
        items.append({"name": _name(name), "place_text": place_text, "found": found, "row": row, "alone": alone})
        return items[-1]

    for row, cells in enumerate(rows):
        listed = _paragraph(cells[0]) if len(cells) == 1 and len(cells[0]) > 200 else None
        if listed:
            for name, written, place in listed[0]:
                add(name, written, place)
            run_together = run_together or not listed[1]
            pending = group = None
            continue
        found = [sec_places.find(c) or _kind_of_company(c) for c in cells]
        if found[0] and len(cells) > 1 and re.search(r",\s*(?:inc|llc|l\.l\.c|ltd|l\.?p)\b", cells[0], re.I):
            found[0] = None                                    # "TN, Inc. | Arizona" is a company
        if len(cells) == 1 and found[0]:
            about_above = _DESCRIPTION.search(cells[0])
            group = None
            if not about_above and layout == "before":
                group = None if in_address else (cells[0], found[0])     # the last line of an address is not a heading
            elif not about_above and layout is None:
                pass
            elif pending is not None:
                pending |= {"place_text": cells[0], "found": found[0], "alone": not about_above}
            elif not in_address and row and len(rows[row - 1]) == 1 and items and not _HEADING.search(rows[row - 1][0]) \
                    and rows[row - 1][0].split(" ")[0] == items[-1]["name"].split(" ")[0] != rows[row - 1][0] and items[-1]["row"] < row - 1:
                add(rows[row - 1][0], cells[0], found[0])      # a name without "Ltd.", but like the one before it
            pending = None
            continue
        pending = None
        if len(cells) == 1 and re.fullmatch(r"[A-Z][\w .]+,?\s+[A-Z]{2}\.?,?\s+\d{5}(?:-\d{4})?", cells[0]):     # "Austin, TX 78701"
            in_address = True
            continue
        if group and len(cells) == 1 and (group[0].isupper() and cells[0].isupper() and len(cells[0]) > 12 or cells[0].endswith(":")) and not _FORM_WORD.search(cells[0]):
            group = None                                       # the next country, written in a way that is not recognised: do not go on with the last one
        if found[0]:                                           # the place comes first
            own = _read_line(_name(cells[1]))
            own = own if own[2] and _FORM_WORD.search(own[0]) else None
            if not cells[0].startswith("(") and len(cells) <= 3 and (
                    own or not found[1] and (_FORM_WORD.search(cells[1]) or by_place and re.match(r"[A-Z]\w+ \w", cells[1]) and not _HEADING.search(cells[1]))):
                group = (cells[0], found[0])                   # "Chile | Alpha S.A. (Chile)", then more companies in Chile
                add(*(own or (cells[1], *group)))
            elif own:                                          # the end of the left column's name, then a company of the right column
                add(*own)
            continue
        if len(cells) > 1 and all((line := _read_line(_name(c)))[2] and _FORM_WORD.search(line[0]) for c in cells):
            for c in cells:                                    # companies side by side, each with its place
                name, written, place = _read_line(_name(c))
                add(name, written, place)
            continue
        if any(len(c) > 200 and len(_FORM_WORD.findall(c)) >= 4 and not _VERB.search(c[:200]) for c in cells):
            run_together = True                                # a picture of the page with its text in one piece
            continue
        if len(cells) > 1 and not any(found) and all(_FORM_WORD.search(c) and c[0].isupper() and not _VERB.search(c) and not _HEADING.search(c)
                                                     for c in cells):
            for c in cells:                                    # companies side by side, perhaps with their addresses
                address = re.match(rf"(.*?{_FORM_WORD.pattern}[.,]?)\s+(\d.*)", c, re.I)
                add(address[1] if address else c, address[2][:80] if address else None, None)
            continue
        first = _name(cells[0])
        inner = re.match(r"\(([^()]*)\)", first)               # "(A Minnesota corporation)" below the registrant, "(Philippines), Inc." cut off
        if inner and (sec_places.find(inner[1]) or _kind_of_company(inner[1])):
            continue
        if not 2 <= len(first) <= 400 or _ONLY_FORM.fullmatch(first) or _HEADING.search(first) and not (any(found) and _FORM_WORD.search(first)):
            continue
        at = next((i for i, f in enumerate(found) if f), None)
        if at is not None:
            if not _VERB.search(first) or _FORM_WORD.search(first) and len(first) < 100:
                add(first, cells[at], found[at])
                group = None
            continue
        name, written, place = _read_line(first)
        if place and _name(name) and not _HEADING.search(name) and (_FORM_WORD.search(name) or not _ADDRESS.search(name)):
            add(name, written, place)
            in_address = False
        elif not _FORM_WORD.search(first) or _VERB.search(first) or len(first) > 200:
            in_address = in_address or bool(items) and len(cells) == 1 and bool(re.search(r"\d", first))
            continue
        elif group and len(cells) == 1:
            add(first, *group, alone=True)
        else:
            item = add(first, cells[1][:80] if len(cells) > 1 else None, None)
            pending = item if len(cells) == 1 else None
            in_address = False
    return items, run_together


def subsidiaries(raw: bytes) -> dict:
    """Names and places of incorporation, in the order of the exhibit. A company without a recognised place keeps
    `place` = null; headings and notes are left out."""
    rows = _join_wrapped(_rows(raw))
    whole = " ".join(" ".join(r) for r in rows)
    order = _place_lines(rows)
    items, run_together = _companies(rows, order)
    read = {way: _companies(rows, way) for way in ("before", "after")}
    if any(i["alone"] for found, _ in read.values() for i in found):   # places on lines of their own: the names tell which way fits
        fit = {way: _fit(found) for way, (found, _) in read.items()}
        best = max(fit, key=lambda way: (fit[way][0] - fit[way][1], way == order))
        if sum(fit[best]) < 3 and order:
            best = order
        if fit[best][0] >= 3 and fit[best][0] > 2 * fit[best][1]:
            items, run_together = read[best]
        elif sum(fit[best]) >= 3:                              # neither way fits
            items, run_together = _companies(rows, None)
    if any(i["found"] for i in items):
        if items[0]["found"] is None and items[0]["place_text"] is None and (len(items) == 1 or items[1]["row"] > items[0]["row"] + 1):      # the registrant's own name above the list
            items.pop(0)
    companies = len({re.sub(r"\W+", "", words).lower() for words in _COMPANY.findall(whole)})       # different names: an owner repeated on every line is one
    if (companies >= 5 and len(items) < 0.35 * companies) or (companies >= 10 and len(items) < 0.55 * companies) or any(_several(i["name"]) for i in items):
        run_together = True                                    # far more companies in the text than were read, or several in one name: never call that a full list
    out = [{"number": n, "name": i["name"], "place_text": i["place_text"], "place": i["found"][0] if i["found"] else None,
            "country": (i["found"][1] or None) if i["found"] else None} for n, i in enumerate(items, 1)]
    if out:
        status = "partly_read" if run_together else "extracted"
    else:
        status = "no_names" if run_together else "no_subsidiaries" if _NONE.search(whole) else "names_omitted" if _LEFT_OUT.search(whole) else "no_names"
    return {"status": status, "count": len(out),
            "without_place": sum(i["place"] is None for i in out), "partial_list": bool(_OMITTED.search(whole)), "items": out}


# ---------- which documents a filing has ----------
_ARCHIVES = "/Archives/edgar/data"
_XML_DECLARATION = re.compile(r"^\s*<\?xml[^>]*\?>")


def filing_documents(raw: bytes) -> list[dict]:
    """The documents of a filing from its index page (<accession>-index.htm): type, file name and link. The site answers
    with a web page or, for the same address, with XML. ValueError if it is neither."""
    page = _XML_DECLARATION.sub("", sec_text.decode(raw))
    out = []
    for block in re.findall(r"<file>(.*?)</file>", page, re.S):
        fields = {tag: html.unescape(value).strip() for tag, value in re.findall(r"<(type|doc|doc-href)>(.*?)</\1>", block, re.S)}
        out.append((fields.get("type", ""), fields.get("doc-href", "")))
    if not out:
        for row in lxml_html.fromstring(page).iter("tr"):
            cells, link = row.findall("td"), row.find(".//a[@href]")
            if len(cells) == 5 and link is not None:
                out.append((sec_text._clean(cells[3].text_content()), link.get("href")))
    documents = []
    for kind, href in out:
        path = re.sub(r"^(?:https://www\.sec\.gov)?(?:/ix\?doc=)?", "", href)
        path = re.sub(r"/data/0+", "/data/", path)                     # the XML pads the number, which is redirected
        if path.startswith(_ARCHIVES) and not path.endswith("/"):   # before 2001 an exhibit has no file of its own
            documents.append({"type": kind, "document": path.rsplit("/", 1)[-1], "url": ARCHIVES_URL + path[len(_ARCHIVES):]})
    if not documents:
        raise ValueError("no documents on the index page")
    return documents


def split_submission(raw: bytes) -> list[tuple[str, bytes]]:
    """(type, content) of every document in the full text of a filing, the only form in which those before 2001 exist."""
    out = []
    for block in re.findall(rb"<DOCUMENT>(.*?)(?:</DOCUMENT>|\Z)", raw, re.S | re.I):
        kind = re.search(rb"<TYPE>([^\r\n<]*)", block, re.I)
        text = re.search(rb"<TEXT>(.*?)(?:</TEXT>|\Z)", block, re.S | re.I)
        out.append((kind[1].decode("latin-1").strip() if kind else "", text[1] if text else block))
    return out
