"""US company profiles, filing lists and financial statements from SEC EDGAR, for the Taiwan supply chain's customers.

Upstream (free, no key; every request goes through sec_client.py): data.sec.gov `submissions` (profile and filing list)
and `companyfacts` (every number of every XBRL report, each with its accession number).

What is kept: STORE_DIR/<cik>/, only the parts used here.
  filings.json.gz   periodic and current reports (FORMS)       facts.json.gz   the concepts of METRICS
  obtained.json     when each filing (`filings`) and its numbers (`facts`) were obtained, Taipei date by accession number:
                    one date of one company is one "update". Upstream adds the numbers of some reports late, or never.
  profile/<date>.json   the profile, written only when it changed; older ones cannot be downloaded again
SCOPE_FILE lists the companies of the database (tools/sec_update.py downloads them). Any other company with a ticker
can be asked for by the per-company routes, which download it when needed.
INDEX_FILE adds the members of the S&P 500 since 2019 (`companies`), only for filings and numbers: prices, mentions and report
texts stay with SCOPE_FILE. Tickers are used again by other companies, so every row has its dates and what shows that it is the one.

Point in time: a number is known from the moment its filing was public (`pit.sec_available_at`, Taipei time). The value
first reported and every later different one are separate versions. The profile is today's: it is only valid from the
day it was obtained, never for the past.

Periods come from `start` and `end`. Upstream's `fy` / `fp` describe the filing, not the number, and are not used.
"""
from __future__ import annotations

import hashlib
import asyncio
import csv
import gzip
import json
import math
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from . import sec_client
from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .local_dirs import STORES, local_dir
from .pit import sec_available_at
from .request_deadline import run_with_deadline, shared
from .sec_client import SecNotFound

SOURCE = "U.S. Securities and Exchange Commission, EDGAR"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/"
TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data"
STORE_DIR = local_dir(STORES / "sec_edgar", "SEC_EDGAR_DIR")
SCOPE_FILE = Path(__file__).with_name("sec_companies.csv")
INDEX_FILE = Path(__file__).with_name("sp500_ciks.csv")
INDEX_GROUP = "sp500"
TOTAL_BUDGET_S = 35.0                 # below Postgres' 45 s http.timeout_msec
FRESH_S = 6 * 3600.0

# Annual, quarterly and current reports, late-filing notices, and their amendments.
FORMS = re.compile(r"(10-K|10-K405|10-KT|10-Q|10-QT|20-F|40-F|6-K|8-K|NT 10-K|NT 10-Q|NT 20-F)(/A)?")

# metric -> concepts, best first. Only concepts that mean the same thing: what does not match stays empty.
# `Revenues` is total revenue; the ASC 606 concept leaves out leases and the like, so it comes second.
METRICS: dict[str, tuple[str, ...]] = {
    "revenue": ("us-gaap:Revenues", "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
                "us-gaap:SalesRevenueNet", "us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax",
                "ifrs-full:Revenue", "ifrs-full:RevenueFromContractsWithCustomers"),
    "cost_of_revenue": ("us-gaap:CostOfRevenue", "us-gaap:CostOfGoodsAndServicesSold", "us-gaap:CostOfGoodsSold",
                        "ifrs-full:CostOfSales"),
    "gross_profit": ("us-gaap:GrossProfit", "ifrs-full:GrossProfit"),
    "research_and_development": ("us-gaap:ResearchAndDevelopmentExpense", "ifrs-full:ResearchAndDevelopmentExpense"),
    "operating_income": ("us-gaap:OperatingIncomeLoss", "ifrs-full:ProfitLossFromOperatingActivities"),
    # Two different numbers, never filled in from each other: what belongs to the parent's shareholders (EPS and P/E use
    # this one), and the whole group's including the noncontrolling interests (NCI) in subsidiaries.
    "net_income": ("us-gaap:NetIncomeLoss", "ifrs-full:ProfitLossAttributableToOwnersOfParent"),
    "net_income_including_nci": ("us-gaap:ProfitLoss", "ifrs-full:ProfitLoss"),
    "eps_basic": ("us-gaap:EarningsPerShareBasic", "us-gaap:EarningsPerShareBasicAndDiluted",
                  "ifrs-full:BasicEarningsLossPerShare"),
    "eps_diluted": ("us-gaap:EarningsPerShareDiluted", "us-gaap:EarningsPerShareBasicAndDiluted",
                    "ifrs-full:DilutedEarningsLossPerShare"),
    "diluted_shares": ("us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding", "ifrs-full:AdjustedWeightedAverageShares"),
    "operating_cash_flow": ("us-gaap:NetCashProvidedByUsedInOperatingActivities",
                            "ifrs-full:CashFlowsFromUsedInOperatingActivities"),
    "capital_expenditure": ("us-gaap:PaymentsToAcquirePropertyPlantAndEquipment", "us-gaap:PaymentsToAcquireProductiveAssets",
                            "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
    "cash": ("us-gaap:CashAndCashEquivalentsAtCarryingValue", "ifrs-full:CashAndCashEquivalents"),
    "receivables": ("us-gaap:AccountsReceivableNetCurrent", "us-gaap:ReceivablesNetCurrent"),
    "inventory": ("us-gaap:InventoryNet", "ifrs-full:Inventories"),
    "current_assets": ("us-gaap:AssetsCurrent", "ifrs-full:CurrentAssets"),
    "total_assets": ("us-gaap:Assets", "ifrs-full:Assets"),
    "current_liabilities": ("us-gaap:LiabilitiesCurrent", "ifrs-full:CurrentLiabilities"),
    "total_liabilities": ("us-gaap:Liabilities", "ifrs-full:Liabilities"),
    "equity": ("us-gaap:StockholdersEquity", "ifrs-full:EquityAttributableToOwnersOfParent"),
    # After preferred dividends. Some tag nothing else as their profit (Booking Holdings).
    "net_income_to_common": ("us-gaap:NetIncomeLossAvailableToCommonStockholdersBasic",),
    # Without the discontinued operations. Some tag nothing else as their cash flow (Darden, FMC).
    "operating_cash_flow_continuing": ("us-gaap:NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",),
    # The whole group's, like `net_income_including_nci`: never filled in from `equity` or the other way round.
    "equity_including_nci": ("us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "ifrs-full:Equity"),
    # All interest, before interest income. Most banks use the second concept since 2024; the one that has both with different
    # numbers (International Paper) has the whole under the first. Many only give a part, the net, or what they paid in cash.
    "interest_expense": ("us-gaap:InterestExpense", "us-gaap:InterestExpenseOperating", "us-gaap:InterestExpenseNonoperating",
                         "us-gaap:InterestAndDebtExpense"),
    # On debt only: the same as the whole in 15% of the reports that have both.
    "interest_expense_debt": ("us-gaap:InterestExpenseDebt",),
    # Interest income less interest expense: below zero for most companies, the main income of a bank.
    "net_interest_income": ("us-gaap:InterestIncomeExpenseNet", "us-gaap:InterestIncomeExpenseNonoperatingNet"),
    # In cash: without the interest that became part of the cost of an asset, and with it.
    "interest_paid": ("us-gaap:InterestPaidNet",),
    "interest_paid_gross": ("us-gaap:InterestPaid",),
    # Banks, insurers and many REITs have no operating income: this is the profit line they do report.
    "pretax_income": ("us-gaap:IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                      "us-gaap:IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                      "ifrs-full:ProfitLossBeforeTax"),
    "income_tax": ("us-gaap:IncomeTaxExpenseBenefit", "ifrs-full:IncomeTaxExpenseContinuingOperations"),
    # Counts of a day, as filed. The cover page's is newer (`period_end` is the day of the count), but upstream has none when
    # the cover gives each share class on its own. Splits after the filing are not in it.
    "shares_outstanding_cover": ("dei:EntityCommonStockSharesOutstanding",),
    "shares_outstanding_balance": ("us-gaap:CommonStockSharesOutstanding",),
}
# Per-share values and average share counts are not sums over quarters: never obtained by subtraction.
NOT_ADDITIVE = frozenset({"eps_basic", "eps_diluted", "diluted_shares"})
FLOWS = frozenset({"revenue", "cost_of_revenue", "gross_profit", "research_and_development", "operating_income", "net_income",
                   "net_income_including_nci", "operating_cash_flow", "capital_expenditure", "interest_expense", "net_interest_income",
                   "interest_expense_debt", "interest_paid", "interest_paid_gross", "pretax_income", "income_tax", "net_income_to_common",
                   "operating_cash_flow_continuing"})
# Added 2027-01 (I090). Their periods do not decide where a fiscal year starts: some file them with dates a few days off.
NO_FISCAL_YEAR = frozenset({"equity_including_nci", "interest_expense", "interest_expense_debt", "net_interest_income", "interest_paid",
                            "interest_paid_gross", "pretax_income", "income_tax", "net_income_to_common", "operating_cash_flow_continuing", "shares_outstanding_cover", "shares_outstanding_balance"})
NOT_NEGATIVE = frozenset({"revenue", "cost_of_revenue", "research_and_development"})
# Filed below zero, these have the wrong sign. (A difference of two cumulative capital expenditures can be below zero.)
UNSIGNED = NOT_NEGATIVE | {"capital_expenditure", "interest_expense", "interest_expense_debt", "interest_paid", "interest_paid_gross"}
SIGNED = frozenset({"operating_income", "operating_cash_flow", "equity"})
FOLLOWS_REVENUE = frozenset({"gross_profit", "operating_income"})
# Kept only to tell whether a filing has noncontrolling interests at all (`_mistagged_net_income`); not a metric.
NCI_INCOME = frozenset({"us-gaap:NetIncomeLossAttributableToNoncontrollingInterest",
                        "us-gaap:NetIncomeLossAttributableToRedeemableNoncontrollingInterest",
                        "us-gaap:NetIncomeLossAttributableToNonredeemableNoncontrollingInterest",
                        "ifrs-full:ProfitLossAttributableToNoncontrollingInterests"})
# Kept for the market value of us_valuation.py only (`valuation_facts`); not metrics, so `sec_financial` stays as it is.
COVER_SHARES = "dei:EntityCommonStockSharesOutstanding"
BALANCE_SHARES = "us-gaap:CommonStockSharesOutstanding"
TOTAL_EQUITY = "us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
NCI_EQUITY = ("us-gaap:MinorityInterest", "us-gaap:MinorityInterestInJointVentures")
# Outside the equity on the balance sheet, so the total does not have it.
REDEEMABLE_NCI = ("us-gaap:RedeemableNoncontrollingInterestEquityCarryingAmount", "us-gaap:RedeemableNoncontrollingInterestEquityCommonCarryingAmount")
BASIC_SHARES = ("us-gaap:WeightedAverageNumberOfSharesOutstandingBasic", "us-gaap:WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
                "ifrs-full:WeightedAverageShares")
FOR_VALUATION = frozenset({COVER_SHARES, BALANCE_SHARES, TOTAL_EQUITY, *NCI_EQUITY, *REDEEMABLE_NCI, *BASIC_SHARES})
CONCEPTS = frozenset(c for concepts in METRICS.values() for c in concepts) | NCI_INCOME | FOR_VALUATION
CONCEPTS_KEY = ",".join(sorted(CONCEPTS))

# For `missing`: what a strategy on profits and multiples needs -> what to look at where a report does not have it.
ITEMS: dict[str, tuple[str, ...]] = {
    "operating_income": ("pretax_income",),
    "interest_expense": ("interest_expense_debt", "net_interest_income", "interest_paid", "interest_paid_gross"),
    "equity": ("equity_including_nci",),
    "net_income": ("net_income_including_nci", "net_income_to_common"),
    "operating_cash_flow": ("operating_cash_flow_continuing",),
    "total_assets": (),
    "shares_outstanding_cover": ("shares_outstanding_balance", "diluted_shares"),
}
MISSING_REASONS = {
    "no_numbers": "上游沒有這幾份報告的任何數字（XBRL）",
    "not_downloaded": "本機檔案是舊版，下載時還沒有收這個科目或它的替代科目；重新下載才知道",
    "industry": "金融、保險、不動產業（SIC 60–67）的損益表通常沒有這一項",
    "other_metric": "公司沒有用這個科目申報，同一份報告有 `alternative` 的科目",
    "not_tagged": "公司在這幾份報告沒有申報這個科目，也沒有替代的科目",
}
PERIODIC = re.compile(r"(10-K|10-K405|10-KT|10-Q|10-QT|20-F|40-F)")
XBRL_FOR_ALL = "2011-06-15"             # before, only the larger filers had to give numbers

# Days in a period, both ends counted. 12-, 13-, 14-, 16- and 17-week quarters, 24- to 27-week halves, 36- to 40-week
# nine months, 52- and 53-week years. Anything else (a transition period, months) is `other`.
PERIOD_DAYS = (("quarter", 80, 120), ("ytd_6m", 165, 200), ("ytd_9m", 250, 290), ("annual", 350, 380))
TRAILING = "trailing_12m"               # twelve months that are not a fiscal year: Amazon gives them in every 10-Q
CUMULATIVE = {"ytd_6m": "6M", "ytd_9m": "9M", "annual": "FY"}
RECAST_TOLERANCE = 0.005
SAME_RECAST_TOLERANCE = 0.02
IDENTITY_TOLERANCE = 0.002
REST_TOLERANCE = 0.02                   # a fourth quarter against the year less nine months
CHANCE = 100                            # see _wrong_dates
FAR_CHANCE = 5000                       # the same for a number of two to MAX_YEARS_OFF years away: many more to meet by chance
MAX_YEARS_OFF = 4                       # the table of five years in a 10-K
MIN_EPS_CHANGE = 0.1                    # less meets another year's by chance (Globalstar, 2020-02)
SPLITS = (5 / 4, 4 / 3, 3 / 2, 5 / 3, *range(2, 11), 15, 20, 25, 50, *(1 / n for n in (2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50)))
YEAR_TOLERANCE = 0.005                  # four quarters against their year
MAX_PART = 10                          # a total may be this many times the part of it filed as `Revenues`; more is a wrong scale
MIN_WHOLE = 2                           # see _whole_sales
MAX_STEP = 4                           # quarter / average quarter before it, for a derivation across two concepts
MIN_INTEREST = 0.5                     # see _is_part_of_interest
MAX_OTHER_REVENUE = 1.15               # Snap-on's financing income adds up to 9%; Diodes' sales between its segments 28%


class NoData(LookupError):
    """Nothing to answer with (HTTP 404)."""


def _now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def taipei_today() -> date:
    return _now().date()


# ---------- companies ----------
@dataclass(frozen=True)
class ScopeCompany:
    cik: int
    ticker: str
    name: str
    group: str
    note: str


@lru_cache(maxsize=1)
def scope() -> dict[int, ScopeCompany]:
    with open(SCOPE_FILE, encoding="utf-8", newline="") as handle:
        rows = [ScopeCompany(int(r["cik"]), r["ticker"], r["name"], r["group"], r["note"]) for r in csv.DictReader(handle)]
    return {r.cik: r for r in rows}


@dataclass(frozen=True)
class IndexCompany:
    symbol: str
    cik: Optional[int]                  # None: its reports are not at the SEC
    company: str
    valid_from: Optional[str]           # None: before 2019, not checked
    valid_to: Optional[str]             # the first day on which it is no longer so
    basis: str
    evidence: str


@lru_cache(maxsize=1)
def index_companies() -> tuple[IndexCompany, ...]:
    with open(INDEX_FILE, encoding="utf-8", newline="") as handle:
        return tuple(IndexCompany(r["symbol"], int(r["cik"]) if r["cik"] else None, r["company"], r["valid_from"] or None,
                                  r["valid_to"] or None, r["basis"], r["evidence"]) for r in csv.DictReader(handle))


def index_version() -> str:
    """Changes when the content of INDEX_FILE does."""
    return hashlib.sha256(repr(index_companies()).encode()).hexdigest()[:16]


@lru_cache(maxsize=1)
def companies() -> dict[int, ScopeCompany]:
    """Every company of the database: those of SCOPE_FILE, then the other ones of INDEX_FILE under their last symbol."""
    newest = {r.cik: r for r in sorted(index_companies(), key=lambda r: r.valid_to or "9999") if r.cik}
    return {**{cik: ScopeCompany(cik, r.symbol, r.company, INDEX_GROUP, "predecessor" if r.basis == "predecessor" else "")
               for cik, r in newest.items()}, **scope()}


async def resolve(company: str) -> int:
    """CIK of a CIK or ticker (`BRK.B` and `BRK-B` are the same)."""
    text = company.strip().upper().replace(".", "-")
    if re.fullmatch(r"\d{1,10}", text):
        return int(text)
    for row in scope().values():
        if row.ticker == text:
            return row.cik
    table = await sec_client.fetch_json(TICKERS_URL, cache_key="company_tickers_exchange.json", max_age_s=86400)
    try:
        cik, ticker = table["fields"].index("cik"), table["fields"].index("ticker")
        found = next((int(row[cik]) for row in table["data"] if row[ticker] == text), None)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise UpstreamFetchError(f"SEC {TICKERS_URL}: unexpected layout") from exc
    if found is None:                   # no longer listed: a former index member, when the symbol was only ever one company
        former = {row.cik for row in index_companies() if row.symbol.replace(".", "-") == text and row.basis != "predecessor"}
        found = former.pop() if len(former) == 1 else None
    if found is None:
        raise NoData(f"no company with ticker {text} is registered with the SEC (delisted ones: use the CIK)")
    return found


# ---------- parsing ----------
def parse_filings(tables: Iterable[dict]) -> list[dict]:
    """The reports in FORMS, oldest first. `tables` are upstream's column-wise lists."""
    out: dict[str, dict] = {}
    for table in tables:
        columns = ("accessionNumber", "form", "filingDate", "reportDate", "acceptanceDateTime", "items",
                   "primaryDocument", "isXBRL")
        lists = [table[c] for c in columns]
        if len({len(v) for v in lists}) != 1:
            raise ValueError("filing list columns have different lengths")
        for accession, form, filed, report, accepted, items, document, xbrl in zip(*lists):
            if not FORMS.fullmatch(form):
                continue
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
                raise ValueError(f"bad accession number {accession!r}")
            if accepted:
                moment = datetime.fromisoformat(accepted.replace("Z", "+00:00"))
                if moment.tzinfo is None:
                    raise ValueError(f"{accession}: acceptance time without a time zone")
                accepted = moment.isoformat()
            out[accession] = {"accession_number": accession, "form": form,
                              "filing_date": date.fromisoformat(filed).isoformat(),
                              "report_date": date.fromisoformat(report).isoformat() if report else None,
                              "accepted_at": accepted or None, "items": [i for i in items.split(",") if i],
                              "primary_document": document or None, "is_xbrl": bool(xbrl)}
    return sorted(out.values(), key=lambda f: (f["filing_date"], f["accepted_at"] or "", f["accession_number"]))


def parse_profile(body: dict) -> dict:
    """Addresses, phone numbers and tax numbers are not kept."""
    text = lambda key: (body.get(key) or "").strip() or None  # noqa: E731
    pairs = zip(body.get("tickers") or [], body.get("exchanges") or [])
    return {"name": body["name"], "tickers": [{"ticker": t, "exchange": e} for t, e in pairs],
            "sic": text("sic"), "sic_description": text("sicDescription"), "fiscal_year_end": text("fiscalYearEnd"),
            "state_of_incorporation": text("stateOfIncorporation"), "filer_category": text("category"),
            "former_names": [{"name": n["name"], "from": (n.get("from") or "")[:10] or None, "to": (n.get("to") or "")[:10] or None}
                             for n in body.get("formerNames") or []]}


def parse_facts(body: dict) -> dict[str, dict[str, list]]:
    """{concept: {unit: [[start or None, end, value, accession, filed, form]]}} for CONCEPTS only."""
    out: dict[str, dict[str, list]] = {}
    for taxonomy, concepts in body["facts"].items():
        for name, content in concepts.items():
            concept = f"{taxonomy}:{name}"
            if concept in CONCEPTS:
                out[concept] = {unit: [[r.get("start"), r["end"], r["val"], r["accn"], r["filed"], r["form"]] for r in rows]
                                for unit, rows in content["units"].items()}
    return out


# ---------- store ----------
def _folder(cik: int) -> Path:
    return STORE_DIR / f"{cik:010d}"


def _write(path: Path, content: Any) -> None:
    raw = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _write_new(path, gzip.compress(raw) if path.suffix == ".gz" else raw, replace=True)


def _read(path: Path) -> Any:
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def last_checked(cik: int) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(_read(_folder(cik) / "last_check.json")["checked_at"])
    except (OSError, ValueError, KeyError):
        return None


def _is_fresh(cik: int) -> bool:
    checked = last_checked(cik)
    if checked is None or (_now() - checked).total_seconds() > FRESH_S:
        return False
    return _read(_folder(cik) / "last_check.json").get("concepts") == CONCEPTS_KEY


def _obtained(cik: int) -> dict[str, dict[str, str]]:
    return _load(cik, "obtained.json")


def _store(cik: int, profile: dict, filings: list[dict], facts: dict) -> int:
    """Returns how many filings are new."""
    folder, today = _folder(cik), taipei_today().isoformat()
    try:
        old = _read(folder / "obtained.json")
    except FileNotFoundError:
        old = {"filings": {}, "facts": {}}
    now = {"filings": [f["accession_number"] for f in filings],
           "facts": sorted({row[3] for units in facts.values() for rows in units.values() for row in rows})}
    for part, known in old.items():
        if len(set(known) - set(now[part])) > max(5, len(known) * 0.01):
            raise ValueError(f"CIK {cik}: known {part} are missing upstream")
    profiles = profile_dates(cik)
    if not profiles or _read(folder / "profile" / f"{profiles[-1]}.json") != profile:
        _write(folder / "profile" / f"{today}.json", profile)
    _write(folder / "filings.json.gz", filings)
    _write(folder / "facts.json.gz", facts)
    _write(folder / "obtained.json", {part: {**dict.fromkeys(now[part], today), **old[part]} for part in now})
    _write(folder / "last_check.json", {"checked_at": _now().isoformat(timespec="seconds"), "concepts": CONCEPTS_KEY})
    return len(set(now["filings"]) - set(old["filings"]))


def profile_dates(cik: int) -> list[str]:
    return sorted(p.stem for p in (_folder(cik) / "profile").glob("????-??-??.json"))


# ---------- upstream ----------
async def download(cik: int) -> int:
    """Read one company again (2 requests, plus one per older page of its filing list not seen before)."""
    name = f"CIK{cik:010d}.json"
    try:
        body = await sec_client.fetch_json(SUBMISSIONS_URL + name)
    except SecNotFound as exc:
        raise NoData(f"the SEC has no filer with CIK {cik}") from exc
    try:
        pages = [(p["name"], p["filingCount"]) for p in body["filings"]["files"]]
        if not all(re.fullmatch(r"[\w-]+\.json", page) for page, _ in pages):
            raise ValueError("bad page name")
        older = [await sec_client.fetch_json(SUBMISSIONS_URL + page, cache_key=f"submissions/{page}-{int(count)}")
                 for page, count in pages]
        try:
            facts = parse_facts(await sec_client.fetch_json(FACTS_URL + name))
        except SecNotFound:
            facts = {}                      # a filer without XBRL reports
        filings = parse_filings([*older, body["filings"]["recent"]])
        return await asyncio.to_thread(_store, cik, parse_profile(body), filings, facts)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise UpstreamFetchError(f"SEC CIK {cik}: unexpected data: {type(exc).__name__}: {exc}") from exc


_locks: dict[int, asyncio.Lock] = {}


async def refresh(cik: int) -> None:
    async def work():
        async with _locks.setdefault(cik, asyncio.Lock()):
            if not _is_fresh(cik):
                await download(cik)

    if not _is_fresh(cik):
        await run_with_deadline(shared(work, f"CIK {cik} download", sec_client.SOURCE_NAME), TOTAL_BUDGET_S)


async def _ensure(cik: int, as_of: date) -> None:
    """The past does not change: only a question about a day after the last check needs upstream."""
    checked = last_checked(cik)
    if checked is None or (as_of >= checked.date() and not _is_fresh(cik)):
        await refresh(cik)


# ---------- filings ----------
def filing_url(cik: int, filing: dict) -> str:
    folder = f"{ARCHIVES_URL}/{cik}/{filing['accession_number'].replace('-', '')}/"
    return folder + (filing["primary_document"] or f"{filing['accession_number']}-index.htm")


def _load(cik: int, name: str) -> Any:
    path = _folder(cik) / name
    try:
        return _cached_read(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        raise NoData(f"CIK {cik} has not been downloaded (tools/sec_update.py)") from None


@lru_cache(maxsize=24)
def _cached_read(path: Path, _mtime: int) -> Any:
    return _read(path)


def stored_filings(cik: int) -> list[dict]:
    """Every stored report with its Taipei availability, oldest first."""
    obtained = _obtained(cik)["filings"]
    out = []
    for f in _load(cik, "filings.json.gz"):
        accepted = datetime.fromisoformat(f["accepted_at"]) if f["accepted_at"] else None
        available, basis = sec_available_at(accepted, date.fromisoformat(f["filing_date"]))
        out.append({**{k: f[k] for k in ("accession_number", "form", "filing_date", "report_date", "accepted_at", "items")},
                    "available_at": available.replace(tzinfo=None).isoformat(), "available_date": available.date().isoformat(),
                    "available_basis": basis, "url": filing_url(cik, f), "obtained_date": obtained[f["accession_number"]]})
    return out


# ---------- financial statements ----------
def period_type(start: Optional[date], end: date) -> str:
    if start is None:
        return "instant"
    days = (end - start).days + 1
    return next((name for name, low, high in PERIOD_DAYS if low <= days <= high), "other")


def _trailing_ends(filing: dict, values: dict) -> list[date]:
    """The days on which a 10-Q's own quarter and the same quarter a year earlier end. Twelve months up to such a day are
    no fiscal year: a fiscal year does not end with a quarter that a 10-Q reports."""
    if not filing["form"].startswith("10-Q"):
        return []
    ends = [end for metric, _, start, end in values if start and end <= filing["filing_date"]
            and metric not in NO_FISCAL_YEAR and period_type(date.fromisoformat(start), date.fromisoformat(end)) == "quarter"]
    if not ends:
        return []
    newest = date.fromisoformat(max(ends))
    return [newest, newest - timedelta(days=365)]


def calendar_period(start: Optional[date], end: date, kind: str) -> Optional[str]:
    """The calendar quarter (or year) holding the middle of the period, so that fiscal calendars can be compared.
    A balance sheet date counts as the end of a quarter."""
    if kind == "annual":
        return str((start + (end - start) / 2).year)
    if kind not in ("quarter", "instant"):
        return None
    middle = end - timedelta(days=45) if start is None else start + (end - start) / 2
    return f"{middle.year}Q{(middle.month - 1) // 3 + 1}"


def _fiscal(starts: set[date], end: date) -> tuple[Optional[str], Optional[int]]:
    """(first day of the fiscal year, fiscal quarter) of a period ending on `end`, from fiscal year starts known so far.
    A start less than a quarter before `end` is the next year's: 52/53 week years end a few days off the filed date."""
    start = max((s for s in starts if (end - s).days + 1 >= PERIOD_DAYS[0][1]), default=None)
    if start is None or (end - start).days + 1 > PERIOD_DAYS[-1][2]:
        return None, None
    return start.isoformat(), min(4, max(1, round(((end - start).days + 1) / 91.3)))


def _by_filing(facts: dict) -> dict[str, dict]:
    """accession -> {"filed", "form", "has_nci", "values": {(metric, unit, start, end): {concept: value}}}"""
    with_nci = {row[3] for c in NCI_INCOME for rows in facts.get(c, {}).values() for row in rows}
    out: dict[str, dict] = {}
    for metric, concepts in METRICS.items():
        for concept in concepts:
            for unit, rows in facts.get(concept, {}).items():
                for start, end, value, accession, filed, form in rows:
                    filing = out.setdefault(accession, {"filed": filed, "form": form, "has_nci": accession in with_nci, "values": {}})
                    filing["values"].setdefault((metric, unit, start, end), {})[concept] = value
    return out


def _mistagged_net_income(content: dict) -> Optional[str]:
    """Which of the two net incomes of a filing is something else, if one is. Some companies tag their segment profit as
    one of them, or the right number with the wrong sign: then every period that has both is far apart (over 30%) though
    the filing has no noncontrolling interests, or is the exact opposite. The one near EPS x shares is right."""
    own_metric, group_metric = "net_income", "net_income_including_nci"
    values, pairs, group_fits = content["values"], [], []
    for (metric, unit, *period), found in values.items():
        own_found = values.get((own_metric, unit, *period))
        if metric != group_metric or not own_found:
            continue
        own, group = min(own_found.values()), min(found.values())
        pairs.append((own, group))
        eps, shares = (min(values.get((m, u, *period), {}).values(), default=None)
                       for m, u in (("eps_diluted", f"{unit}/shares"), ("diluted_shares", "shares")))
        if eps and shares:
            group_fits.append(abs(group - eps * shares) <= 0.05 * abs(group) < abs(own - eps * shares))
    far = all(abs(group - own) > 0.3 * max(abs(own), abs(group)) for own, group in pairs)
    opposite = all(own and abs(group + own) <= 0.02 * abs(own) for own, group in pairs)
    if not pairs or not (opposite or far and not content["has_nci"]):
        return None
    return own_metric if group_fits and all(group_fits) else group_metric


def _is_scale_error(ratio: float) -> bool:
    return any(abs(abs(ratio) / k - 1) < 0.02 for k in (1e3, 1e6, 1e-3, 1e-6))


def _eps_suspect(key: tuple, value: float, values: dict[tuple, dict[str, float]], latest: dict[tuple, dict]) -> bool:
    """EPS about 1,000 times what net income / shares of the same report gives (Bloom Energy's 10-Q of 2025-10 has $100 for
    $0.10). Only when the share count is in line with the one known before and the EPS is not, else one of the others is wrong."""
    metric, _, start, end = key
    names = ("diluted_shares", "basic_shares") if metric == "eps_diluted" else ("basic_shares", "diluted_shares")
    one = lambda name: next((set(f.values()) for k, f in values.items() if k[0] == name and k[2:] == (start, end)), set())  # noqa: E731
    income = one("net_income") or one("net_income_including_nci")
    name = next((n for n in names if one(n)), None)
    if not name or len(income) != 1 or len(one(name)) != 1:
        return False
    (income,), (shares,) = income, one(name)
    if not income or shares <= 0 or 1 / 100 < abs(income / shares / value) < 100:
        return False

    def known(of: str) -> Optional[float]:
        rows = [r for k, r in latest.items() if k[0] == of and k[3] < end and r["value"] and not r["scale_suspect"]]
        return max(rows, key=lambda r: (r["period_end"], r["available_at"]))["value"] if rows else None

    count, eps = known(name), known(metric)
    return bool(count and eps) and 1 / 10 < shares / count < 10 and abs(value / eps) > 30


def _is_opposite(value: float, before: Optional[dict]) -> bool:
    return bool(before and value and not before["scale_suspect"] and abs(value + before["value"]) <= 0.002 * abs(value))


def _flipped_metrics(values: dict[tuple, dict[str, float]], chosen: dict[tuple, tuple[str, bool]], latest: dict[tuple, dict]) -> set[tuple]:
    """(metric, unit) for which a filing gives the exact opposite of every number known before: then its new numbers have
    the wrong sign too (PVH's 10-Qs of 2020-09 and 2020-12)."""
    opposite: dict[tuple, list[bool]] = {}
    for key, (concept, _) in chosen.items():
        if key[0] in SIGNED and latest.get(key) and not latest[key]["scale_suspect"]:
            opposite.setdefault(key[:2], []).append(_is_opposite(values[key][concept], latest[key]))
    return {of for of, found in opposite.items() if all(found)}


def _sign_suspect(key: tuple, value: float, before: Optional[dict], values: dict[tuple, dict[str, float]]) -> bool:
    """The right number with the wrong sign: lululemon's 10-Q of 2012-09 has its sales, costs and profits below zero."""
    metric, unit, start, end = key
    one = lambda name, of=unit: next(iter(values.get((name, of, start, end), {}).values()), None)  # noqa: E731
    if value < 0 and (metric in UNSIGNED or metric in FOLLOWS_REVENUE and (one("revenue") or 0) < 0):
        return True
    if metric in ("eps_basic", "eps_diluted"):      # the other way round is possible: preferred dividends can exceed a profit
        income, shares = one("net_income", unit.removesuffix("/shares")), one("diluted_shares", "shares")
        return bool(income and shares) and income < 0 < value and abs(income / shares + value) <= 0.0051 + 0.02 * value
    return metric in SIGNED and _is_opposite(value, before)


def _scale_suspect(key: tuple, value: float, before: Optional[dict], values: dict[tuple, dict[str, float]], latest: dict[tuple, dict]) -> bool:
    """About 1,000 or 1,000,000 times the version before it, or share counts or EPS that far from the net income of the
    report. Numbers stay as filed: which of two versions is wrong is not always knowable."""
    metric, _, start, end = key
    if metric in ("eps_basic", "eps_diluted") and abs(value) >= 1 and _eps_suspect(key, value, values, latest):
        return True
    if metric == "diluted_shares" and value:
        income = next((found for name in ("net_income", "net_income_including_nci")      # some only tag the group's
                       if (found := [v for k, f in values.items() if k[0] == name and k[2:] == (start, end) for v in f.values()])), [])
        eps = [v for k, f in values.items() if k[0] == "eps_diluted" and k[2:] == (start, end) for v in f.values()]
        if len(set(income)) == len(set(eps)) == 1 and abs(eps[0]) >= 0.02 and income[0]:
            return not 1 / 100 < abs(income[0] / eps[0] / value) < 100 and not _eps_suspect(("eps_diluted", key[1], start, end), eps[0], values, latest)
    return bool(before and before["value"] and value and not before["scale_suspect"]
                and _is_scale_error(value / before["value"]))


def _is_part_of_interest(key: tuple, value: float, values: dict[tuple, dict[str, float]]) -> bool:
    """Less than half of what the same report has left after the interest income: only a part of the interest (Norwegian Cruise
    Line, 2026-11: 6 of 171 million)."""
    net = min(values.get(("net_interest_income", *key[1:]), {}).values(), default=0)
    return key[0] == "interest_expense" and 0 <= value < -MIN_INTEREST * net


def _identity_holds(revenue: float, cost: float, gross_profit: float) -> bool:
    return abs(revenue - cost - gross_profit) <= IDENTITY_TOLERANCE * abs(revenue)


def _choose(values: dict[tuple, dict[str, float]]) -> dict[tuple, tuple[str, bool]]:
    """(metric, unit, start, end) -> (concept, whether it is the concept of the filing's own latest period).

    Companies also put subtotals, eliminations and wrongly scaled numbers under these concepts, so the order of METRICS
    is not enough: the first choice gives way to a concept for which revenue - cost = gross profit holds, unless it is
    `Revenues` and a little larger (a total with, say, financing income that is not in the gross profit). A cost for which that does not hold is a part of the cost: left out."""
    chosen: dict[tuple, str] = {}
    newest: dict[tuple, tuple[str, str]] = {}
    whole = _whole_sales(values)
    for key, found in values.items():
        metric, unit, start, end = key
        # A zero gives way to a number: Eaton's 10-Ks for 2013-2016 tag its parent company's `Revenues` of 0 next to the sales
        best = next((c for c in METRICS[metric] if found.get(c)), None) or next(c for c in METRICS[metric] if c in found)
        gross = min(values.get(("gross_profit", unit, start, end), {}).values(), default=None)
        if gross is not None and metric in ("revenue", "cost_of_revenue"):
            revenues = values.get(("revenue", unit, start, end), {}).values()
            costs = values.get(("cost_of_revenue", unit, start, end), {}).values()
            if metric == "revenue":
                fits = [c for c in METRICS[metric] if c in found and any(_identity_holds(found[c], x, gross) for x in costs)]
                if fits and best not in fits and (
                        best != "us-gaap:Revenues" or not found[fits[0]] <= found[best] <= MAX_OTHER_REVENUE * found[fits[0]]):
                    best = fits[0]
            elif revenues:
                fits = [c for c in METRICS[metric] if c in found and any(_identity_holds(x, found[c], gross) for x in revenues)]
                if not fits:
                    continue
                best = fits[0]
        if metric == "revenue" and best == "us-gaap:Revenues" and gross is None:
            best = whole if whole in found else best
        chosen[key] = best
        if end > newest.get((metric, unit), ("", ""))[0]:
            newest[metric, unit] = (end, best)
    return {key: (concept, newest[key[0], key[1]][1] == concept) for key, concept in chosen.items()}


def _whole_sales(values: dict[tuple, dict[str, float]]) -> Optional[str]:
    """The concept of the sales in a filing that tags a part of them as `Revenues` (Teledyne's 10-K for 2013), else None.
    That holds for every period of the filing. In a single one `Revenues` is the smaller total after a loss on investments or
    hedges (Markel, 2020-04; below zero for Northern Oil, 2022-05), in Murphy Oil's 10-Qs for 2022 in two: sales to customers
    must be MIN_WHOLE times as much. A third concept with the number of `Revenues` confirms it (AST SpaceMobile, 2025-03)."""
    pairs = [found for (metric, _, start, _), found in values.items() if metric == "revenue" and start and found.get("us-gaap:Revenues")]
    for concept in METRICS["revenue"][1:]:
        both = [found[concept] / found["us-gaap:Revenues"] for found in pairs if concept in found]
        confirmed = any(1 / MAX_OTHER_REVENUE <= found[c] / found["us-gaap:Revenues"] <= MAX_OTHER_REVENUE
                        for found in pairs if concept in found for c in found if c not in (concept, "us-gaap:Revenues"))
        if both and not confirmed and MAX_PART > min(both) > (MIN_WHOLE if "Contract" in concept else MAX_OTHER_REVENUE) and max(both) < MAX_PART:
            return concept
    return None


def _last_digit(value: float) -> int:
    """5_100_000 -> 100_000: what the last digit of a number counts."""
    digits = f"{abs(value):.0f}"
    return 10 ** (len(digits) - len(digits.rstrip("0"))) if value else 1


def _is_changed(value: float, known: Optional[float]) -> bool:
    """False too for the known number with fewer digits (DXP: -5.112, later -5.1 million)."""
    return known is not None and value != known and (not value or abs(value - known) >= min(_last_digit(value), 10**6))


def _wrong_dates(values: dict[tuple, dict[str, float]], chosen: dict[tuple, tuple[str, bool]], latest: dict[tuple, dict],
                 annual_report: bool) -> set[tuple]:
    """The numbers of a filing that belong to another period: the whole year filed under its last quarter (Oracle's 10-Ks for
    2019-2022), a column filed as that of the year before (AT&T's quarters for 2019, Qualys's year 2016), or as that of the
    year after (Amazon's 10-K for 2012 has both; then a first number that is last year's is wrong too).
    A restated number may meet that of another year by chance (Intel, 2018; International Flavors, 2026): about one in as
    many as the steps it moved, a step being the last digit of that metric (Ford gives its research in 100 millions). The steps
    of all such numbers of a filing, multiplied, must reach CHANCE. Those that move together count once: net income with and
    without minorities, a quarter and the year to date (XPLR Infrastructure, 2015). The number may also be from two to four
    years away, in the table of five years (Universal Display, 2020-02; Onto, 2023-02): FAR_CHANCE."""
    given = {key: values[key][concept] for key, (concept, _) in chosen.items() if key[2] and key[0] in FLOWS | NOT_ADDITIVE}
    kinds = {key: period_type(date.fromisoformat(key[2]), date.fromisoformat(key[3])) for key in given}
    known: dict[tuple, list[tuple[date, float, Optional[tuple]]]] = {}
    for key, value in given.items():
        known.setdefault((*key[:2], kinds[key]), []).append((date.fromisoformat(key[3]), value, key))
    for key, row in latest.items():
        if key[2] and (kind := (*key[:2], row["period_type"])) in known:
            known[kind].append((date.fromisoformat(key[3]), row["value"], None))

    def moved(key: tuple) -> float:
        before = latest[key]["value"] if key in latest else given[key]
        return abs(given[key] - before) / max(abs(before), 1)

    def of_year(key: tuple, years: int) -> bool:
        """Not when the filing moves the other period to this number too, and by more: that one is wrong (Joint, 2025-08)."""
        end = date.fromisoformat(key[3])
        return any(v == given[key] and _years_apart(end, last) == years and not (other and moved(other) > moved(key) > 0)
                   for last, v, other in known[(*key[:2], kinds[key])])

    def step_of(item: tuple, kind: str) -> int:
        here = min(_last_digit(v) for key, v in given.items() if key[:2] == item and v)
        return min(here, max(10**6, min(_last_digit(v) for _, v, _ in known[(*item, kind)] if v)))    # a filing in millions with 90 and 90

    def proven(keys: set[tuple], chance: int = CHANCE) -> bool:
        steps: dict[tuple, float] = {}
        for key in keys:
            cell = (key[0].removesuffix("_including_nci"), key[3])
            steps[cell] = max(steps.get(cell, 1), abs(given[key] - latest[key]["value"]) / step_of(key[:2], kinds[key]))
        return math.prod(steps.values()) >= chance

    flows = [key for key, value in given.items() if key[0] in FLOWS and value]
    changed = [key for key in flows if key in latest and _is_changed(given[key], latest[key]["value"])]
    # GameStop's fourth quarter of 2024 did earn as much as the year: only what is never below zero can tell, and only when
    # the company had some before that quarter. Insmed's first product came in the last quarter of 2018, VICI began in it.
    sold = set(flows) | {key for key, row in latest.items() if key[2] and row["value"]}
    out = {key for key in flows if kinds[key] == "quarter" and key[0] in NOT_NEGATIVE and any(
        kinds[year] == "annual" and year[:2] == key[:2] and year[3] == key[3] and given[key] == given[year]
        and any(k[:2] == key[:2] and year[2] <= k[2] and k[3] < key[3] for k in sold) for year in flows)}
    next_year = {key for key in changed if of_year(key, 1)}
    if not proven(next_year):
        next_year = set()
    last_year: set[tuple] = set()
    if annual_report:
        found = {key for key in changed if of_year(key, -1)}
        for item in {key[:2] for key in found}:
            same = {key for key in found if key[:2] == item}
            if len({given[key] for key in same}) >= 2 and proven(same):
                last_year |= {key for key in flows if key[:2] == item and (key in found or key not in latest and of_year(key, -1))}
    shifts = [(next_year, 1), (last_year, -1)]
    for years in (n * sign for n in range(2, MAX_YEARS_OFF + 1) for sign in (1, -1)):
        found = {key for key in changed if of_year(key, years)}
        shifts.append((found if proven(found, FAR_CHANCE) else set(), years))
    for wrong, years in shifts:
        columns = {key[2:] for key in wrong}
        out |= wrong | {key for key in given if key[0] in NOT_ADDITIVE and key[2:] in columns and of_year(key, years)}
    return out


def _years_apart(end: date, other: date) -> int:
    """4 for a period that ends four years later, 0 when it is no whole number of years."""
    years = round((other - end).days / 365.25)
    return years if abs((other - end).days - 365.25 * years) <= 10 else 0


def _same_eps(value: float, other: float, tolerance: float = 0.0) -> bool:
    """Whether two earnings per share are the same up to a split and rounding."""
    return any(abs(value * split - other) <= 0.01 * split + 0.005 + tolerance * abs(other) for split in (1, *SPLITS))


def _wrong_eps(values: dict[tuple, dict[str, float]], chosen: dict[tuple, tuple[str, bool]], latest: dict[tuple, dict]) -> set[tuple]:
    """Changed earnings per share that are those of another year, where they are net income / shares, and are not so for
    their own period, while the known ones are (Mercury Systems, 2020-08). They have too few digits to tell by the number
    alone. A restated net income, a split, or a new way to count (Cogent Biosciences, 2025-02) may lead to the same number."""
    given = {key: values[key][concept] for key, (concept, _) in chosen.items() if key[2]}
    now = {key: row["value"] for key, row in latest.items() if key[2]} | given

    def income_per_share(key: tuple) -> Optional[float]:
        income, shares = now.get(("net_income", key[1].removesuffix("/shares"), *key[2:])), now.get(("diluted_shares", "shares", *key[2:]))
        return income / shares if income and shares else None

    out = set()
    for key, value in given.items():
        before = key[0] in ("eps_basic", "eps_diluted") and key in latest and latest[key]["value"]
        if not before or not value or abs(value - before) < MIN_EPS_CHANGE or _same_eps(value, before):
            continue
        own = income_per_share(key)
        if own is None or abs(before - own) > 0.01 + 0.05 * abs(own) or abs(value - own) <= 0.02 + 0.15 * abs(own):
            continue
        end, length = date.fromisoformat(key[3]), date.fromisoformat(key[3]) - date.fromisoformat(key[2])
        for other, v in now.items():
            if other[:2] == key[:2] and v == value and 0 < abs(_years_apart(end, last := date.fromisoformat(other[3]))) <= MAX_YEARS_OFF \
                    and abs((last - date.fromisoformat(other[2]) - length).days) <= 10 and (its := income_per_share(other)) and _same_eps(value, its, 0.01):
                out.add(key)
                break
    return out


def _per_share_of(wrong: set[tuple], values: dict[tuple, dict[str, float]]) -> set[tuple]:
    """What a filing gives per share, and the shares, for the periods whose net income is `wrong`."""
    columns = {key[2:] for key in wrong if key[0] == "net_income"}
    return {key for key in values if key[0] in NOT_ADDITIVE and key[2:] in columns}


def _breaks_year(values: dict[tuple, dict[str, float]], chosen: dict[tuple, tuple[str, bool]], latest: dict[tuple, dict]) -> set[tuple]:
    """The quarters of an annual report that replace known ones which add up to their year, when the new ones do not add up
    to the year it gives with them: numbers of another period again, where that period is not in the filing (Stanley Black &
    Decker, 2017-02). Three or more, or the last one when it is what the next year has left for its own last quarter; else
    it may be a restatement that later filings repeat. Without the year a new definition may have changed both (Zimmer
    Biomet, 2016-02)."""
    given = {key: values[key][concept] for key, (concept, _) in chosen.items() if key[2] and key[0] in FLOWS}
    known = {key: row["value"] for key, row in latest.items() if key[2] and key[0] in FLOWS}
    kinds = {key: period_type(date.fromisoformat(key[2]), date.fromisoformat(key[3])) for key in given}
    kinds |= {key: latest[key]["period_type"] for key in known}     # four quarters up to a 10-Q are no year (Seneca, 2018-06)
    changed = {key for key, value in given.items() if kinds[key] == "quarter" and _is_changed(value, known.get(key))
               and latest[key]["concept"] == chosen[key][0]}
    out = set()
    for year in {k for k in given if kinds[k] == "annual" and any(k[:2] == c[:2] and k[2] <= c[2] and c[3] <= k[3] for c in changed)}:
        total = given[year]
        quarters = [k for k in known if k[:2] == year[:2] and kinds[k] == "quarter" and year[2] <= k[2] and k[3] <= year[3]]
        was, now = sum(known[k] for k in quarters), sum(given.get(k, known[k]) for k in quarters)
        if len(quarters) != 4 or not abs(was - total) <= YEAR_TOLERANCE * abs(total) < abs(now - total):
            continue
        wrong = changed & set(quarters)
        if len(wrong) >= 3:
            out |= wrong
            continue
        following = (date.fromisoformat(year[3]) + timedelta(days=1)).isoformat()
        left = [given[k] - known[n] for k in given if k[:3] == (*year[:2], following) and kinds[k] == "annual"
                for n in known if n[:3] == k[:3] and kinds[n] == "ytd_9m"]
        out |= {k for k in wrong if k[3] == year[3] and any(abs(given[k] - v) <= REST_TOLERANCE * abs(v) for v in left)}
    return out


def build_versions(facts: dict, filings: list[dict]) -> list[dict]:
    """Every number as first reported and every later different value, in the order they became public.

    One filing gives one value per metric and period (`_choose`); other concepts that differ are in `alternatives`.
    A quarter that was not reported on its own is the difference of two cumulative values that share a concept
    (`is_derived`), public when the later of the two was. Two concepts count as one when a filing gives the
    earlier periods it repeats under the later concept, with the very numbers known under the other one (`_renamed`)."""
    known = {f["accession_number"]: f for f in filings}
    batches = []
    for accession, content in _by_filing(facts).items():
        filing = known.get(accession)
        if filing:                          # else a form outside FORMS: proxy statements give the same numbers in millions
            values = content["values"]
            wrong = _mistagged_net_income(content)
            if wrong:
                values = {k: v for k, v in values.items() if k[0] != wrong}
            batches.append((filing["available_at"], accession, filing, values))
    batches.sort(key=lambda b: b[:2])

    latest: dict[tuple, dict] = {}          # (metric, unit, start, end) -> newest version
    steps: dict[tuple, dict] = {}           # (metric, unit, start) -> {end: newest reported value from the same start}
    reported_quarters: set[tuple] = set()   # (metric, unit, end)
    used: dict[tuple, set[str]] = {}        # (accession, key) -> the concepts under which the filing gives that value
    renamed: dict[tuple, tuple[str, bool]] = {}     # see _renamed
    recasts: dict[tuple, float] = {}        # (accession, metric, unit) -> new / old value of the most restated period
    year_starts: set[date] = set()
    out: list[dict] = []

    trailing: list[date] = []               # see _trailing_ends, of the filing at hand

    def kind_of(first: Optional[date], last: date) -> str:
        kind = period_type(first, last)
        return TRAILING if kind == "annual" and any(abs((last - end).days) <= 10 for end in trailing) else kind

    def add(key: tuple, filing: dict, accession: str, value: float, concept: str, **extra: Any) -> bool:
        """True when this is new or different."""
        previous = latest.get(key)
        if previous and previous["value"] == value:
            return False
        metric, unit, start, end = key
        first, last = start and date.fromisoformat(start), date.fromisoformat(end)
        kind = kind_of(first, last)
        fiscal_start, fiscal_quarter = _fiscal(year_starts, last)
        change = "first" if previous is None else "revised" if previous["concept"] == concept else "concept_changed"
        if previous and previous["is_derived"] != extra.get("is_derived", False):
            change = "derivation_changed"
        row = {"metric": metric, "period_type": kind, "period_start": start, "period_end": end,
               "calendar_period": calendar_period(first, last, kind), "fiscal_year_start": fiscal_start,
               "fiscal_quarter": fiscal_quarter if kind in ("quarter", "instant") else None,
               "value": value, "unit": unit, "concept": concept, "alternatives": None, "is_derived": False,
               "derivation": None, "derived_from_accession": None, "scale_suspect": False,
               "change_type": change, "previous_value": previous and previous["value"], "accession_number": accession,
               "form": filing["form"], "filing_date": filing["filing_date"], "available_at": filing["available_at"],
               "available_date": filing["available_date"], "available_basis": filing["available_basis"], **extra}
        latest[key] = row
        out.append(row)
        if not row["is_derived"] and start:
            if kind == "quarter":
                reported_quarters.add((metric, unit, end))
            if kind == "quarter" or kind in CUMULATIVE:
                steps.setdefault((metric, unit, start), {})[end] = row
        return True

    for _, accession, filing, values in batches:
        trailing = _trailing_ends(filing, values)
        ends = [end for metric, _, start, end in values if start and end <= filing["filing_date"] and metric not in NO_FISCAL_YEAR]
        for metric, _, start, end in values:
            if start and metric not in NO_FISCAL_YEAR:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
                kind = kind_of(first, last)
                if kind == "annual" and filing["form"].startswith("10-Q"):
                    continue                # may be the year of a company it bought (Emerson, 2023-08)
                if kind in CUMULATIVE:
                    year_starts.add(first)
                if kind == "annual":
                    year_starts.add(last + timedelta(days=1))
        if ends and filing["form"].startswith("10-K"):      # also a report on less than a year: 10-KT, or after a bankruptcy
            following = date.fromisoformat(max(ends)) + timedelta(days=1)
            if not any(abs((following - known).days) <= 10 for known in year_starts):
                year_starts.add(following)
        changed = []
        chosen = _choose(values)
        wrong = _wrong_dates(values, chosen, latest, filing["form"].startswith("10-K"))
        chosen = {key: v for key, v in chosen.items() if key not in wrong}
        wrong = _wrong_eps(values, chosen, latest)
        chosen = {key: v for key, v in chosen.items() if key not in wrong}
        if filing["form"] == "10-K":        # a later 10-Q may restate one quarter before the year is filed again, a 10-K/A all
            wrong = _breaks_year(values, chosen, latest)
            wrong |= _per_share_of(wrong, values)
            chosen = {key: v for key, v in chosen.items() if key not in wrong}
        flipped = _flipped_metrics(values, chosen, latest)
        for key in sorted(chosen, key=lambda k: (k[0], k[1], k[3], k[2] or "")):
            metric, unit, start, end = key
            concept, is_main = chosen[key]
            value = values[key][concept]
            used[accession, key] = {c for c, v in values[key].items() if v == value}
            others = {c: v for c, v in values[key].items() if v != value} or None
            before = latest.get(key)
            _renamed(renamed, accession, key, value, before, used)
            if end > filing["filing_date"]:
                continue                    # a mistyped year
            if before and not before["is_derived"] and before["concept"] != concept and not is_main:
                continue                    # a side number of this filing does not replace the known one
            suspect = _scale_suspect(key, value, before, values, latest) or key[:2] in flipped or _sign_suspect(key, value, before, values) \
                or _is_part_of_interest(key, value, values)
            if add(key, filing, accession, value, concept, alternatives=others, scale_suspect=suspect):
                if not before or before["is_derived"]:
                    changed.append((key, True))
                    continue
                changed.append((key, False))
                if not suspect and not before["scale_suspect"] and before["value"]:
                    ratio, item = value / before["value"], (accession, metric, unit)
                    if abs(ratio - 1) > abs(recasts.get(item, 1) - 1):
                        recasts[item] = ratio
        for key, is_first in changed:
            derived = _derive(key, steps, reported_quarters, used, renamed)
            if derived and (derived[3]["accession_number"] == accession or is_first and _same_basis(
                    *(recasts.get((a, *key[:2]), 1.0) for a in (accession, derived[3]["accession_number"])))):
                target, value, name, earlier = derived
                add(target, filing, accession, value, latest[key]["concept"], is_derived=True, derivation=name,
                    derived_from_accession=earlier["accession_number"])
    return out


def _same_basis(later: float, earlier: float) -> bool:
    """Whether two filings of a year can be subtracted, from how much each restated the year before. A business now
    reported as discontinued or a new accounting standard changes both by about the same, or only the later one."""
    if abs(later - 1) <= RECAST_TOLERANCE and abs(earlier - 1) <= RECAST_TOLERANCE:
        return True
    restated = min(abs(later - 1), abs(earlier - 1)) > RECAST_TOLERANCE
    return restated and abs(later - earlier) <= SAME_RECAST_TOLERANCE


def _renamed(renamed: dict[tuple, tuple[str, bool]], accession: str, key: tuple, value: float, before: Optional[dict],
             used: dict[tuple, set[str]]) -> None:
    """Notes in `renamed` (metric, unit, earlier concept, later concept) -> (filing, whether it repeats the numbers of the
    earlier periods unchanged). The newest filing that repeats any counts, and one different number in it is enough for False."""
    if before is None or before["is_derived"] or not key[2] or not value:
        return
    for old in used[before["accession_number"], key]:
        for new in used[accession, key]:
            pair = (*key[:2], old, new)
            told, same = renamed.get(pair, ("", True))
            renamed[pair] = (accession, (same or told != accession) and before["value"] == value)


def _derive(key: tuple, steps: dict[tuple, dict], reported_quarters: set[tuple], used: dict[tuple, set[str]],
            renamed: dict[tuple, tuple[str, bool]]) -> Optional[tuple]:
    """(key, value, derivation, the value subtracted) of the quarter that ends the cumulative period `key`."""
    metric, unit, start, end = key
    values = steps.get((metric, unit, start), {})
    before = max((e for e in values if e < end), default=None)
    if metric in NOT_ADDITIVE or before is None or end not in values or (metric, unit, end) in reported_quarters:
        return None
    earlier, later = values[before], values[end]
    first = date.fromisoformat(before) + timedelta(days=1)
    concepts = used[earlier["accession_number"], (metric, unit, start, before)]
    now = used[later["accession_number"], key]
    if (period_type(first, date.fromisoformat(end)) != "quarter"
            or not concepts & now and not any(renamed.get((metric, unit, a, b), ("", False))[1] for a in concepts for b in now)
            or earlier["scale_suspect"] or later["scale_suspect"]):
        return None
    if metric in NOT_NEGATIVE and later["value"] < earlier["value"]:
        return None                         # the two cannot be on the same basis
    if not concepts & now:
        # A company may also file a part of the total under the new concept (Palo Alto Networks, 2022-02)
        usual = earlier["value"] / ((date.fromisoformat(before) - date.fromisoformat(start)).days / 91)
        if not usual / MAX_STEP < later["value"] - earlier["value"] < usual * MAX_STEP:
            return None
    name = f"{CUMULATIVE[later['period_type']]} - {CUMULATIVE.get(earlier['period_type'], '3M')}"
    return (metric, unit, first.isoformat(), end), later["value"] - earlier["value"], name, earlier


def versions(cik: int) -> tuple[dict, ...]:
    folder = _folder(cik)
    try:
        stamp = tuple((folder / n).stat().st_mtime_ns for n in ("facts.json.gz", "filings.json.gz", "obtained.json"))
    except FileNotFoundError:
        raise NoData(f"CIK {cik} has not been downloaded (tools/sec_update.py)") from None
    return _versions(folder, cik, stamp)


@lru_cache(maxsize=8)
def _versions(folder: Path, cik: int, _stamp: tuple) -> tuple[dict, ...]:
    obtained = _obtained(cik)["facts"]
    return tuple({**r, "obtained_date": obtained[r["accession_number"]]}
                 for r in build_versions(_load(cik, "facts.json.gz"), stored_filings(cik)))


def valuation_facts(cik: int) -> list[dict]:
    """What us_valuation.py needs and `versions` does not have, one row per filing, metric and date:
    cover_shares     the exact number of shares on the cover page (`period_end`: the day of the count). Upstream has no value when
                     the cover gives each class on its own: then the sum of the classes from sec_cover_pages.py, if it was read.
                     `classes` is how many there are, None for a number of upstream.
    balance_shares   the number of shares outstanding on the balance sheet
    basic_shares     the average without options and convertible bonds, all classes: the yardstick for the two counts. Filed in
                     thousands or millions by mistake, it is put right when net income / EPS of the same filing shows it
    equity_from_total   the parent's part of the equity where a filing only tags the total: the total less the noncontrolling
                     interests of the same day, or the total when the filing has no noncontrolling interests at all, or only
                     redeemable ones, which are not part of the equity
    For an annual report without numbers upstream also the metrics that sec_statement_pages.py read from its pages."""
    from . import sec_cover_pages, sec_statement_pages

    facts, filings = _load(cik, "facts.json.gz"), {f["accession_number"]: f for f in stored_filings(cik)}
    with_nci = {row[3] for c in (*NCI_INCOME, *NCI_EQUITY) for rows in facts.get(c, {}).values() for row in rows}
    values: dict[str, dict[tuple, float]] = {}
    for name, unit, concepts in (("cover_shares", "shares", (COVER_SHARES,)), ("balance_shares", "shares", (BALANCE_SHARES,)),
                                 ("basic_shares", "shares", BASIC_SHARES), ("total", "USD", (TOTAL_EQUITY,)), ("nci", "USD", NCI_EQUITY), ("redeemable", "USD", REDEEMABLE_NCI),
                                 ("parent", "USD", ("us-gaap:StockholdersEquity",))):
        found = values.setdefault(name, {})
        for concept in concepts:
            for start, end, value, accession, _, _ in facts.get(concept, {}).get(unit, []):
                found.setdefault((accession, start, end), value)
    incomes, eps = ({(a, s, e): v for c in METRICS[m] for s, e, v, a, _, _ in facts.get(c, {}).get(u, [])}
                    for m, u in (("net_income", "USD"), ("eps_basic", "USD/shares")))
    for key, value in values["basic_shares"].items():
        if value and incomes.get(key) and abs(eps.get(key, 0)) >= 0.02:
            times = incomes[key] / eps[key] / value
            values["basic_shares"][key] = value * next((k for k in (1e3, 1e6) if abs(times / k - 1) < 0.25), 1)
    values["equity_from_total"] = {}
    for key, total in values.pop("total").items():
        if key not in values["parent"] and (key in values["nci"] or key in values["redeemable"] or key[0] not in with_nci):
            values["equity_from_total"][key] = total - values["nci"].get(key, 0)
    del values["parent"], values["nci"], values["redeemable"]
    classes = {}
    for accession, page in sec_cover_pages.stored(cik).items():
        if page["counts"]:
            values["cover_shares"] = {k: v for k, v in values["cover_shares"].items() if k[0] != accession}
            values["cover_shares"][accession, None, page["date"]] = sum(page["counts"])
            classes[accession] = len(page["counts"])
    rows = [(name, "USD" if name == "equity_from_total" else "shares", start, end, value, accession)
            for name, found in values.items() for (accession, start, end), value in found.items()]
    rows += [(r["metric"], r["unit"], r["start"], r["end"], r["value"], accession)
             for accession, found in sec_statement_pages.stored(cik).items() for r in found]
    return [{"metric": name, "unit": unit, "period_start": start, "period_end": end,
             "period_type": period_type(start and date.fromisoformat(start), date.fromisoformat(end)), "value": value,
             "accession_number": accession, "scale_suspect": False, "previous_value": None, "is_derived": False,
             "classes": classes.get(accession) if name == "cover_shares" else None,
             **{k: filings[accession][k] for k in ("form", "filing_date", "available_at", "available_date")}}
            for name, unit, start, end, value, accession in rows if accession in filings]


def missing(cik: int, until: str) -> list[dict]:
    """Which ITEMS the periodic reports do not have, and why: one row per item for each run of reports in a row. Amendments
    are left out, as they often repeat only a part; so are reports from before the company's first one with numbers.
    Numbers obtained after the day `until` count as not there yet."""
    given: dict[str, set[str]] = {}
    for metric in {m for item, others in ITEMS.items() for m in (item, *others)}:
        for concept in METRICS[metric]:
            for rows in _load(cik, "facts.json.gz").get(concept, {}).values():
                for row in rows:
                    given.setdefault(row[3], set()).add(metric)
    obtained, known = _obtained(cik)["facts"], set(_load(cik, "last_check.json").get("concepts", "").split(","))
    reports = [f for f in stored_filings(cik) if PERIODIC.fullmatch(f["form"]) and f["obtained_date"] <= until]
    has_numbers = {f["accession_number"] for f in reports if obtained.get(f["accession_number"], "9") <= until}
    first = min((f["filing_date"] for f in reports if f["accession_number"] in has_numbers), default=XBRL_FOR_ALL)
    sic = _profile(cik, profile_dates(cik)[-1]).get("sic") or ""
    out = []
    for item, others in ITEMS.items():
        run = None
        for f in (f for f in reports if f["filing_date"] >= first):
            found = given.get(f["accession_number"], set())
            if f["accession_number"] not in has_numbers:
                reason, other = "no_numbers", None
            elif item in found:
                run = None
                continue
            else:
                other = next((m for m in others if m in found), None)
                unknown = any(not known.issuperset(METRICS[m]) for m in (item, *(() if other else others)))
                reason = ("not_downloaded" if unknown else
                          "industry" if item == "operating_income" and "60" <= sic[:2] <= "67" else
                          "other_metric" if other else "not_tagged")
            if run and (run["reason"], run["alternative"]) == (reason, other):
                run |= {"last_filing_date": f["filing_date"], "last_accession_number": f["accession_number"], "report_count": run["report_count"] + 1}
                continue
            run = {"metric": item, "reason": reason, "alternative": other, "first_filing_date": f["filing_date"], "last_filing_date": f["filing_date"],
                   "first_accession_number": f["accession_number"], "last_accession_number": f["accession_number"], "report_count": 1}
            out.append(run)
    return out


# ---------- queries ----------
def _profile(cik: int, day: str) -> dict:
    """The stored profile. SEC joins two filer categories with an HTML line break: cleaned here, so files stored earlier too."""
    profile = _read(_folder(cik) / "profile" / f"{day}.json")
    return {**profile, "filer_category": re.sub(r"\s*<br\s*/?>\s*", "; ", profile.get("filer_category") or "") or None}


def _company(cik: int) -> dict:
    days = profile_dates(cik)
    if not days:
        raise NoData(f"CIK {cik} has not been downloaded (tools/sec_update.py)")
    row = companies().get(cik)
    return {"cik": cik, **_profile(cik, days[-1]), "profile_obtained_date": days[-1],
            "scope_group": row and row.group, "source": SOURCE}


async def get_filings(company: str, as_of: date, forms: Optional[list[str]] = None, item: Optional[str] = None,
                      limit: int = 50) -> dict:
    cik = await resolve(company)
    await _ensure(cik, as_of)
    rows = [f for f in stored_filings(cik) if f["available_date"] <= as_of.isoformat()
            and (not forms or f["form"] in forms) and (not item or item in f["items"])]
    rows.sort(key=lambda f: f["available_at"], reverse=True)
    return {"company": _company(cik), "as_of": as_of, "total": len(rows), "count": len(rows[:limit]), "items": rows[:limit]}


async def get_financials(company: str, as_of: date, metrics: Optional[list[str]] = None,
                         period_types: Optional[list[str]] = None, start: Optional[date] = None) -> dict:
    """For each metric and period the newest version public on `as_of`, newest period first."""
    cik = await resolve(company)
    await _ensure(cik, as_of)
    known: dict[tuple, dict] = {}
    for row in versions(cik):
        if (row["available_date"] <= as_of.isoformat() and (not metrics or row["metric"] in metrics)
                and (not period_types or row["period_type"] in period_types)
                and (not start or row["period_end"] >= start.isoformat())):
            known[row["metric"], row["unit"], row["period_start"], row["period_end"]] = row
    items = sorted(known.values(), key=lambda r: (r["period_end"], r["period_start"] or ""), reverse=True)
    if not items:
        raise NoData(f"no matching financial data of {company} was public on {as_of.isoformat()}")
    return {"company": _company(cik), "as_of": as_of, "count": len(items), "items": items}


def _update_days(cik: int) -> set[str]:
    return {day for part in _obtained(cik).values() for day in part.values()} | set(profile_dates(cik))


def list_updates() -> dict:
    """Every (company of `companies`, day on which something new was obtained). Never reads upstream."""
    updates, absent = [], []
    for cik, row in companies().items():
        try:
            days = _update_days(cik)
        except NoData:
            absent.append(row.ticker)
            continue
        updates += [{"cik": cik, "obtained_date": day} for day in sorted(days)]
    return {"count": len(updates), "updates": updates, "companies_in_scope": len(companies()), "not_downloaded": absent}


def get_update(cik: int, obtained_date: date, kind: str) -> dict:
    """What one update added: `profile` (0 or 1 item), `filings` or `financials`. Never reads upstream."""
    day = obtained_date.isoformat()
    if day not in _update_days(cik):
        raise NoData(f"nothing was obtained for CIK {cik} on {day}")
    if kind == "profile":
        row = companies().get(cik)
        items = [{**_profile(cik, day), "scope_ticker": row and row.ticker,
                  "scope_group": row and row.group}] if day in profile_dates(cik) else []
    else:
        items = [r for r in (stored_filings(cik) if kind == "filings" else versions(cik)) if r["obtained_date"] == day]
    return {"cik": cik, "obtained_date": day, "count": len(items), "items": items, "source": SOURCE,
            **({"missing": missing(cik, day)} if kind == "financials" else {})}


def list_index_companies(version: Optional[str] = None) -> dict:
    """The rows of INDEX_FILE; `version`: fail unless it is the present one. `first_filing_date` / `last_filing_date`: of the stored periodic reports with numbers."""
    if version not in (None, index_version()):
        raise NoData(f"version {version} is not the present one, {index_version()}")
    items = []
    for row in index_companies():
        dates: list[str] = []
        if row.cik:
            try:
                has = _obtained(row.cik)["facts"]
                dates = [f["filing_date"] for f in _load(row.cik, "filings.json.gz") if f["accession_number"] in has and PERIODIC.fullmatch(f["form"])]
            except NoData:
                pass
        items.append({**asdict(row), "first_filing_date": min(dates, default=None), "last_filing_date": max(dates, default=None)})
    return {"version": index_version(), "count": len(items), "items": items, "source": SOURCE}
