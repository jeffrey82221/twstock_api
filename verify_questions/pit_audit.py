"""前視偏誤（Point-in-Time）稽核：README §13、指令 9。

每張 pop 表在 PIT_REGISTRY 登記三個時間：
  * event  （事件時間）：資料代表的期間或發生日，例：季末日、營收月的月底、交易日、除息基準日
  * known  （公告時間）：市場最早取得這筆資料的時點，例：公告期限、公告日、交易日收盤後
  * as_of  （查詢時點）：本系統回答「as_of 當天看得到什麼」的那一欄；沒有 as_of 的表是「事件鍵」表，
             查詢端必須自己套 known 規則
另外每張表的列都是 seed insert 當下凍結的快照，第一次抓取的時間就是「記錄時間」（record time）。

檢查：
  K1 不早於公告：known > as_of 的列數（看得到還沒公布的資料）—— 必須 0
  K2 公告不早於事件：known < event 的列數（期間還沒結束就說已公告）—— 必須 0。只適用「期間型」資料（財報、營收、
     行情）；事前公告的未來事件（除權息：公告日早於除息日是正常的）登記 future_event=True，改查 known ≤ event。
  K3 記錄時間：第一次抓取距 known 超過 GRACE_DAYS 天的比例 =「回填」列。回填列拿到的是上游**現在**的版本，
     若上游事後更正（財報重編、營收更正），as_of 那天其實看不到這個值。無法事後補救，只能量測並在決策時揭露。
     記錄時間來自 job_control.fetch_record（I035：每個 URL 第一次成功抓取的時間，IMMV 重建不會清掉）；
     同一 URL 之後再抓、內容不同時 n_changes +1 =「上游改版」，列為 revised。從 http_log 回填的舊 URL
     沒有內容雜湊（hashed 不算它們），要再抓一次才開始偵測改版。
  K4 母體：歷史上市家數（TWSE BWIBBU 每月 5 日的 total_rows）vs 本系統母體在該日已上市的家數，
     差額是之後下市、不在現行清單的公司（存活者偏差）。
  K5 登記完整：pop 裡沒有登記的表（新表必須先登記才算 PIT 檢核完成）。

用法（repo 根目錄）：
    .venv/bin/python verify_questions/pit_audit.py            # 印出報告
    .venv/bin/python verify_questions/pit_audit.py --json     # 機器可讀
K1／K2 有違規、K3b 不是 0 或 K5 有未登記的表時 exit code 1。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pit import FINANCIAL_HOLDING_CODES

GRACE_DAYS = 14   # 公告後兩週內抓到算「當期快照」

# 季報公告期限（與 app/pit.py quarterly_available_date(financial=True) 相同的安全界；金控 60 天另計）
_Q_DEADLINE = """CASE EXTRACT(MONTH FROM {q})::INT
    WHEN 3 THEN ({q} + 45)
    WHEN 6 THEN make_date(EXTRACT(YEAR FROM {q})::INT, 8, 31)
    WHEN 9 THEN ({q} + 45)
    ELSE make_date(EXTRACT(YEAR FROM {q})::INT + 1, 3, 31) END"""
_HOLDING_CODES_SQL = ", ".join(f"'{code}'" for code in sorted(FINANCIAL_HOLDING_CODES))


def _quarter_deadline(q: str) -> str:
    return f"""CASE
        WHEN stk_code IN ({_HOLDING_CODES_SQL})
             AND EXTRACT(MONTH FROM {q})::INT IN (3, 9) THEN ({q} + 60)
        ELSE ({_Q_DEADLINE.format(q=q)})
    END"""


_REV_DEADLINE = "(date_trunc('month', {m}) + INTERVAL '1 month' + INTERVAL '9 days')::DATE"   # 次月 10 日
_MONTH_END = "(date_trunc('month', {m}) + INTERVAL '1 month' - INTERVAL '1 day')::DATE"

# kind:
#   snapshot  — 有 as_of：K1、K2 都檢查
#   event_key — 沒有 as_of（或 as_of 其實是事件鍵）：只檢查 K2，報告裡列出查詢端必須套用的 known 規則
#   entity    — 屬性表（沒有時間維度）：列出歷史視角風險
# known_src：column（表裡就有公告時間）／derived（由規則推）／close（交易日收盤後即公開）
# comtrade_trade.period is "YYYY" (annual) or "YYYYMM"
_COMTRADE_PERIOD_END = ("(make_date(left(period, 4)::INT, COALESCE(NULLIF(substr(period, 5), '')::INT, 12), 1) "
                        "+ INTERVAL '1 month' - INTERVAL '1 day')::date")

PIT_REGISTRY: dict[str, dict] = {
    "monthly_revenue_twse": dict(kind="snapshot", as_of="as_of",
        event=_MONTH_END.format(m="to_date(latest_month_label, 'YYYY/MM')"), known="available_date", known_src="column",
        rule="次月 10 日（app/pit.py revenue_available_date）", raw="raw_monthly_revenue_twse", endpoint="/revenue/twse"),
    "monthly_revenue": dict(kind="snapshot", as_of="as_of",
        event=_MONTH_END.format(m="to_date(latest_month_label, 'YYYY/MM')"),
        known=_REV_DEADLINE.format(m="to_date(latest_month_label, 'YYYY/MM')"), known_src="derived",
        rule="次月 10 日（表內沒有 available_date，由營收月推）", raw="raw_monthly_revenue", endpoint="/revenue?"),
    "mops_quarterly_financials": dict(kind="snapshot", as_of="as_of",
        event="data_date", known="available_date", known_src="column",
        rule="Q1 5/15、Q2 8/14（金融業 8/31）、Q3 11/14、Q4 隔年 3/31；上市金控 Q1／Q3 60 天（I019）",
        raw="raw_mops_quarterly_financials", endpoint="/quarterly-financials"),
    "financial_quarterly_yfinance": dict(kind="snapshot", as_of="as_of",
        event="latest_quarter_date", known=_quarter_deadline("latest_quarter_date"), known_src="derived",
        rule="季報期限（financial=True 安全界；金控 Q1／Q3 60 天）", raw="raw_quarterly_financials_yfinance", endpoint="/financials/yfinance"),
    "financial_yearly_yfinance": dict(kind="snapshot", as_of="as_of",
        event="latest_quarter_date", known=_quarter_deadline("latest_quarter_date"), known_src="derived",
        rule="季報期限（financial=True 安全界；金控 Q1／Q3 60 天）", raw="raw_yearly_financials_yfinance", endpoint="/financials/yfinance"),
    "raw_yearly_financials": dict(kind="snapshot", as_of="as_of",
        event="(financials->'eps'->>'latest_quarter_date')::date",
        known=_quarter_deadline("(financials->'eps'->>'latest_quarter_date')::date"), known_src="derived",
        rule="季報期限（financial=True 安全界；金控 Q1／Q3 60 天）", endpoint="/financials"),
    "company_valuation": dict(kind="snapshot", as_of="as_of", event="data_date", known="data_date", known_src="close",
        rule="交易日收盤後（BWIBBU／peQryDate 盤後公布）；決策用的是 as_of 當天收盤後的資訊，成交要用下一個交易日",
        raw="raw_company_valuation", endpoint="/company-valuation"),
    "market_valuation_summary": dict(kind="snapshot", as_of="as_of", event="data_date", known="data_date", known_src="close",
        rule="交易日收盤後", raw="raw_market_valuation_summary", endpoint="/market-valuation"),
    "taifex_derivatives_daily": dict(kind="snapshot", as_of="as_of", event="data_date", known="data_date", known_src="close",
        rule="交易日收盤後（TAIFEX 行情 13:45 後、三大法人約 15:00；盤後時段歸入次一交易日）",
        raw="raw_taifex_derivatives", endpoint="/market-derivatives"),
    "taiwan_vix_estimate": dict(kind="event_key", event="data_date", known="available_date", known_src="column",
        rule="試算值，非期交所官方 TAIWAN VIX。available_date＝交易日的次一日曆日（結算價收盤後公布，免費來源沒有公布時刻，保守認定）；"
             "trade_date、as_of 是事件日，查詢以 available_date ≤ T 篩選",
        raw="raw_taiwan_vix_estimate", endpoint="/taiwan-vix-estimate"),
    "institutional_net_buy_sell": dict(kind="snapshot", as_of="as_of", event="trade_date", known="trade_date", known_src="close",
        rule="交易日收盤後（T86 約 16:00 公布）", raw="raw_institutional_net_buy_sell", endpoint="/institutional"),
    "foreign_ownership": dict(kind="snapshot", as_of="as_of", event="data_date", known="data_date", known_src="close",
        rule="交易日收盤後", raw="raw_foreign_ownership", endpoint="/foreign-ownership"),
    "sbl_history": dict(kind="snapshot", as_of="as_of", event="coalesce(completion_date, transaction_date)",
        known="coalesce(completion_date, transaction_date)", known_src="close",
        rule="還券／成交日收盤後", raw="raw_sbl_history", endpoint="/sbl-history"),
    "material_info": dict(kind="snapshot", as_of="as_of", event="spoke_date", known="spoke_date", known_src="column",
        rule="發言日期＋發言時間（announced_at，台北時間）；event_date（事實發生日）只是事件日，可早於或晚於公告，不能當公開日。"
             "after_close 的公告成交用下一個交易日；company_name、market 是 MOPS 現在的值",
        raw="raw_market_material_info", endpoint="/market-material-information"),
    "openfun_material_info": dict(kind="snapshot", as_of="as_of", event="spoke_date", known="spoke_date", known_src="column",
        rule="與 material_info 相同：發言日期＋發言時間（announced_at，台北時間），after_close 用下一個交易日；event_date 不是公開日。"
             "不含 2025 年底以前下市的公司（存活者偏誤），不含上市櫃前的公告",
        raw="raw_openfun_material_info", endpoint="/market-material-information/openfun"),
    "openfun_material_info_day": dict(kind="event_key", event="spoke_date", known="spoke_date", known_src="close",
        rule="歐噴單日收錄狀況（資料品質標記，不是市場資訊）；筆數在發言日結束後才固定",
        raw="raw_openfun_material_info", endpoint="/market-material-information/openfun"),
    "openfun_company_version": dict(kind="event_key", event="approval_date", known="available_date", known_src="column",
        rule="available_date＝歐噴在公開登記資料中偵測到變更的台北日期，只會晚不會早；2013 年以前就有的狀態從 2013-02-01 起算。"
             "approval_date 是核准日，外界當天不知道。查詢取 available_date ≤ T 的最大 version_no。母體是現在的上市櫃公司（存活者偏誤）",
        raw="raw_openfun_company", endpoint="/registration/versions"),
    "openfun_company_board_seat": dict(kind="event_key", event="approval_date", known="available_date", known_src="column",
        rule="同 openfun_company_version；只有名單改變的版本有列，取 available_date ≤ T 的最大 version_no",
        raw="raw_openfun_company", endpoint="/registration/versions"),
    "openfun_company": dict(kind="entity", rule="爬取狀況與統一編號，現在的值；歷史看 openfun_company_version"),
    "finmind_news": dict(kind="snapshot", as_of="as_of", event="news_date", known="news_date", known_src="close",
        rule="新聞發布時點（只有日期，沒有時分）", raw="raw_finmind_news", endpoint="/news/finmind"),
    "finmind_news_daily": dict(kind="snapshot", as_of="as_of", event="news_date", known="news_date", known_src="close",
        rule="新聞發布時點（只有日期）", raw="raw_finmind_news_daily", endpoint="/news/finmind"),
    "dividend": dict(kind="snapshot", as_of="as_of", event="reference_date", known="announcement_date", known_src="column",
        future_event=True,
        rule="除權息公告日（announcement_date）；金額在公告日才確定", raw="raw_dividend", endpoint="/dividend?"),
    "dividend_yfinance": dict(kind="snapshot", as_of="as_of", event="reference_date", known="reference_date", known_src="derived",
        future_event=True,
        rule="yfinance 沒有公告日，最晚以除息日為已知（實際更早公告）", raw="raw_dividend_yfinance", endpoint="/dividend/yfinance"),
    "ohlcv_daily": dict(kind="event_key", event="trade_date", known="trade_date", known_src="close",
        rule="交易日收盤後；用收盤價產生的訊號只能在下一個交易日成交", raw="raw_ohlcv_monthly", endpoint="/ohlcv"),
    "ohlcv_daily_current": dict(kind="event_key", event="trade_date", known="trade_date", known_src="close",
        rule="交易日收盤後", raw="raw_ohlcv_current_day", endpoint="/ohlcv"),
    "product_revenue": dict(kind="event_key", event=_MONTH_END.format(m="report_month"),
        known="available_date", known_src="column",
        rule="available_date＝次月 10 日（I032 起表內有欄位）。report_month 是事件月（API 的 as_of 也是事件鍵），查詢以 available_date ≤ T 篩選",
        raw="raw_product_revenue", endpoint="/product-revenue"),
    "financial_analysis": dict(kind="event_key", event="make_date(year::INT, 12, 31)", known="available_date",
        known_src="column", rule="available_date＝年報期限隔年 3/31（I032 起表內有欄位）；year 是事件鍵",
        raw="raw_financial_analysis", endpoint="/financial-analysis"),
    "listed_company_factory": dict(kind="event_key", event="data_month_end", known="available_date", known_src="column",
        rule="available_date＝本系統取得名錄的日期（上游只有現況、沒有歷史）；查詢取 available_date ≤ T 的最新一份快照。"
             "核准日期是主管機關核准日，不是公開日，不能當 known",
        raw="raw_factory_registry", endpoint="/factory-registry"),
    "us_macro_daily": dict(kind="event_key", event="observation_date", known="available_date", known_src="column",
        rule="available_date＝台灣可得日：本系統取得日（obtained），或依發布時程推算（release_schedule）／推定（assumed），見 app/pit.py "
             "h15_available_date、eia_spot_available_date。observation_date 是美國日期。查詢取 available_date ≤ T，每個資料日取最新版本",
        raw="raw_us_macro", endpoint="/us-macro"),
    "us_trade_hs4_monthly": dict(kind="event_key", event="(data_month + INTERVAL '1 month' - INTERVAL '1 day')::date",
        known="available_date", known_src="column",
        rule="available_date＝FT-900 報告上印的公布日（official_release，台灣時間當天 20:30／21:30，已收盤），或本系統取得日（obtained）。"
             "is_revised_history 的值含事後的年度修正，嚴格回測改用 vintage_date。查詢取 available_date ≤ T，每個鍵取最新版本",
        raw="raw_us_trade", endpoint="/us-trade"),
    "comtrade_dataset": dict(kind="event_key", event="period_end", known="available_date", known_src="column",
        rule="available_date＝這個版本官方釋出日（lastReleased）的次日，見 app/pit.py comtrade_available_date；status <> 'released' 的列＝"
             "取得日當天沒有這一期。official_revision：重新釋出過，first_available_date 到 available_date 之間的數值看不到",
        raw="raw_comtrade", endpoint="/comtrade"),
    "comtrade_trade": dict(kind="event_key", event=_COMTRADE_PERIOD_END, known="available_date", known_src="column",
        rule="同 comtrade_dataset；修訂過的數值另有一列，查詢取 available_date ≤ T 的最新一列。period 的月底不是可得日",
        raw="raw_comtrade", endpoint="/comtrade"),
    "sec_filing": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝公眾可讀到申報的台北日期（available_at），由 SEC 收件時間推得（app/pit.py sec_available_at）；收件晚於當天發布時段的，"
             "取申報日美東 06:00。filing_date 是美東日期。美股盤後申報是台灣隔天清晨",
        raw="raw_sec_filing", endpoint="/sec/updates"),
    "sec_financial": dict(kind="event_key", event="period_end", known="available_date", known_src="column",
        rule="available_date＝該數字所在申報的可得日（同 sec_filing）。查詢取 available_date ≤ T，每個科目與期間取 available_at 最大的版本。"
             "財報新聞稿（8-K）通常更早公開，這裡從 10-Q／10-K 起算，只會晚不會早",
        raw="raw_sec_financial", endpoint="/sec/updates"),
    "sec_financial_missing": dict(kind="event_key", event="last_filing_date", known="obtained_date", known_src="column",
        rule="事後整理哪些報告缺哪個科目（資料品質標記）；last_filing_date 與 report_count 在當時還不知道，從取得日起有效",
        raw="raw_sec_financial", endpoint="/sec/updates"),
    "sec_company": dict(kind="event_key", event="obtained_date", known="obtained_date", known_src="column",
        rule="上游只有現值：每一列只從 obtained_date（本系統取得日）起有效，不可回填到更早的日期",
        raw="raw_sec_company", endpoint="/sec/updates"),
    "sec_event": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="同 sec_filing（同一份申報）。event_date 是公司填的事件日，比公開日早，不可當成可得日",
        raw="raw_sec_filing", endpoint="/sec/updates"),
    "sec_tw_mention": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝句子所在申報的可得日（同 sec_filing）。找句子用的公司名稱是現在的名稱：早期改名的公司會漏，不會提早看到",
        raw="raw_sec_tw_mention", endpoint="/sec/text-updates"),
    "sec_agreement": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝該 8-K 的可得日（同 sec_filing）", raw="raw_sec_agreement", endpoint="/sec/text-updates"),
    "sec_filing_scan": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝被搜尋的申報的可得日；obtained_date 是本系統完成搜尋的日子", raw="raw_sec_filing_scan",
        endpoint="/sec/text-updates"),
    "sec_business": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝該 10-K 的可得日（同 sec_filing）。10-K/A 自成一列，不取代原本的版本；report_date 是會計年度結束日，不是可得日",
        raw="raw_sec_business", endpoint="/sec/annual-updates"),
    "sec_subsidiary_exhibit": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝該 10-K 的可得日（同 sec_filing）", raw="raw_sec_subsidiary", endpoint="/sec/annual-updates"),
    "sec_subsidiary": dict(kind="event_key", event="filing_date", known="available_date", known_src="column",
        rule="available_date＝該 10-K 的可得日（同 sec_filing）。名單是會計年度結束時的狀態", raw="raw_sec_subsidiary", endpoint="/sec/annual-updates"),
    "finnhub_news": dict(kind="event_key", event="published_at::date", known="available_date", known_src="column",
        rule="available_at＝修正時區後的發布時間（台北，app/pit.py finnhub_published_at）；改寫的版本從本系統取得時間起算。"
             "上游 finnhub_datetime 對 CNBC、Benzinga、SeekingAlpha 早 4–5 小時，不可使用。is_backfilled＝看不到取得日以前被刪除或改寫的版本",
        raw="raw_finnhub_news", endpoint="/us-news/finnhub/updates"),
    "finnhub_news_day": dict(kind="event_key", event="news_day", known="obtained_date", known_src="column",
        rule="下載狀況（資料品質標記，不是市場資訊）；news_day 是 Finnhub 時鐘的日期，台灣的一天跨兩個 news_day",
        raw="raw_finnhub_news", endpoint="/us-news/finnhub/updates"),
    "us_stock_daily": dict(kind="event_key", event="trade_date", known="available_date", known_src="column",
        rule="available_date＝交易日的隔天（美股收盤是台灣隔天凌晨，app/pit.py us_close_available_date）；上游更正的版本從取得日起算。"
             "open…close 是當天實際成交價；split_factor、total_return_factor 只含當天以前的事件，不隨之後的分割改變",
        raw="raw_us_stock_price", endpoint="/us-stock/updates"),
    "us_listed_check": dict(kind="event_key", event="obtained_date", known="available_date", known_src="column",
        rule="available_date＝本系統取得 SEC 清單的日期（上游只有現況、檔案沒有產生時間）", raw="raw_us_listed_check", endpoint="/us-listed/checks"),
    "us_listed_change": dict(kind="event_key", event="obtained_date", known="available_date", known_src="column",
        rule="同 us_listed_check；查詢取每個 (ticker, cik) 在 available_date ≤ T 的最新一列，去掉 removed。第一份快照以前沒有資料，不可回填",
        raw="raw_us_listed_check", endpoint="/us-listed/checks"),
    "us_history_daily": dict(kind="event_key", event="trade_date", known="available_date", known_src="column",
        rule="同 us_stock_daily：available_date＝交易日的隔天，更正的版本從取得日起算；兩個因子只含當天以前的事件。"
             "return_status = dividend_gap 是事後才看得出來的品質標記，不可當訊號",
        raw="raw_us_history_price", endpoint="/us-history/updates"),
    "us_history_security": dict(kind="event_key", event="last_date", known="obtained_date", known_src="column",
        rule="整列是取得日才知道的事（哪天下市、原因），回測的決策不可使用", raw="raw_us_history_price", endpoint="/us-history/updates"),
    "sp500_membership": dict(kind="event_key", event="start_date", known="available_date", known_src="column",
        rule="available_date＝生效日（公告通常早幾天，來源沒有全部列出）。end_date 在那天以前還不知道；security_id、price_days 是事後整理",
        raw="raw_sp500", endpoint="/us-history/updates"),
    "sp500_change": dict(kind="event_key", event="change_date", known="available_date", known_src="column",
        rule="available_date＝生效日", raw="raw_sp500", endpoint="/us-history/updates"),
    "us_stock_coverage": dict(kind="event_key", event="last_date", known="obtained_date", known_src="column",
        rule="下載狀況（資料品質標記，不是市場資訊），從取得日起有效", raw="raw_us_stock_price", endpoint="/us-stock/updates"),
    "us_stock_valuation_daily": dict(kind="event_key", event="trade_date", known="available_date", known_src="column",
        rule="同 us_stock_daily。財報只用 available_date <= trade_date 的版本（us_stock_valuation_basis.basis_date <= trade_date）；"
             "事後補到的財報產生 revised 版本，從取得日起算",
        raw="raw_us_stock_valuation", endpoint="/us-stock/updates"),
    "us_stock_valuation_basis": dict(kind="event_key", event="diluted_filing_date", known="available_date", known_src="column",
        rule="available_date＝帶來這組數字的申報的可得日（同 sec_financial）；period_end 是會計期間結束日，不是可得日",
        raw="raw_us_stock_valuation", endpoint="/us-stock/updates"),
    "sp500_company": dict(kind="entity", rule="代號與 SEC 公司代碼的對照，事後整理；某日的對照要用 valid_from／valid_to 限定。evidence 可能是之後的申報，不可當訊號"),
    "company_basic_info_list": dict(kind="entity",
        rule="現行上市櫃清單（OpenAPI t187ap03）：沒有已下市公司（存活者偏差，K4）；產業別、公司名稱、實收資本額都是現在的值，"
             "套到歷史會有事後視角（I033、I034）"),
    "company_business_items": dict(kind="entity", rule="經濟部現行登記；營業項目變更沒有歷史版本"),
    "chain_info_list": dict(kind="entity", rule="產業價值鏈平台現行歸類；沒有歷史版本"),
}
# 只是母體、事件清單或展開結果的 seed，不承載決策用的值：不必登記時間
NON_VALUE_TABLES_SUFFIX = ("_list",)


def _q(server, sql: str, limit: int = 100000):
    return server.select(sql, limit=limit)


def run(server) -> dict:
    out: dict = {"tables": {}, "unregistered": [], "k4": None}
    decision_raw_tables = sorted(t for t in PIT_REGISTRY if t.startswith("raw_"))
    raw_table_filter = (
        f" OR table_name IN ({', '.join(repr(t) for t in decision_raw_tables)})"
        if decision_raw_tables else ""
    )
    pop_tables = {r["table_name"] for r in _q(server,
        "select table_name from information_schema.tables where table_schema='pop' "
        f"and (table_name not like 'raw\\_%'{raw_table_filter})")}
    out["unregistered"] = sorted(t for t in pop_tables
                                 if t not in PIT_REGISTRY and not t.endswith(NON_VALUE_TABLES_SUFFIX))
    for t, spec in PIT_REGISTRY.items():
        res = {"kind": spec["kind"], "known_src": spec.get("known_src"), "rule": spec["rule"]}
        if t not in pop_tables:
            res["missing"] = True
            out["tables"][t] = res
            continue
        if spec["kind"] in ("snapshot", "event_key"):
            ev, kn = spec["event"], spec["known"]
            # 期間型：公告不可早於期間結束；事前公告的未來事件：公告不可晚於事件
            k2_cond = f"({kn}) > ({ev})" if spec.get("future_event") else f"({kn}) < ({ev})"
            row = _q(server, f"""SELECT count(*) AS n,
                    count(*) FILTER (WHERE {k2_cond}) AS k2
                FROM pop.{t} WHERE ({ev}) IS NOT NULL""")[0]
            res.update(n=row["n"], k2=row["k2"])
            if spec["kind"] == "snapshot":
                row = _q(server, f"""SELECT count(*) FILTER (WHERE ({kn}) > {spec['as_of']}) AS k1,
                        max((({kn}) - {spec['as_of']})) AS worst_days
                    FROM pop.{t} WHERE ({ev}) IS NOT NULL""")[0]
                res.update(k1=row["k1"], k1_worst_days=row["worst_days"])
        out["tables"][t] = res
    # K3：記錄時間（fetch_record.first_at，I035）vs endpoint 資料可用時點。
    k3 = _q(server, f"""
        WITH parsed AS (
          -- /api/v1/<group>/<ep>（財務分析）跳過版本與分組，ep 才不會被切成 'v'
          SELECT substring(url FROM '/api/(?:v[0-9]+/[a-z-]+/|company/[^/]+/)?([a-z-]+(?:/[a-z]+)?)') AS ep,
                 url,
                 (substring(url FROM '(?:as_of|date|from)=([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})'))::date AS q,
                 (substring(url FROM 'to=([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})'))::date AS window_end,
                 (substring(url FROM '[?&]year=([0-9]{{4}})(?:&|$)'))::int AS fiscal_year,
                 (first_at AT TIME ZONE 'Asia/Taipei')::date AS first_fetch, n_changes, last_hash
          FROM job_control.fetch_record
          WHERE url ~ '(as_of|date|from)=[0-9]{{4}}-' OR url ~ '/financial-analysis[?].*year=[0-9]{{4}}'
        ), u AS (
          SELECT ep, url,
                 CASE
                   WHEN ep = 'product-revenue'
                     THEN (date_trunc('month', q) + INTERVAL '1 month' + INTERVAL '9 days')::date
                   WHEN ep = 'ohlcv' THEN COALESCE(window_end, q)
                   -- 年度財務分析只帶 year（會計年度）：年報期限隔年 3/31 才可用（PIT_REGISTRY financial_analysis）
                   WHEN ep = 'financial-analysis' THEN make_date(fiscal_year + 1, 3, 31)
                   ELSE q
                 END AS available_date,
                 first_fetch, n_changes, last_hash
          FROM parsed
          WHERE q IS NOT NULL OR (ep = 'financial-analysis' AND fiscal_year IS NOT NULL)
        )
        SELECT ep, count(*) AS urls,
               count(*) FILTER (WHERE first_fetch - available_date > {GRACE_DAYS}) AS backfilled,
               count(*) FILTER (WHERE first_fetch - available_date BETWEEN 0 AND {GRACE_DAYS}) AS on_time,
               count(*) FILTER (WHERE last_hash IS NOT NULL) AS hashed,
               count(*) FILTER (WHERE n_changes > 0) AS revised,
               min(available_date) AS earliest_available, max(first_fetch) AS last_fetch
        FROM u GROUP BY ep ORDER BY urls DESC""")
    out["k3"] = k3
    # K3b：http_log 有成功紀錄、fetch_record 沒有的 URL —— 必須 0（I035：寫入點只有 http_get_content_logged）
    out["k3_missing"] = _q(server, """
        SELECT count(DISTINCT l.url) AS n FROM job_control.http_log l
        WHERE l.success AND NOT EXISTS (SELECT 1 FROM job_control.fetch_record f WHERE f.url = l.url)""")[0]["n"]
    # K4：存活者偏差（上市）。大盤估值以「現行」上市清單（load_basic_table）取股數，該日 BWIBBU 有、現行清單沒有的股票
    #     被排除成 excluded_no_shares —— 這就是之後下市的家數。另列本系統已爬母體當時已上市的家數（差額含尚未補爬的公司）。
    out["k4"] = _q(server, """
        SELECT s.valuation_date,
               (s.market_valuation_summary->'summary'->>'total_rows')::INT AS twse_listed,
               -- I033 修好後大盤估值不再排除下市股；下市家數改看 not_in_current_list（舊列沒有這欄，退回 excluded_no_shares）
               coalesce((s.market_valuation_summary->'summary'->>'not_in_current_list')::INT,
                        (s.market_valuation_summary->'summary'->>'excluded_no_shares')::INT) AS no_shares,
               (s.market_valuation_summary->'summary'->>'excluded_no_shares')::INT AS excluded,
               (SELECT count(*) FROM pop.company_basic_info_list b
                WHERE b.market = '上市' AND b.listing_date <= s.valuation_date)
             + (SELECT count(*) FROM pop.delisted_company_list x                      -- I034 方案 A
                WHERE x.market = '上市' AND x.delisting_date > s.valuation_date) AS in_population,
               (SELECT count(*) FROM pop.delisted_company_list x
                WHERE x.market = '上市' AND x.delisting_date > s.valuation_date) AS delisted_in_population,
               -- 已下市股當天有估值的家數：方案 A 補爬後應等於「其中已下市」（現行公司的估值只爬了題目用到的股票，不比）
               (SELECT count(*) FROM pop.company_valuation v JOIN pop.delisted_company_list x USING (stk_code)
                WHERE x.market = '上市' AND v.as_of = s.valuation_date
                  AND v.close_price > 0 AND v.estimated_shares > 0) AS with_valuation
        FROM pop.raw_market_valuation_summary s
        WHERE extract(month FROM s.valuation_date) = 5 ORDER BY 1""")
    return out


def report(res: dict) -> str:
    lines = ["# PIT 稽核（README §13）", ""]
    lines.append("| 表 | 類型 | 公告時間來源 | 列數 | K1 早於公告 | K2 公告早於事件 | 規則 |")
    lines.append("| --- | --- | --- | ---: | ---: | ---: | --- |")
    for t, r in res["tables"].items():
        if r.get("missing"):
            lines.append(f"| `{t}` | {r['kind']} | — | — | — | — | （pop 沒有這張表） |")
            continue
        k1 = r.get("k1", "N/A（無 as_of）")
        k1 = f"**{k1}**（最多早 {r.get('k1_worst_days')} 天）" if isinstance(k1, int) and k1 else k1
        k2 = f"**{r.get('k2')}**" if r.get("k2") else r.get("k2", "—")
        lines.append(f"| `{t}` | {r['kind']} | {r.get('known_src') or '—'} | {r.get('n', '—')} | {k1} | {k2} | {r['rule']} |")
    lines.append("")
    lines.append("K1＝known > as_of 的列（as_of 當天看得到還沒公布的資料）；K2＝期間型 known < event、未來事件 known > event。")
    lines += ["", f"K3 記錄時間（job_control.fetch_record；第一次抓取距查詢時點 > {GRACE_DAYS} 天＝回填，0–{GRACE_DAYS} 天＝即時；"
              "回填列是上游現在的版本，可能含事後更正；再抓過的 URL 內容變了＝上游改版）：", "",
              "| endpoint | URL 數 | 即時 | 回填 | 回填比例 | 有雜湊（可偵測改版） | 上游改版 | 最早資料可用日 | 最後抓取 |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |"]
    for r in res["k3"]:
        pct = 100.0 * r["backfilled"] / r["urls"] if r["urls"] else 0
        lines.append(f"| `{r['ep']}` | {r['urls']} | {r['on_time']} | {r['backfilled']} | {pct:.1f}% | {r['hashed']} | {r['revised']} "
                     f"| {r['earliest_available']} | {r['last_fetch']} |")
    lines += ["", f"K3b 有抓取紀錄、沒有記錄時間的 URL：{res['k3_missing']}（必須 0）"]
    lines += ["", "K4 存活者偏差（上市，每年 5 月 5 日）：", "",
              "| 日期 | TWSE 當日上市家數 | 之後下市（不在現行清單） | 下市比例 | 大盤估值排除（缺股數，I033 修後應為 0） | 母體當時已上市（含已下市） | 其中已下市 | 已下市股當天有估值 |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in res["k4"] or []:
        pct = 100.0 * r["no_shares"] / r["twse_listed"] if r["twse_listed"] else 0
        lines.append(f"| {r['valuation_date']} | {r['twse_listed']} | {r['no_shares']} | {pct:.1f}% | {r['excluded']} "
                     f"| {r['in_population']} | {r['delisted_in_population']} | {r['with_valuation']} |")
    lines += ["", "K5 未登記的表：" + ("、".join(f"`{t}`" for t in res["unregistered"]) if res["unregistered"] else "無")]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    import server
    res = run(server)
    print(json.dumps(res, ensure_ascii=False, default=str, indent=1) if args.json else report(res))
    bad = any(r.get("k1") or r.get("k2") for r in res["tables"].values()) or res["unregistered"] or res["k3_missing"]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
