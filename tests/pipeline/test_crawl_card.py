"""crawl_card.py：問題卡只寫主題 seed，母體（§8.1）沒有該股時自動補 company_list → company_basic_info_list。"""
from verify_questions import crawl_card


def test_base_steps_prepended_for_topic_seeds():
    steps = [{"seed": "company_valuation_monthly_list", "filters": {"stk_code": ["2882", "2891"]}, "budget": 10},
             {"seed": "mops_quarterly_financials_quarter_list", "filters": {"stk_code": "2886"}, "budget": 5}]
    out = crawl_card.with_base_steps(steps)
    assert [s["seed"] for s in out[:2]] == ["company_list", "company_basic_info_list"]
    assert out[0]["filters"] == {"stk_code": ["2882", "2891", "2886"]} and out[0]["budget"] == 3
    assert out[2:] == steps


def test_base_steps_not_duplicated_or_added_for_market_seeds():
    explicit = [{"seed": "company_list", "filters": {"stk_code": ["2330"]}, "budget": 1},
                {"seed": "ohlcv_monthly_list", "filters": {"stk_code": ["2330"]}, "budget": 1}]
    assert [s["seed"] for s in crawl_card.with_base_steps(explicit)] == \
        ["company_list", "company_basic_info_list", "ohlcv_monthly_list"]
    market = [{"seed": "market_valuation_date_list", "filters": {}, "budget": 12}]
    assert crawl_card.with_base_steps(market) == market


def test_seed_dependency_follows_raw_tables_and_ignores_comments():
    # product_revenue_filer_list 經 raw_product_revenue_filers 讀 scope：dry run 的「可能低估」要標它
    assert crawl_card._reads("product_revenue_filer_list", "product_revenue_filer_scope_list")
    # ohlcv_current_day_list 只在註解提到 ohlcv_monthly_list，不算相依
    assert not crawl_card._reads("ohlcv_current_day_list", "ohlcv_monthly_list")
    assert not crawl_card._reads("company_list", "company_basic_info_list")
