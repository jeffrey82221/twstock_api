"""What a sentence of a US filing says about a company named in it: a rule matches, or the answer is None.

Being named is not a relationship. A category is given only when the wording states the role towards the filer itself:
"our foundries include X", "sales to X accounted for 14% of our revenue", "we compete with X". Third parties' roles
("our competitors rely on foundries such as X", "GUC subcontracts the assembly to X") and sentences that state two
roles get none. Rules only: the same sentence always gives the same answer. RULES names every rule in the output.
"""
from __future__ import annotations

import re
from typing import Optional

RELATIONS = ("supplier", "customer", "competitor", "joint_venture")
RULES = {
    "supplier_noun": "supplier", "made_by": "supplier", "relies_on": "supplier", "buys_from": "supplier",
    "customer_noun": "customer", "share_of_revenue": "customer", "sells_to": "customer",
    "competitor_noun": "competitor", "competes_with": "competitor", "joint_venture": "joint_venture",
}
_I = re.I
_SELF = re.compile(r"\b(?:we|our|ours|us|the company|the company[’']s|the registrant)\b", _I)
_ROLE = re.compile(
    r"\b(?<!non-)(?:(?P<customer>(?:end[- ])?customers?(?!\s+(?:care|relationships?|revenues?|services?|support)\b)|distributors?)"
    r"|(?P<supplier>(?:sub-?contractors?|(?:contract|outside|outsourced|original design|third[- ]party)?\s*manufacturers"
    r"|contract manufacturer|manufacturing (?:partners?|contractors?|subcontractors?|services? providers?)"
    r"|(?:third[- ]party |independent |wafer |silicon |semiconductor |merchant )*foundr(?:y|ies)(?: (?:partners?|suppliers?|vendors?))?"
    r"|suppliers?|vendors?|odms?|(?:assembly|packaging|test(?:ing)?)[\w ,/&-]{0,40} (?:houses?|partners?|providers?|suppliers?|vendors?))))\b", _I)
# After the role noun: the name itself, or words that open a list of names.
_OPENS = re.compile(r"^[\s,(–—:-]*$|^.{0,160}?(?:\b(?:includ(?:e|es|ed|ing)|such as|namely|like|are|is|were|was|e\.g\.?)\b|[:–—(]|, )", _I | re.S)
_THIRD_PARTY = re.compile(r"\b(?:rel(?:y|ies|ied|ying)|us(?:e|es|ed|ing)|depend\w*|subcontracts?|outsourc\w+|benefit\w*|acquired|purchase of)\b", _I)
_COMPETES = re.compile(r"\b(?:compet(?:e|es|ed|ing)|competition)\b.{0,160}?\b(?:with|against|from|by)\b(?P<rest>.*)$", _I | re.S)
_MADE_BY = re.compile(r"\b(?:manufactur|fabricat|produc|assembl|packag|test|suppli|mad|built|build|handl|perform)\w*\b[^;]{0,160}?\bby\b(?P<rest>.*)$",
                      _I | re.S)
_RELIES = re.compile(r"\b(?:we|the company|our \w+)\b[^;]{0,80}?\b(?:rel(?:y|ies|ied)|depends?|depended|dependent|dependence|reliance|reliant)\b"
                     r"[^;]{0,40}?\b(?:up)?on\b(?P<rest>.*)$", _I | re.S)
_BUYS = re.compile(r"\b(?:we|the company)\b[^;]{0,80}?\b(?:purchas|buy|bought|sourc|procur|obtain)\w*\b[^;]{0,160}?\bfrom\b(?P<rest>.*)$", _I | re.S)
_SELLS = re.compile(r"\b(?:we|the company)\b[^;]{0,60}?\b(?:sell|sold|ship|shipped|suppl(?:y|ied)|provided?)\b[^;]{0,120}?\bto\b(?P<rest>.*)$", _I | re.S)
_SHARE = re.compile(r"\b(?:account(?:ed|ing|s)? for|represent(?:ed|ing|s)?|constitut(?:ed|ing|es)?|compris(?:ed|ing|es)?|contribut(?:ed|ing|es)?)\b"
                    r"[^;]{0,120}?\b(?:revenues?|sales|receivables?)\b", _I)
_NOT_GOODS = re.compile(r"\b(?:stakes?|shares?|stock|interests?|business|assets|notes|subsidiar(?:y|ies)|facilit(?:y|ies)|plant|notice|information"
                        r"|licen[sc]es?|rights?|funding|loans?|guarant\w+|services)\b", _I)
_NOT_REVENUE = re.compile(r"\b(?:purchases?|purchased|cost of|market share|suppl(?:y|ied) by|vendors?)\b", _I)
_WE_SUPPLY = re.compile(r"\b(?:we|the company|our \w+(?: \w+)?)\b[^;]{0,80}?\b(?:suppl(?:y|ies|ied)|sells?|sold|ship(?:s|ped)?|provided?|market(?:s|ed)?)\b"
                        r"(?![^;]*\bby\b)", _I)
_JOINT = re.compile(r"\bjoint(?:ly)?[- ](?:venture|owned)\b", _I)
MAX_LIST = 600                        # characters between the words that state the role and the name


def _first_person(text: str) -> bool:
    return bool(_SELF.search(text))


def classify(sentence: str, start: int, end: int) -> Optional[str]:
    """The key of RULES that states the role of sentence[start:end], or None."""
    before, after = sentence[:start], sentence[end:]
    found: list[str] = []
    competes = _COMPETES.search(before)
    rivals = list(re.finditer(r"\bcompetitors?\b", before, _I))
    gap = before[rivals[-1].end():] if rivals else ""
    if competes and len(competes["rest"]) <= MAX_LIST and not _THIRD_PARTY.search(competes["rest"]):
        found.append("competes_with")
    elif rivals and len(gap) <= MAX_LIST and _OPENS.match(gap) and not _THIRD_PARTY.search(gap):
        found.append("competitor_noun")
    role = None
    for role in _ROLE.finditer(before):
        pass                                              # the last role named before the company
    if role and len(before) - role.end() <= MAX_LIST:
        gap, kind = before[role.end():], role.lastgroup
        lead = before[max(0, role.start() - 160):role.start()]
        if _OPENS.match(gap) and not _THIRD_PARTY.search(gap) and not re.match(r"\s*(?:to|of|for)\s+(?!our\b|us\b|the company\b)", gap, _I):
            if kind == "customer" and (_first_person(before) or _SHARE.search(after)):
                found.append("customer_noun")
            elif kind == "supplier" and _first_person(lead + gap) and not re.search(r"\b(?:customers?|compet\w+)\b", before, _I) \
                    and not _WE_SUPPLY.search(lead):
                found.append("supplier_noun")

    if not re.search(r"\b(?:customers?|competitors?|compet\w+)\b", before, _I):
        for rule, regex in (("made_by", _MADE_BY), ("relies_on", _RELIES), ("buys_from", _BUYS)):
            match = regex.search(before)
            if match and len(match["rest"]) <= MAX_LIST and not re.search(r"\bto\b", match["rest"], _I):
                if rule == "made_by" and re.search(r"\b(?:OEMs?|every)\b", match["rest"]):
                    continue                              # "offered by every leading PC OEM, including X": X is a buyer
                if rule != "made_by" or _first_person(before) or _first_person(after[:80]):
                    found.append(rule)
                    break
    share = _SHARE.search(after)
    if share and share.start() <= MAX_LIST and not _NOT_REVENUE.search(sentence):
        found.append("share_of_revenue")
    sells = _SELLS.search(before)
    if (sells and len(sells["rest"]) <= 200 and not _NOT_REVENUE.search(sentence) and not _NOT_GOODS.search(before)
            and not _THIRD_PARTY.search(sells["rest"])):
        found.append("sells_to")
    if _JOINT.search(before[-200:]) and re.search(r"\b(?:we|our|us|ourselves)\b", sentence, _I):
        found.append("joint_venture")
    relations = {RULES[rule] for rule in found}
    return found[0] if len(relations) == 1 else None
