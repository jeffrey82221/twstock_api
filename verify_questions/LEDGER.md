# Ledger

> 由 AI 指令維護（見 [README §6.4](README.md#64-ledgermd)）。手動修改也可以，AI 會以這裡的內容為準。

## 問題

| ID | 策略 | 標題 | 狀態 | 最後執行 | 未結 issue |
| --- | --- | --- | --- | --- | --- |
| [Q001](questions/Q001-valuation-per-percentile.md) | 估值 | 2330、2317、6488 本益比在近 3 年第幾百分位；TWSE 隱含 EPS vs MOPS | passing | 2026-12-02 | [I036](issues/I036-implied-eps-vs-share-count-change.md)（closed：C6 改成股數變動區間，6／6 PASS） |
| [Q002](questions/Q002-growth-revenue-momentum.md) | 成長 | 2330、2454、6488 月營收 YoY 連 3 月 > 20%，季營收對得起來 | passing | 2026-11-30 | — |
| [Q003](questions/Q003-quality-roe-debt.md) | 體質 | 2330、2882、1101 連 3 年 ROE > 15% 且負債比 < 50% | passing | 2026-11-26 | — |
| [Q004](questions/Q004-flow-foreign-institutional.md) | 籌碼 | 2330、2317、6488 外資持股、法人買賣超、借券趨勢 | passing | 2026-11-26 | — |
| [Q005](questions/Q005-income-dividend-consistency.md) | 股利 | 2330、2317、2882、1101 連 5 年配息與殖利率 | failing（C1 刻意保留） | 2026-11-26 | [I003](issues/I003-yfinance-dividend-adjusted.md)（使用者決定保留 FAIL 作提醒） |
| [Q006](questions/Q006-market-per-percentile.md) | 市場 | 上市大盤本益比在近 5 年第幾百分位 | passing | 2026-12-02 | — |
| [Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md) | 成長 | 2330、2454、6488、2882、7769 近四季 EPS 年增；yfinance vs MOPS 季 EPS | passing | 2026-12-01 | — |
| [Q008](questions/Q008-product-revenue-concentration.md) | 產業 | 1402、2308、3045、2882、1519 產品營收集中度；產品營收 vs 月營收 | passing | 2026-11-30 | — |
| [Q009](questions/Q009-sbl-fee-pressure.md) | 籌碼 | 2330、2317、6488 近 3 個月借券費率是否明顯上升 | passing | 2026-11-27 | — |
| [Q010](questions/Q010-financial-holding-valuation.md) | 估值 | 金控 2882、2891、2886 PER 是否低於近 3 年中位數 | passing | 2026-12-05 | —（補爬時發現 [I037](issues/I037-mi-qfiis-today-empty-body-frozen.md)，不影響本題斷言） |
| [Q011](questions/Q011-technical-ma60-volatility.md) | 技術 | 2330、2317、6488 是否站上 60 日均線、20 日波動度 | passing | 2026-12-01 | —（[I021](issues/I021-ohlcv-current-month-frozen.md) 已修：當月改讀 `ohlcv_daily_current`） |
| [Q012](questions/Q012-annual-eps-accuracy.md) | 體質 | 2330、2317、2454 年度 EPS 是否連續成長；EPS 對照公司公布值（第一個 `accuracy`） | passing | 2026-11-27 | — |
| [Q013](questions/Q013-monthly-revenue-two-sources.md) | 成長 | 2330、2317、1402 月營收年增率是否轉強；FinMind vs TWSE／MOPS | passing | 2026-11-27 | — |
| [Q014](questions/Q014-cash-dividend-accuracy.md) | 股利 | 2330、2317、2882、1101 現金股利是否逐年提高；股利對照 TWSE 除息結果 | passing | 2026-12-01 | — |
| [Q015](questions/Q015-flow-foreign-ratio-internal.md) | 籌碼 | 2454、2882、1101 外資持股比是否上升；股數／比率／上限內部一致 | passing | 2026-11-27 | — |
| [Q016](questions/Q016-valuation-pbr-percentile.md) | 估值 | 2454、2882、1101 PBR 在近 18 個月第幾百分位；估值收盤價 vs 日 K | passing | 2026-12-01 | — |
| [Q017](questions/Q017-basic-info-capital-listing.md) | 產業 | 2330、2454、6488、7769、2317 掛牌年數、資本額、產業鏈；資本額 vs 發行股數 | passing | 2026-11-27 | — |
| [Q018](questions/Q018-institutional-share-of-volume.md) | 籌碼 | 2330、2317、6488、2454 法人買賣超占成交量；買賣超 ≤ 成交量、成交均價在漲跌停內 | passing | 2026-11-27 | — |
| [Q019](questions/Q019-liquidity-ratios-internal.md) | 體質 | 2330、2317、2454、1101、6488 流動比率 > 150% 且負債比 < 50%；年度比率內部一致 | passing | 2026-11-27 | — |
| [Q020](questions/Q020-dividend-dates-two-sources.md) | 股利 | 2454、6488、3045 公告→除息→發放天數；FinMind vs yfinance 除息日與金額 | passing | 2026-11-27 | — |
| [Q021](questions/Q021-tsmc-monthly-revenue-accuracy.md) | 成長 | 2330 2026 年每月營收是否都年增；月營收與累計營收對照台積電公告 | passing | 2026-11-27 | — |
| [Q022](questions/Q022-chain-coverage-consistency.md) | 產業 | 半導體產業鏈上中下游的母體覆蓋率；產業鏈名稱 vs 基本資料簡稱 | passing | 2026-12-01 | — |
| [Q023](questions/Q023-market-cap-vs-taiex.md) | 市場 | 大盤 PBR 近 12 個月百分位；估算總市值月變動 vs 加權指數 | passing | 2026-11-27 | — |
| [Q024](questions/Q024-otc-semis-per-tpex.md) | 估值 | 上櫃半導體 5483、3105、3264 PER 百分位；TPEx 估值收盤 vs 日 K | passing | 2026-11-27 | — |
| [Q025](questions/Q025-otc-revenue-quarterly-vs-monthly.md) | 成長 | 上櫃 5483、3105、3264、6488 月營收年增率；季營收 vs 三個月月營收（otc 頁） | passing | 2026-11-27 | — |
| [Q026](questions/Q026-otc-foreign-ratio-internal.md) | 籌碼 | 上櫃 5483、3105、3264 外資持股比；TPEx qfii 股數／比率／上限內部一致 | passing | 2026-11-27 | — |
| [Q027](questions/Q027-otc-sbl-fee-pressure.md) | 籌碼 | 上櫃 5483、3105、3264 近 3 個月借券費率是否上升 | passing | 2026-11-27 | — |
| [Q028](questions/Q028-otc-institutional-share-of-volume.md) | 籌碼 | 上櫃 5483、3105、3264 法人買賣超占成交量；TPEx 買賣超 ≤ 成交量、均價在漲跌停內 | passing | 2026-11-27 | — |
| [Q029](questions/Q029-otc-dividend-two-sources.md) | 股利 | 上櫃 5483、3105、3264 除息到發放天數；FinMind vs yfinance（上櫃） | failing（C1、C2 刻意保留） | 2026-11-27 | [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（使用者決定保留 FAIL 作提醒） |
| [Q030](questions/Q030-bank-pbr-percentile.md) | 估值 | 銀行股 5880、2886、2892 PBR 近 12 個月百分位；估值收盤 vs 日 K | passing | 2026-11-27 | — |
| [Q031](questions/Q031-otc-dividend-accuracy-tpex.md) | 股利 | 上櫃 5483、3105、3264、6488 現金股利是否逐年提高；FinMind 對照櫃買中心除息結果 | passing | 2026-11-27 | — |
| [Q032](questions/Q032-otc-basic-info-capital.md) | 產業 | 上櫃 5483、3105、3264、6488 掛牌年數、資本額；資本額 vs TPEx 發行股數 | passing | 2026-11-27 | — |
| [Q033](questions/Q033-otc-3264-revenue-accuracy.md) | 成長 | 上櫃 3264 2026 年每月營收是否都年增；月營收與累計營收對照公司公告 | passing | 2026-11-27 | — |
| [Q034](questions/Q034-tsmc-quarterly-accuracy.md) | 成長 | 2330 近 4 季營收年增；季營收與季 EPS 對照台積電財報新聞稿 | passing | 2026-11-28 | — |
| [Q035](questions/Q035-finmind-ttm-eps-vs-mops.md) | 體質 | 2330、2317、2454 年初 TTM EPS 是否改善；FinMind 年度財報 TTM vs MOPS 四季加總 | passing | 2026-11-30 | — |
| [Q036](questions/Q036-tsmc-news-heat.md) | 事件 | 2330 近 3 個月新聞熱度（link 去重）；新聞連結、標題、日期有效 | passing | 2026-11-28 | — |
| [Q037](questions/Q037-foxconn-ytd-eps-accuracy.md) | 成長 | 2317 前三季 EPS 年增；季營收、季 EPS、前三季累計對照法說會 | passing | 2026-11-28 | — |
| [Q038](questions/Q038-market-pbr-5y-vs-taiex.md) | 市場 | 大盤 PBR 近 5 年百分位；5 年估算總市值月變動 vs 加權指數 | passing | 2026-11-28 | — |
| [Q039](questions/Q039-mediatek-q3-accuracy.md) | 成長 | 2454 2026Q3 營收與 EPS 年增；季營收、季 EPS 對照法說會 | passing | 2026-11-28 | — |
| [Q040](questions/Q040-institutional-accuracy-twt38u.md) | 籌碼 | 2330、2317、2454、2882、1101 外資與投信是否對作；法人買賣超對照 TWSE TWT38U／TWT44U | passing | 2026-11-29 | — |
| [Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md) | 估值 | 2330、2317、2454、2882、1101 殖利率 ≥ 3% 且 PBR ≤ 1.5；PER／PBR／殖利率對照 TWSE 個股月查詢 | passing | 2026-11-29 | — |
| [Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md) | 技術 | 2330、2317、2454、2882、1101 近 3 個月是否量縮；日 K 月彙總對照 TWSE 個股月成交資訊 | passing | 2026-11-29 | — |
| [Q043](questions/Q043-finmind-revenue-accuracy.md) | 成長 | 2330、2317 2026/04–09 月營收是否每月年增 > 20%；FinMind 月營收對照公司公告 | passing | 2026-11-29 | — |
| [Q044](questions/Q044-finmind-quarter-eps-accuracy.md) | 體質 | 2330、2317、2454 第三季單季 EPS 是否年增；FinMind 最新一季 EPS 對照公司公布值 | passing | 2026-11-29 | — |
| [Q045](questions/Q045-foreign-ratio-trend-availability.md) | 籌碼 | 2330、2317、2454、2882、1101 外資持股比 6 個月加碼或減碼；raw 可取得、月變動合理、股本（含特別股）對得起來 | passing | 2026-11-29 | — |
| [Q046](questions/Q046-basic-info-listing-isin.md) | 產業 | 上市半導體業掛牌未滿 5 年的占比；上市日、產業別對照 TWSE ISIN | passing | 2026-12-01 | — |
| [Q047](questions/Q047-market-yield-availability.md) | 市場 | 大盤殖利率是否高於近 5 年中位數；raw 可取得、家數穩定、計數自洽 | passing | 2026-11-29 | — |
| [Q048](questions/Q048-sbl-returns-precision.md) | 籌碼 | 2330、2317 近 3 個月完成還券張數是否減少；費率／張數／價格精度、借券天數 = 日期差 | passing | 2026-11-29 | — |
| [Q049](questions/Q049-foreign-flow-vs-price-calendar.md) | 籌碼 | 5 檔取樣日外資買賣超方向 vs 當天漲跌；法人與日 K raw 可取得、交易日曆一致 | passing | 2026-11-29 | — |
| [Q050](questions/Q050-gross-margin-accuracy-reasonableness.md) | 體質 | 2330、2454、2317、1101 毛利率是否高於 8 季平均；三率對照公司公布、季營收變動合理、EPS 與純益率同號 | passing | 2026-11-29 | — |
| [Q051](questions/Q051-ex-dividend-day-reference.md) | 股利 | 5 檔最近一次除息日是否當日填息；FinMind 除息日 vs TWSE X 標記、開盤在參考價 ±10% 內 | passing | 2026-11-29 | — |
| [Q052](questions/Q052-roe-trend-financial-analysis-uniqueness.md) | 體質 | 5 檔 2025 年 ROE 是否提高且 > 15%；年度比率唯一、年度 EPS = 四季加總、比率範圍 | passing | 2026-11-29 | — |
| [Q053](questions/Q053-revenue-mom-two-sources.md) | 成長 | 2330、2317、1402 9 月營收月增率；FinMind 可取得、有效、與 TWSE 完全相同，兩邊月變動合理 | passing | 2026-11-30 | — |
| [Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md) | 股利 | 5 檔近 12 個月現金股利 vs 前 12 個月；yfinance 可取得、有效、除息日 X 標記、參考價合理、PIT | passing | 2026-11-30 | — |
| [Q055](questions/Q055-finmind-operating-margin-precision.md) | 體質 | 2330、2317、2454 近四季營業利益率是否提高；FinMind 精度、範圍、季 EPS = MOPS、MOPS raw 可取得 | passing | 2026-11-30 | — |
| [Q056](questions/Q056-business-items-design-share.md) | 產業 | 上市半導體業登記產品設計業的比例；營業項目可取得、代碼有效、敘述裡的代碼有拆出 | passing | 2026-12-01 | — |
| [Q057](questions/Q057-valuation-implied-roe.md) | 估值 | 5 檔隱含 ROE ≥ 20% 且 PBR ≤ 10；隱含 ROE 合理、對財報 ROE | passing | 2026-11-30 | — |
| [Q058](questions/Q058-yfinance-dividend-accuracy-twt49u.md) | 股利 | 5 檔最近一次現金股利 vs 去年同期；yfinance 金額對照 TWSE TWT49U、精度、唯一 | passing | 2026-11-30 | — |
| [Q059](questions/Q059-otc-valuation-accuracy-peqrystock.md) | 估值 | 上櫃 4 檔 PER 11 月是否修正 > 20%；上櫃估值對照櫃買中心個股查詢 | passing | 2026-11-30 | — |
| [Q060](questions/Q060-otc-daily-quotes-accuracy.md) | 技術 | 上櫃 4 檔一個月跌幅是否超過 25%；上櫃日 K 對照櫃買中心每日收盤行情、量值精度 | passing | 2026-11-30 | — |
| [Q061](questions/Q061-news-heat-availability.md) | 事件 | 2330 取樣日新聞數是否比前 6 個月高 50%；新聞 raw 不可用都是 404、連結有效、日期不超前 | passing | 2026-12-05 | — |
| [Q062](questions/Q062-market-constituents-isin.md) | 市場 | 上市家數一年是否增加 > 3%；大盤總列數對照 TWSE ISIN、取樣日唯一、PIT | passing | 2026-12-05 | — |
| [Q063](questions/Q063-otc-quarterly-accuracy.md) | 成長 | 上櫃 4 檔 2026Q3 EPS 季增或轉弱；上櫃季營收、EPS、毛利率對照公司公布 | passing | 2026-12-05 | — |
| [Q064](questions/Q064-latest-quarter-revenue-freshness.md) | 成長 | 2317、1101、2603 最新一季 EPS 與最新月營收是否年增；最新一季、最新一月都已入庫（freshness）、季營收 vs 三月月營收 | passing | 2026-12-05 | — |
| [Q065](questions/Q065-momentum-bar-record-time.md) | 技術 | 2330、2317、2454 近 20 日漲跌 > 10%；日 K 收盤後才抓（記錄時間 PIT）、月表與當月表重疊日一致、借券 freshness、估值收盤 vs 日 K | passing | 2026-12-05 | — |
| [Q066](questions/Q066-food-industry-business-items.md) | 產業 | 上市食品工業登記食品什貨零售的比例；母體對照 TWSE ISIN、上市櫃基本資料都拿得到、營業項目沒有矛盾重複 | passing | 2026-12-05 | — |
| [Q067](questions/Q067-product-mix-shift-filer-freeze.md) | 產業 | 2303、2412、3711 第一大產品占比三個月變動 > 5pp；申報清單期限後才抓、最新月份入庫、raw found、百分比位數與加總 | passing | 2026-12-05 | [I038](issues/I038-product-revenue-filer-list-frozen-before-deadline.md) |
| [Q068](questions/Q068-dividend-yield-event-freshness.md) | 股利 | 2330、2412、2886 近 12 個月現金殖利率 > 4%；兩條股利路徑最新除息事件夠新（事件母體沒被凍結）、金額位數、公告早於除息 | passing | 2026-12-05 | — |
| [Q069](questions/Q069-yfinance-quarterly-net-income.md) | 成長 | 2330、2454、6488 淨利 TTM 成長＋營業利益率改善；yfinance 季財報 EPS 有值、最新一季 = 期限要的季、千元整數倍、利益率範圍 | failing | 2026-12-05 | [I039](issues/I039-yahoo-dropped-basic-eps-rows.md) |
| [Q070](questions/Q070-foreign-ownership-top20-accuracy.md) | 籌碼 | 3711、1590、6415、2923 外資持股比率三個月變動 > 2pp；持股數與比率對 TWSE 前二十名彙總表（12 列）、資料日 PIT、股數與比率自洽 | passing | 2026-12-05 | — |
| [Q071](questions/Q071-yfinance-net-income-vs-company-reports.md) | 成長 | 2317、2454、6488 2026Q3 單季淨利季增 > 10%；yfinance 單季淨利對公司公布的歸屬母公司淨利、最新一季 PIT、營收 TTM 對 MOPS 四季 | passing | 2026-12-05 | — |
| [Q072](questions/Q072-cht-segment-revenue-accuracy.md) | 產業 | 2412 企業客戶事業群 2026Q3 年增 > 10%；產品別三個月加總對公司公布的事業群季營收（5 列）、每月四個事業群都在、可用日 = 申報期限 | passing | 2026-12-05 | — |
| [Q073](questions/Q073-finmind-ttm-eps-year-start.md) | 成長 | 2330、2317、2882 年初 EPS TTM 年增 > 20%；FinMind 年初快照最新一季 = 前一年 Q3、EPS 對公司公布值（3 個）、TTM 4 季都已公告、完整 | passing | 2026-12-05 | [I040](issues/I040-ttm-float-sum-noise.md) |
| [Q074](questions/Q074-monthly-revenue-company-announcements.md) | 成長 | 2330、2317、2412 10 月營收月增 > 10%；月營收與年增率對公司公告（4＋3 個）、兩個月都入庫、公告日 = 次月 10 日 | draft | — | — |
| [Q075](questions/Q075-delisted-financials-survivorship.md) | 估值 | 2025-06-05 新光金、京城銀、三商壽（之後併購下市）PBR < 1；下市日對證交所公告、下市前每月都有估值（倖存者偏差）、下市後沒有估值 | draft | — | — |
| [Q076](questions/Q076-annual-ratios-eps-margin-cross-source.md) | 體質 | 2330、2412、2603 2025 年 ROE > 15% 且負債比 < 50%；財務分析 EPS 對公司公布值、純益率對四季季報加權、可用日 = 年報期限 | draft | — | — |

## Issues

| ID | 嚴重度 | 維度 | 層級 | 標題 | 狀態 | 發現於 | 修復 commit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [I001](issues/I001-mops-quarterly-financials-ytd.md) | S1 | 一致性 | L1 | mops_quarterly_financials 營收與 EPS 為年初至今累計 | closed | [Q002](questions/Q002-growth-revenue-momentum.md), [Q003](questions/Q003-quality-roe-debt.md) | 指令 5 |
| [I002](issues/I002-point-in-time-look-ahead.md) | S1 | 時點正確性 | L2／L3 設計 | as_of 看得到尚未公布的月營收與季報 | closed（選項 B：as_of＝已公布＋`available_date`） | [Q002](questions/Q002-growth-revenue-momentum.md) | 2026-11-26 |
| [I003](issues/I003-yfinance-dividend-adjusted.md) | S1 | 準確性 | L1＋L0 | dividend_yfinance 現金股利為配股還原值 | closed（2882 與 2330 2007／2008 同日配股為 L0 殘留，[Q005](questions/Q005-income-dividend-consistency.md) C1 保留 FAIL 作提醒） | [Q005](questions/Q005-income-dividend-consistency.md) | 指令 5 |
| [I004](issues/I004-normalized-as-of-from-response.md) | S2 | 完整性 | L5 | 正規化 view 的 as_of 取自回應，失敗列主鍵為 NULL | closed（第二批 8 張以 pin 重建，0 次 HTTP） | [Q001](questions/Q001-valuation-per-percentile.md) | 指令 5、2026-11-26 |
| [I005](issues/I005-otc-valuation-missing.md) | S2 | 完整性 | L1 新上游 | 上櫃股沒有估值資料 | closed（TPEx peQryDate，2007-01-02 起） | [Q001](questions/Q001-valuation-per-percentile.md) | 2026-11-26 |
| [I006](issues/I006-otc-foreign-ownership-missing.md) | S2 | 完整性 | L1 新上游 | 上櫃股沒有外資持股資料 | closed（TPEx qfii，2007-05-02 起） | [Q004](questions/Q004-flow-foreign-institutional.md) | 2026-11-26 |
| [I007](issues/I007-institutional-weekend-no-fallback.md) | S2 | 完整性 | L1 | 法人買賣超取樣日遇假日不回溯 | closed | [Q004](questions/Q004-flow-foreign-institutional.md) | 指令 5、2026-11-26 |
| [I008](issues/I008-financial-analysis-current-year.md) | S4 | 可取得性 | L3 | financial_analysis_year_list 產生當年度 | closed | [Q003](questions/Q003-quality-roe-debt.md) | 指令 5 |
| [I009](issues/I009-mops-quarterly-financial-companies.md) | S2 | 完整性 | L1 | 金融股沒有季財務資料（營益分析表不含金融業） | closed | [Q003](questions/Q003-quality-roe-debt.md)（指令 4 發現） | 指令 5 |
| [I010](issues/I010-t86-failed-day-cached-as-empty.md) | S2 | 完整性 | L1 | TWSE T86 下載失敗被快取成空的交易日（擴及 TPEx、BWIBBU、MI_QFIIS、SBL、STOCK_DAY、MOPS） | closed | [I007](issues/I007-institutional-weekend-no-fallback.md) 重爬（指令 5） | 2026-11-26 |
| [I011](issues/I011-raw-and-normalized-immv-diverge.md) | S3 | 一致性 | L6 | 上游中途失敗時 raw 與正規化 IMMV 拿到不同回應 | closed（§10.5 refresh 流程） | 2026-11-25 重建 | 2026-11-26 |
| [I012](issues/I012-finmind-dividend-window-drops-event.md) | S2 | 準確性 | L1 | FinMind 股利以除息日查詢拿到上一次股利 | closed | [I011](issues/I011-raw-and-normalized-immv-diverge.md) 調查 | 2026-11-26 |
| [I013](issues/I013-mops-product-revenue-legit-pages-as-failure.md) | S3 | 有效性 | L1 | MOPS 產品營收把營收 0 與外國發行人免申報誤判成上游失敗 | closed | retry_failed 殘留 | 2026-11-26 |
| [I014](issues/I014-empty-answers-treated-as-failures.md) | S3 | 有效性 | L1 | yfinance 空結果、上櫃零股日、FinMind 限流殘留的誤判 | closed（seed 範圍見 [I015](issues/I015-company-list-scope-unlisted-codes.md)） | 盤點剩餘不可用列 | 2026-11-26 |
| [I015](issues/I015-company-list-scope-unlisted-codes.md) | S3 | 可取得性 | L4 | company_list 含興櫃／下市代號，兩條股利歷史路徑都對它們發查 | closed（yfinance、FinMind 都改只取上市櫃） | [I014](issues/I014-empty-answers-treated-as-failures.md) 後續 | 2026-11-26 |
| [I016](issues/I016-yfinance-financials-ttm-always-null.md) | S2 | 完整性 | L0＋L3＋L1 | yfinance 季／年財報 TTM 全部 NULL（Yahoo 只留約 5 季，歷史 as_of 凍結成 found=true 空結果） | closed（A：seed 改在最近已過的公告期限取樣；B：窗口外 found=false＋reason；1,331 列刪除、1,540 列重爬，淨利 TTM 0 → 1,334） | [Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md)（指令 7 出題） | `3968dac`（CI rerun 後 8/8） |
| [I017](issues/I017-sbl-window-overlap-duplicates.md) | S2 | 唯一性 | L1／L5 | 借券相鄰取樣的 31 日視窗重疊，同一筆還券紀錄存兩次（多 302 列） | closed（L5 過濾，0 次上游呼叫） | 指令 1 剖析、[Q009](questions/Q009-sbl-fee-pressure.md) | 指令 5、2026-11-27 |
| [I018](issues/I018-finmind-news-duplicates-single-day.md) | S3 | 唯一性 | L0＋L3 | finmind_news 22% 是重複 link，且每月只收取樣日當天 | closed（adapter 依 link 去重＋新增逐日 finmind_news_daily；2330 1,955 → 1,526 列，重複 321 → 0） | 指令 1 剖析 | `a2483b0`＋`ec579ad`（live 測試 override 後 8/8） |
| [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) | S2 | 唯一性／及時性 | L1＋L3＋L0 | 金融股 Q3 期限當天拿不到 Q3，回上一季並凍結（金控 Q1／Q3 期限其實是 60 天） | closed（金控期限 60 天、缺應有季度回 not_yet_published；2882 6 列改期重爬，重複 1 → 0） | 指令 1 剖析、[Q010](questions/Q010-financial-holding-valuation.md) | `d2388ed`（CI 7/8；live-sql 只因 SBL 維護／QFIIS 逾時） |
| [I020](issues/I020-2882-twse-per-eps-vs-mops.md) | S2 | 一致性 | L0＋L7 | 2882 TWSE 隱含 EPS 比 MOPS 近四季低 6–7% | closed（L0：TWSE PER 分母含特別股、分子未扣特別股股利；Q010 C2 改用普通股比例區間，0 違規） | README §12.1、[Q010](questions/Q010-financial-holding-valuation.md) | `0e5b6c0`（CI 8/8） |
| [I021](issues/I021-ohlcv-current-month-frozen.md) | S3 | 及時性 | L3＋流程 | 日 K 當月那一列 insert 當天就凍結 | closed（方案 B：月表只到上個月、當月由 ohlcv_current_day_list 逐日補；11 月 15 列重爬到 11-30） | [Q011](questions/Q011-technical-ma60-volatility.md) | `342edeb`＋`b10a20c`（月初空表的 CI 失敗已修，8/8） |
| [I022](issues/I022-product-revenue-negative-items-dropped.md) | S2 | 完整性 | L1 | MOPS 產品營收的負數項目被 adapter 丟掉，產品合計大於營收淨額（21／180 組） | closed（負數項目保留；21 列重爬，全表 C1 21 → 0） | [Q008](questions/Q008-product-revenue-concentration.md) | `9b26582`（CI 7/8；live-sql 只因 SBL 維護） |
| [I023](issues/I023-mops-revenue-page-truncated.md) | S1 | 完整性 | L0＋L1 | MOPS t21sc03 月營收頁被截斷仍當成完整頁，截斷點後的公司缺 9 月、TTM 跨 13 個月（6 列） | closed（截斷頁記 source error 不進 cache；6 列重爬，重複 3 → 0） | [Q008](questions/Q008-product-revenue-concentration.md) | `99afce1`（CI 7/8；live-sql 只因 SBL 維護／QFIIS 逾時） |
| [I024](issues/I024-dividend-rights-issue-as-event.md) | S3（＋S4） | 有效性 | L1＋L0 | FinMind 股利把增資／減資除權（金額全 0）當成股利事件；dividend 1 列，股利歷史另有 331 個待爬 | closed（方案 B＋A 的 L1：SQL 排除全 0 事件、adapter 不再產生；331 → 0，dividend 刪 1） | [Q014](questions/Q014-cash-dividend-accuracy.md)（指令 7 出題） | `9368763`（CI 8/8） |
| [I025](issues/I025-valuation-drops-report-period.md) | S3 | 完整性 | L1 | company_valuation 丟掉 BWIBBU 的「財報年/季」「股利年度」，PBR 換季跳動與 [I020](issues/I020-2882-twse-per-eps-vs-mops.md) 的 EPS 基準無法驗證 | closed（constituent 與 company_valuation 加財報年/季、股利年度；1,798 列重爬，正規化以 pin 重建 0 HTTP） | [Q016](questions/Q016-valuation-pbr-percentile.md)（指令 7 出題） | `13b15a3`（CI rerun 後 8/8） |
| [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md) | S1 | 準確性 | L0 | yfinance 上櫃股利錯值（5483 2023-01-12 記 5.57、實際 3.20）與缺事件（3264 2023-06-20） | closed（使用者選方案 C：只寫進已知限制；Q029 C1、C2 保留 FAIL 作提醒） | [Q029](questions/Q029-otc-dividend-two-sources.md) | `4c41dfc`（CI 8/8 全綠） |
| [I027](issues/I027-ttm-without-contiguity-check.md) | S1 | 一致性 | L1＋L0 | TTM 取最近 N 個有資料的期、不檢查連續：FinMind 季財報 2 列跨 5 季；[I023](issues/I023-mops-revenue-page-truncated.md) 月營收 TTM 錯值也是同一機制 | closed（季／月 TTM 不連續回 NULL；Q035 C6 0 違規） | [Q035](questions/Q035-finmind-ttm-eps-vs-mops.md)（指令 7 出題） | `2991947`（CI 7/8；live-sql 只因 TWSE SBL 維護失敗） |
| [I028](issues/I028-company-list-only-ic-chain-members.md) | S2 | 完整性 | L3＋L0 | company_list 的母體只有產業鏈平台收錄的公司，上市 100 家、上櫃 31 家永遠進不了管線（含 3661、6415） | closed（listed_company_list 根節點 seed＋company_list 就地取聯集；母體多 132 家，Q046 C5 10 → 0） | [Q046](questions/Q046-basic-info-listing-isin.md)（指令 7） | `f75ea4c`（CI：live-sql／upstream 只有 TWSE 逾時、TPEx 525；新 view 通過） |
| [I029](issues/I029-business-item-code-in-description.md) | S3 | 完整性 | L1＋L0 | 經濟部把營業項目代碼寫在說明欄時 adapter 當成文字敘述，6695 少 6 個代碼 | closed（6695 拆出 6 個代碼，Q056 C2 0 違規） | [Q056](questions/Q056-business-items-design-share.md)（指令 7 出題） | — |
| [I030](issues/I030-mopsov-tls-rsa-only.md) | S2 | 可取得性 | L0＋L1 | mopsov.twse.com.tw 只接受 RSA 金鑰交換的 AES256-GCM-SHA384，Python 預設 cipher 握手失敗，所有 MOPS 舊站 adapter 拿不到資料（pop 0 列被凍結） | closed（`app/mops_tls.py` 共用 TLS context） | 指令 5 前置條件（修 I023 前 curl 對照） | `537acfe`（CI 8/8 通過） |
| [I031](issues/I031-gcis-empty-body-as-error.md) | S3 | 有效性 | L1＋L0 | 經濟部商工 API 對外國註冊公司回 200 空 body，adapter 記成 GCIS 錯誤（99 家營業項目帶 source_errors） | closed（空 body／空清單改帶 registry_status；GCIS 錯誤 99 → 0） | [I028](issues/I028-company-list-only-ic-chain-members.md) 重爬、[Q056](questions/Q056-business-items-design-share.md) | `44a8d7f`（CI 6/8；只有 TWSE 逾時） |
| [I032](issues/I032-pit-no-known-time-product-revenue-financial-analysis.md) | S2 | 時點正確性 | L3＋L5 | product_revenue 與 financial_analysis 沒有公告時點；product_revenue 的 raw 以營收月 1 號當 as_of（前視約 40 天） | closed（兩張表加 available_date＝公告期限，pin 重建 0 HTTP；Q008 C6、Q052 C5） | 指令 9 PIT 稽核（2026-12-01） | `e9ef8e3`（CI 8/8） |
| [I033](issues/I033-market-valuation-uses-current-shares.md) | S1 | 時點正確性 | L1＋L0 | 大盤估值用現行上市清單與實收資本額算歷史市值權重：之後下市的股票被排除（2017 年 54／896），其餘以今天的股數加權 | closed（股數改用當天 MI_QFIIS；115 列重爬，排除家數 54 → 0，Q006 C6） | 指令 9 PIT 稽核 K4 | `3bade7a`（CI 8/8） |
| [I034](issues/I034-population-survivorship-and-current-attributes.md) | S2 | 完整性／時點正確性 | L0＋L3 | 個股母體只有現行上市櫃公司（存活者偏差），產業別、名稱、股數只有現在的值 | closed（A＋C：`delisted_company_list`＋adapter 退回查已下市名單，市場資料 5 個 seed 補爬 124 家 2017-05 起；財報類上游已移除下市公司，只能揭露） | 指令 9 PIT 稽核 K4 | `431bfb0`、`3e373e1`（CI 8/8） |
| [I035](issues/I035-record-time-not-stored-backfill.md) | S3 | 時點正確性 | L3＋流程 | 沒有記錄第一次抓取時間，歷史列幾乎全是回填（上游現在的版本，可能含事後更正） | closed（`job_control.fetch_record` 記第一次抓取與改版次數，K3 改讀、K3b 報警；回填列無法補救，cron 待使用者決定） | 指令 9 PIT 稽核 K3 | `13c7c0f`（CI 8/8，重跑 2 個上游失敗：TPEx DNS、MOPS 504） |
| [I036](issues/I036-implied-eps-vs-share-count-change.md) | S3 | 一致性 | L0＋L7 | 股本變動時 TWSE／TPEx PER 反推的 EPS（期末股數）低於公告 EPS（加權平均股數）：6488 差 4.9%，Q001 C6 3 列 | closed（Q001 C6 改成股數變動區間、Q010 C2 合併同一寫法；補爬 foreign_ownership 113 列，舊規則 6 列 → 0） | 第 52 輪回歸（Q001 C6） | `e73be8e`（CI 8/8） |
| [I037](issues/I037-mi-qfiis-today-empty-body-frozen.md) | S2 | 可取得性 | L1＋L0 | 取樣日是今天而且不是交易日時，TWSE MI_QFIIS 回空 body，adapter 當成封鎖頁回 502，上市股外資持股凍結成 NULL | diagnosed | [Q010](questions/Q010-financial-holding-valuation.md)（第 53 輪補爬） | — |
| [I038](issues/I038-product-revenue-filer-list-frozen-before-deadline.md) | S2 | 完整性 | L3＋L0 | 產品營收申報清單 scope 上限是當月，期限（次月 10 日）前抓到的清單只有部分公司（12-05 打 11511 上市 13 家、10 月 143 家），IMMV 凍結後晚申報的公司永遠缺 | diagnosed | [Q067](questions/Q067-product-mix-shift-filer-freeze.md)（出題） | — |
| [I039](issues/I039-yahoo-dropped-basic-eps-rows.md) | S2 | 完整性 | L0＋L1 | Yahoo 季財報對台股拿掉「Basic EPS」列（12-01 時還有），yfinance 路徑的最新一季 EPS、EPS TTM、`latest_quarter_date` 全部 NULL；`earnings_history.epsActual` 仍有最近 4 季 | diagnosed | [Q069](questions/Q069-yfinance-quarterly-net-income.md)（出題） | — |
| [I040](issues/I040-ttm-float-sum-noise.md) | S4 | 精確性 | L1 | EPS TTM 是 4 季 float 直接 `sum()`，沒有捨入到來源的 2 位小數：`raw_yearly_financials` 6 列中 3 列帶浮點雜訊（`13.709999999999999`）；yfinance 路徑同一寫法（目前 NULL，I039） | diagnosed | [Q073](questions/Q073-finmind-ttm-eps-year-start.md)（執行） | — |

## 維度矩陣（pop 表 × DAMA 維度）

格子寫斷言結果與出處（README §6.4），同一格可列多個斷言，不保證列出所有斷言。`N/A` 是該維度對這張表不適用（例：沒有時間序列的主檔沒有及時性、文字欄位沒有精確性、沒有權威來源可比的內容沒有準確性）；`market_valuation_summary` 的精確性 N/A：市值、本益比等是 adapter 加總算出的估算值，沒有上游公布的位數可比（2026-11-30），不計入 `DATA_QUALITY_DIMENSIONS.md` §4 的覆蓋率分母；判斷錯了就改回 `—`（盲區）。`(d)` 是 draft 出題時的試跑結果；`剖析` 與官網抽查不是斷言結果。推導欄位互推不算（Q001-C3 已於 2026-11-29 改成只驗範圍；Q005-C3 不算）。全表調查結果另見 §7.5 剖析基線及 issue；不混入題目窗口內的結果。

| pop 表 | 策略 | 完整 | 唯一 | 及時 | 時點正確 | 有效 | 準確 | 一致 | 精確 | 可取得 | 合理 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `company_valuation` | 估值 | Q001-C1 ✓；Q016-C1 ✓；Q041-C2 ✓；Q057-C3 ✓；Q059-C2 ✓；Q010-C1 ✓；Q075-C2(d，未爬；下市前每月都有，倖存者偏差) | Q016-C3 ✓；Q059-C3 ✓ | Q001-C5 ✓；Q057-C4 ✓ | Q041-C4 ✓；Q059-C4 ✓；Q075-C3 ✓(d) | Q001-C3 ✓；Q010-C5 ✓ | Q041-C1 ✓（15 列）；Q059-C1 ✓（上櫃 12 列） | Q001-C4 ✓；Q001-C6 ✓（股數區間，[I036](issues/I036-implied-eps-vs-share-count-change.md) 修後）；Q010-C2 ✓（74 組，[I020](issues/I020-2882-twse-per-eps-vs-mops.md) 改寫後）；Q057-C2 ✓（對財報 ROE 14 組） | Q041-C3 ✓（全表） | Q001-C2 ✓ | Q057-C1 ✓（全表）；Q016-C6 ✓（全表，同財報基準 995 組） |
| `market_valuation_summary` | 市場 | Q006-C1、C2 ✓；Q047-C2 ✓；Q062-C4 ✓ | 剖析；Q023-C3 ✓；Q062-C2 ✓（全表） | Q006-C5 ✓ | Q006-C6 ✓（全表，PIT：當天股數）；Q062-C3 ✓（全表） | Q006-C3 ✓；Q047-C4 ✓（全表） | Q062-C1 ✓（家數對 ISIN 1,087） | Q006-C4 ✓（只驗量級） | N/A | Q047-C1 ✓ | Q023-C2 ✓（對加權指數）；Q047-C3 ✓（全表） |
| `monthly_revenue_twse` | 成長 | Q002-C1 ✓；Q074-C3(d，未爬) | Q013-C3 ✓；Q002-C7 ✓（全表） | Q064-C1 ✓ | Q002-C3 ✓；Q013-C4 ✓；Q074-C4 ✓(d) | Q021-C5 ✓ | Q021-C1、C2 ✓；Q033-C1、C2 ✓；Q074-C1、C2(d，未爬；公司公告 4＋3 個) | Q002-C5、C6 ✓；Q013-C2 ✓ | Q013-C5 ✓ | Q002-C2 ✓ | Q053-C4 ✓(d，全表) |
| `monthly_revenue` | 成長 | Q013-C1 ✓；Q043-C2 ✓；Q053-C6 ✓ | Q013-C3 ✓；Q043-C3 ✓（全表） | Q043-C4 ✓（全表） | Q013-C4 ✓ | Q053-C2 ✓（全表） | Q043-C1 ✓（6 列） | Q013-C2 ✓（16 列）；Q053-C5 ✓（完全相等） | Q013-C5 ✓ | Q053-C1 ✓（全表） | Q053-C3 ✓（全表） |
| `mops_quarterly_financials` | 成長 | Q012-C3 ✓；Q007-C1 ✓；Q034-C4 ✓；Q039-C3 ✓；Q050-C4 ✓；Q063-C2 ✓ | Q012-C4 ✓；Q010-C3 ✓（[I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) 修後）；Q034-C5 ✓；Q039-C4 ✓；Q063-C3 ✓ | Q064-C2 ✓ | Q002-C4 ✓；Q063-C4 ✓；Q010-C4 ✓ | Q007-C5 ✓ | Q012-C2 ✓（8 列）；Q034-C1、C2、C3 ✓；Q037-C1、C2 ✓；Q039-C1、C2 ✓；Q050-C1 ✓（三率 7 個）；Q063-C1 ✓（上櫃 5 個值） | Q002-C5、Q003-C4 ✓；Q001-C6 ✓；Q050-C3 ✓（全表） | Q012-C5 ✓ | Q055-C4 ✓ | Q050-C2 ✓（全表） |
| `financial_quarterly_yfinance` | 成長 | Q069-C1 ✗（[I039](issues/I039-yahoo-dropped-basic-eps-rows.md)，5／5 列 EPS NULL） | Q069-C3 ✓（全表） | Q069-C2 ✓ | Q007-C4 ✓；Q071-C2 ✓ | Q069-C4 ✓（全表） | Q071-C1 ✓（公司公布母公司淨利 3 列） | Q007-C3 ✓；Q071-C3 ✓（營收 TTM 對 MOPS 3 列） | Q069-C5 ✓（全表） | Q007-C2 ✓（[I016](issues/I016-yfinance-financials-ttm-always-null.md) 修後，只看 found=true） | Q069-C6 ✓（全表） |
| `financial_yearly_yfinance` | 體質 | 剖析 | Q069-C3 ✓（全表） | 剖析 | — | Q069-C4 ✓（全表） | — | — | — | Q007-C2 ✓（年表目前 0 列可比對） | — |
| `financial_analysis` | 體質 | Q003-C1 ✓；Q012-C3 ✓；Q052-C4 ✓；Q076-C4(d，未爬) | 剖析；Q052-C1 ✓（全表） | Q019-C5 ✓ | Q052-C5 ✓（全表，I032）；Q076-C3(d，未爬) | Q003-C3 ✓；Q019-C4 ✓；Q052-C3 ✓（全表） | Q012-C1 ✓（9 列）；Q076-C1(d，未爬；公司公布 EPS 2412、2603) | Q003-C4 ✓；Q019-C3 ✓；Q052-C2 ✓（全表 84 組）；Q057-C2 ✓；Q076-C2(d，未爬；純益率對季報加權) | Q012-C5 ✓ | Q003-C2 ✓ | Q019-C2 ✓ |
| `raw_yearly_financials`（FinMind，無正規化表） | 體質 | Q035-C1 ✓；Q044-C2 ✓；Q055-C5 ✓；Q073-C4 ✓ | Q044-C3 ✓（全表） | Q073-C1 ✓ | Q035-C3 ✓；Q073-C3 ✓ | Q044-C4 ✓（全表） | Q044-C1 ✓（6 列）；Q073-C2 ✓（公司公布 EPS 3 個） | Q035-C2、C5、C6 ✓（C6 全表）；Q055-C3 ✓（24 組） | Q055-C1 ✓（全表，單季）；[I040](issues/I040-ttm-float-sum-noise.md)（TTM 3／6 沒捨入，不在斷言內） | Q035-C4 ✓ | Q055-C2 ✓（全表） |
| `dividend` | 股利 | Q005-C2 ✓；Q020-C1 ✓；Q014-C3、C6 ✓；Q031-C2 ✓；Q051-C3 ✓ | Q020-C5 ✓；Q014-C4 ✓；Q031-C3 ✓ | Q068-C1 ✓ | Q020-C3 ✓；Q031-C4 ✓；Q068-C4 ✓（10 個事件） | Q014-C5 ✓（[I024](issues/I024-dividend-rights-issue-as-event.md) 修後）；Q051-C4 ✓（全表） | Q014-C1 ✓（27 列）；Q031-C1 ✓ | Q005-C1 ✗（使用者決定保留，[I003](issues/I003-yfinance-dividend-adjusted.md)）；Q051-C1 ✓（59 個事件） | Q068-C3 ✓（全表） | Q005-C4 ✓ | Q051-C2 ✓（全表） |
| `dividend_yfinance` | 股利 | Q014-C3 ✓；Q029-C1 ✗（[I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)，缺 1 筆）；Q054-C6 ✓；Q058-C2 ✓（18 個事件） | Q014-C4 ✓；Q029-C5 ✓；Q058-C4 ✓（全表） | Q068-C2 ✓ | Q054-C5 ✓（全表） | Q054-C2 ✓（全表） | Q014-C2 ✓（上市 27 列）；Q058-C1 ✓（上市 18 個事件） | Q005-C1 ✗（[I003](issues/I003-yfinance-dividend-adjusted.md) 殘留）；Q029-C2 ✗（[I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)）；Q054-C3 ✓（60 個事件） | Q058-C3 ✓（全表）；Q068-C3 ✓（全表） | Q054-C1 ✓（全表） | Q054-C4 ✓（全表） |
| `institutional_net_buy_sell` | 籌碼 | Q004-C1 ✓；Q015-C1 ✓；Q040-C2 ✓ | 剖析；Q015-C4 ✓；Q040-C3 ✓ | Q015-C5 ✓ | Q040-C4 ✓ | Q018-C4 ✓ | Q040-C1 ✓（15 列） | Q004-C2 ✓；Q049-C3 ✓（全表） | Q015-C6 ✓ | Q049-C2 ✓ | Q018-C2 ✓ |
| `foreign_ownership` | 籌碼 | Q004-C3 ✓；Q045-C2 ✓ | 剖析；Q015-C4 ✓ | Q015-C5 ✓；Q045-C4 ✓ | Q070-C2 ✓ | Q004-C4 ✓ | Q070-C1 ✓（TWSE 前二十名 12 列） | Q015-C2、C3 ✓；Q045-C5 ✓；Q070-C3 ✓ | Q015-C6 ✓ | Q045-C1 ✓ | Q045-C3 ✓；Q070-C4 ✓（全表） |
| `sbl_history` | 籌碼 | Q009-C3 ✓；Q048-C3 ✓ | Q009-C1 ✓ | Q065-C2 ✓ | Q048-C4 ✓（全表） | Q009-C5 ✓ | — | Q009-C2 ✓；Q048-C2 ✓（全表） | Q048-C1 ✓（全表） | Q009-C4 ✓ | Q009-C6 ✓ |
| `ohlcv_daily` | 技術 | Q011-C1 ✓；Q042-C2 ✓；Q049-C4 ✓；Q060-C3 ✓ | Q011-C2 ✓；Q042-C3 ✓ | Q011-C6 ✓（I021 修後讀兩張表） | Q065-C1 ✓（141 根，fetch_record） | Q018-C4 ✓；Q042-C4 ✓（全表） | Q042-C1 ✓（30 列）；Q060-C1 ✓（上櫃 12 列） | Q001-C4 ✓；Q011-C5 ✓；Q018-C3 ✓；Q060-C4 ✓ | Q011-C3 ✓；Q060-C2 ✓（上櫃量值 ≤ 500） | Q049-C1 ✓ | Q011-C4 ✓ |
| `chain_info_list` | 產業 | Q017-C1 ✓；Q022-C1 ✓ | Q017-C3 ✓；Q022-C3 ✓ | N/A | N/A | Q022-C4 ✓ | N/A | Q022-C2 ✓（872 家） | N/A | Q008-C4 ✓ | N/A |
| `company_basic_info_list` | 產業 | Q017-C1 ✓；Q046-C2 ✓（全表）；Q046-C5 ✓（[I028](issues/I028-company-list-only-ic-chain-members.md) 修後 96／96） | Q046-C3 ✓（全表） | N/A | N/A | Q017-C4 ✓ | Q046-C1 ✓（12 列）；Q066-C1 ✓（食品工業 24 家對 ISIN） | Q017-C2 ✓（5 列）；Q045-C5 ✓ | N/A | 依賴鏈；Q066-C2 ✓（1,988 家） | Q017-C5 ✓；Q046-C4 ✓（全表） |
| `company_business_items` | 產業 | 剖析；Q056-C1 ✓（[I031](issues/I031-gcis-empty-body-as-error.md) 修後）；Q056-C2 ✓（I029 修好後）；Q066-C4 ✓ | 剖析（上游重複，合法）；Q066-C3 ✓ | N/A | N/A | Q056-C3 ✓（全表）；Q066-C5 ✓（全表） | N/A | N/A | N/A | Q008-C4 ✓；Q056-C4 ✓（I031 修後） | N/A |
| `product_revenue` | 產業 | Q067-C1 ✓（全表申報清單，I038 未修，crawl 只補期限已過的月）；Q072-C2 ✓ | Q008-C5 ✓ | Q067-C2 ✓ | Q008-C6 ✓（全表，I032）；Q072-C3 ✓ | Q008-C2 ✓ | Q072-C1 ✓（2412 事業群季營收 5 列） | Q008-C1 ✓（[I022](issues/I022-product-revenue-negative-items-dropped.md) 修後）；C3 ✓ | Q067-C4 ✓（全表） | Q067-C3 ✓ | Q067-C5 ✓（全表） |
| `finmind_news` | 事件 | Q036-C1 ✓；Q061-C4 ✓ | Q036-C5 ✓（全表，含 finmind_news_daily） | Q036-C3 ✓ | Q061-C3 ✓（全表） | Q036-C2 ✓；Q061-C2 ✓（全表） | N/A | N/A | N/A | 剖析；Q061-C1 ✓（全表；清空後本次無不可用列） | N/A |

其他範圍的觀察（不計入斷言通過率）：`raw_yearly_financials` 全表 2 列 TTM 季度不連續（[I027](issues/I027-ttm-without-contiguity-check.md)）已在 2026-11-30 修好，Q035-C6 改成全表守住；`dividend_yfinance` 上櫃 TPEx 抽查有 2 筆錯（[I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)）。`monthly_revenue_twse` 的 3 組重複（[I023](issues/I023-mops-revenue-page-truncated.md)）已在 2026-11-30 重爬歸零；`finmind_news` 的重複（[I018](issues/I018-finmind-news-duplicates-single-day.md)）見下方剖析基線。其他通過的官網抽查見 [Q008](questions/Q008-product-revenue-concentration.md)、[Q009](questions/Q009-sbl-fee-pressure.md)、[Q011](questions/Q011-technical-ma60-volatility.md)、[Q013](questions/Q013-monthly-revenue-two-sources.md)、[Q017](questions/Q017-basic-info-capital-listing.md)、[Q019](questions/Q019-liquidity-ratios-internal.md) 的 run。
## 剖析基線（§7.5，2026-11-27 建立）

全空欄位與實體重複全部列出；部分空值同一張表、同一原因的欄位合併成一行。

| pop 表 | 欄位或實體鍵 | 現況 | 分類 | 依據 |
| --- | --- | --- | --- | --- |
| `financial_quarterly_yfinance` | `eps_ttm`（0.1%）、`net_income_ttm`（86.6%）、`revenue_ttm`（86.3%） | 部分空值 | 合法（L0，[I016](issues/I016-yfinance-financials-ttm-always-null.md) closed） | 2026-12-01 修後：EPS TTM 只有單獨公告 Q4 EPS 的公司有（Yahoo 沒有多數台股的 Q4 EPS，`reason: eps_not_reported_on_yahoo`）；`financial_yearly_yfinance` 目前 0 列（2026-03-31 已出 Yahoo 窗口，2027-03-31 起） |
| `financial_quarterly_yfinance` | `latest_quarter_eps`（99.7%） | 部分空值 | 合法 | 修前 48.9%；剩下 4 列是 Yahoo 沒收錄的公司。**2026-12-05 起 Yahoo 拿掉台股 EPS 列，新爬的列 0%（[I039](issues/I039-yahoo-dropped-basic-eps-rows.md)，不是合法空值）** |
| `financial_yearly_yfinance` | `latest_quarter_*`（99.7%） | 部分空值 | 合法 | 2 檔 Yahoo 未收錄（[I014](issues/I014-empty-answers-treated-as-failures.md)） |
| `company_valuation`、`financial_analysis` | `reason` | 0% 非空 | 結構性 | 只有 found=false 才有值（`app/valuation_source.py` 551 行），正規化表的列都是成功的回應 |
| `dividend_yfinance` | `cash_payment_date`、`stock_ex_dividend_date`、`announcement_date` | 0% 非空 | 結構性 | 共用轉換 `_dividend_row_to_event`（`app/service.py`）讀 FinMind 的鍵名，yfinance 的列沒有這三個欄位 |
| `company_valuation` | `per`、`eps_ttm`（90.6%） | 部分空值 | 合法 | 虧損期間 TWSE 不給 PER（[Q001](questions/Q001-valuation-per-percentile.md) 已知限制） |
| `dividend` | `cash_ex_dividend_date`（98.3%）、`cash_payment_date`（86.7%）、`stock_ex_dividend_date`（6.7%） | 部分空值 | 合法 | 只有股票股利的年份沒有現金除息日（rule 17 的例子）；多數年份沒有股票股利 |
| `financial_analysis` | 全部比率欄位（90.6–94.8%） | 部分空值 | 合法 | 15 列該年度沒有年報（404）；週轉率類 92% 是金融業沒有存貨／應收（[I009](issues/I009-mops-quarterly-financial-companies.md) 同類） |
| `foreign_ownership` | `china_investment_limit_ratio_pct`（37.5%） | 部分空值 | 結構性 | TPEx 來源沒有這欄（`app/foreign_ownership_source.py` 221 行） |
| `foreign_ownership` | `change_reason`、`last_change_date`（83.0%） | 部分空值 | 合法 | 沒有異動紀錄的股票 |
| `institutional_net_buy_sell` | `foreign_dealers_net_buy_sell`（45.6%） | 部分空值 | 結構性 | 2018-01 以前的取樣沒有外資自營欄（[Q004](questions/Q004-flow-foreign-institutional.md) C2） |
| `institutional_net_buy_sell` | `dealers_proprietary_*`、`dealers_hedge_*`（68.7%） | 部分空值 | 結構性 | 2014-12 以前沒有自營商自行／避險拆分 |
| `institutional_net_buy_sell` | `trade_date` 等 9 欄（94.9%，27 列） | 部分空值 | **待查** | 8 檔小型股 2012–2017 的取樣，raw `found=true` 但沒有該股的列；可能是當天無法人交易，也可能是 [I010](issues/I010-t86-failed-day-cached-as-empty.md) 殘留 |
| `monthly_revenue_twse` | `latest_month_yoy_pct`（85.1%）、`ttm_value`（86.4%）、`ttm_yoy_pct`（71.5%） | 部分空值 | 合法為主，部分**待查** | 一半落在各股窗口起點後 12／24 個月內（沒有前期可比）；其餘 36 列 YoY、69 列 TTM YoY 待查 |
| `mops_quarterly_financials` | `revenue_millions`、毛利率等（96.3%）；其他欄位 99.7% | 部分空值 | 合法 | 金融業沒有這些科目（[I009](issues/I009-mops-quarterly-financial-companies.md)）；1 列是 8463 上市前 |
| `ohlcv_daily` | `open`／`high`／`low`／`close`（99.9%） | 部分空值 | 合法 | 無成交日 |
| `ohlcv_daily` | `change`（99.5%） | 部分空值 | 結構性 | 除權息日 TWSE 標 `X`，解析成 NULL（README §7.1） |
| `sbl_history` | `completion_close_price`（92.1%） | 部分空值 | 結構性 | 全部是 2005–2012 的紀錄，早期 t13sa870 沒有這欄 |
| `finmind_news` | `(stk_code, as_of, link)` | 0（2026-12-01 前 321 組、多 431 列） | 缺陷 [I018](issues/I018-finmind-news-duplicates-single-day.md)，closed | 上游同一份回應就重複；adapter 改成依 link 留最新一列。跨取樣日同一 link（CMoney 個股概覽）是合法的 |
| `sbl_history` | 7 欄實體鍵，跨 as_of | 0（2026-11-27 前 290 組、多 302 列） | 已修 [I017](issues/I017-sbl-window-overlap-duplicates.md) | 31 日視窗重疊；正規化 SQL 只留 `(as_of − 1 個月, as_of]` |
| `sbl_history` | 同上，同一 as_of 內 | 325 組、多 445 列 | 合法（上游如此） | 上游沒有交易序號，條件相同的多筆合約無法分辨 |
| `company_business_items` | `(stock_id, code)` | 261 組、多 263 列 | 合法（上游如此） | seed 沒有重複代號，重複來自經濟部清單；用到時去重 |
| `mops_quarterly_financials` | `(stk_code, fiscal_year, quarter)` | 0（2026-11-27 起 1 組，2026-11-30 修後 0） | 缺陷 [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md)，closed | 2882 2026Q2 在 Q3 期限被凍結；金控改用 60 天期限取樣 |
| `monthly_revenue_twse` | `(stk_code, latest_month_label)` | 0（2026-11-27 第 1 輪起 3 組，2026-11-30 重爬後 0） | 缺陷 [I023](issues/I023-mops-revenue-page-truncated.md)，closed | MOPS 9 月彙總頁被截斷，as_of 2026-10-10 回 8 月；Q002-C7 全表守住 |

## 品質趨勢（每次盤點一行）

| 日期 | raw 平均 usable%（可取得） | 最低三個 raw（usable%） | 全空欄位數（完整） | 實體重複列數（唯一） | 新開／關閉 issue |
| --- | --- | --- | --- | --- | --- |
| 2026-11-25 | 86.1（23 個 json 欄位） | `raw_monthly_revenue` 0.0（僅 1 列）、`raw_sbl_history` 40.8、`raw_finmind_news` 72.6 | — | — | 指令 3 新開 [I001](issues/I001-mops-quarterly-financials-ytd.md)–[I008](issues/I008-financial-analysis-current-year.md) |
| 2026-11-25（指令 6 回歸） | 85.9 | `raw_monthly_revenue` 0.0、`raw_sbl_history` 46.5、`raw_finmind_news` 72.6 | — | — | 指令 4 開 [I009](issues/I009-mops-quarterly-financial-companies.md)、指令 5 開 [I010](issues/I010-t86-failed-day-cached-as-empty.md)；關閉 [I001](issues/I001-mops-quarterly-financials-ytd.md)、[I008](issues/I008-financial-analysis-current-year.md)、[I009](issues/I009-mops-quarterly-financial-companies.md)。回歸：passing 的 [Q003](questions/Q003-quality-roe-debt.md) 4／4 PASS。平均略降是因補爬新增了 [I005](issues/I005-otc-valuation-missing.md) 的上櫃估值 NULL 列 |
| 2026-11-26（重建＋重試） | 90.9 | `raw_monthly_revenue` 0.0（僅 1 列 FinMind seed）、`raw_finmind_news` 72.6（26 列為 404，無新聞）、`raw_sbl_history` 77.0（85 列為 404） | — | — | 開 [I011](issues/I011-raw-and-normalized-immv-diverge.md)、[I012](issues/I012-finmind-dividend-window-drops-event.md)；關閉 [I002](issues/I002-point-in-time-look-ahead.md)、[I003](issues/I003-yfinance-dividend-adjusted.md)、[I005](issues/I005-otc-valuation-missing.md)、[I006](issues/I006-otc-foreign-ownership-missing.md)、[I007](issues/I007-institutional-weekend-no-fallback.md)、[I010](issues/I010-t86-failed-day-cached-as-empty.md)、[I011](issues/I011-raw-and-normalized-immv-diverge.md)、[I012](issues/I012-finmind-dividend-window-drops-event.md)。[Q001](questions/Q001-valuation-per-percentile.md)–[Q004](questions/Q004-flow-foreign-institutional.md) 全 PASS，[Q005](questions/Q005-income-dividend-consistency.md) 只剩刻意保留的 C1 |
| 2026-11-26（[I004](issues/I004-normalized-as-of-from-response.md)、[I013](issues/I013-mops-product-revenue-legit-pages-as-failure.md)、[I014](issues/I014-empty-answers-treated-as-failures.md) 後） | 95.4 | `raw_finmind_news` 72.6（404，無新聞）、`raw_sbl_history` 77.0（404，無借券）、`raw_company_info` 82.3（187 檔興櫃／下市代號） | — | — | 開並關閉 [I013](issues/I013-mops-product-revenue-legit-pages-as-failure.md)、[I014](issues/I014-empty-answers-treated-as-failures.md)；[I004](issues/I004-normalized-as-of-from-response.md) 關閉。剩下的不可用列都是合法無資料 |
| 2026-11-26（[I015](issues/I015-company-list-scope-unlisted-codes.md) 後） | 96.0 | `raw_finmind_news` 72.6（404，無新聞）、`raw_sbl_history` 77.0（404，無借券）、`raw_company_info` 82.3（187 檔興櫃／下市代號，判定上市櫃的那一步，保留） | — | — | 開並關閉 [I015](issues/I015-company-list-scope-unlisted-codes.md)：`raw_dividend_history_yfinance` 85.4 → 100（seed 改 `company_basic_info_list`）。FinMind 那條路依使用者決定也只留上市櫃（514 → 423 列，移除 70 家非上市櫃公司的股利歷史） |
| 2026-11-26（指令 7） | 96.0 | `raw_finmind_news` 72.6、`raw_sbl_history` 77.0、`raw_company_info` 82.3（皆為已知的合法無資料） | — | — | 執行 [Q005](questions/Q005-income-dividend-consistency.md)（補爬 FinMind 9 個事件，C1 新增 1 筆 2882 L0 違規，非退化）；出 [Q006](questions/Q006-market-per-percentile.md)–[Q008](questions/Q008-product-revenue-concentration.md)；開 [I016](issues/I016-yfinance-financials-ttm-always-null.md)（S2，diagnosed）。注意：`raw_*_financials_yfinance` 的 100% 是假象（found=true 空結果，[I016](issues/I016-yfinance-financials-ttm-always-null.md)） |
| 2026-11-27（指令 7，第一次維度剖析） | 96.0 | `raw_finmind_news` 72.6、`raw_sbl_history` 77.0、`raw_company_info` 82.3（皆為已知的合法無資料） | 13（8 個 [I016](issues/I016-yfinance-financials-ttm-always-null.md)、5 個結構性） | 997（缺陷：`finmind_news` 431、`sbl_history` 跨 as_of 302、`mops_quarterly_financials` 1；合法：`company_business_items` 263。另有借券同 as_of 445 列未計入，列為合法） | 執行 [Q006](questions/Q006-market-per-percentile.md)（passing）；出 [Q009](questions/Q009-sbl-fee-pressure.md)–[Q011](questions/Q011-technical-ma60-volatility.md)；開 [I017](issues/I017-sbl-window-overlap-duplicates.md)–[I021](issues/I021-ohlcv-current-month-frozen.md)（全部 diagnosed） |
| 2026-11-27（第 1 輪指令 7） | 96.0 | `raw_finmind_news` 72.6、`raw_sbl_history` 77.0、`raw_company_info` 82.3（皆為已知的合法無資料） | 13（不變） | 698（`sbl_history` 跨 as_of 302 → 0，[I017](issues/I017-sbl-window-overlap-duplicates.md) 修好；本輪補爬後 `monthly_revenue_twse` 新增 3 組，下一輪剖析會報） | 執行 [Q008](questions/Q008-product-revenue-concentration.md)（failing）；開 [I022](issues/I022-product-revenue-negative-items-dropped.md)（S2）、[I023](issues/I023-mops-revenue-page-truncated.md)（S1），都已 diagnosed |
| 2026-11-27（第 2 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（新增 `monthly_revenue_twse` 3 組，[I023](issues/I023-mops-revenue-page-truncated.md)） | 執行 [Q009](questions/Q009-sbl-fee-pressure.md)（passing）；沒有新 issue |
| 2026-11-27（第 3 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q011](questions/Q011-technical-ma60-volatility.md)（passing）；出 [Q014](questions/Q014-cash-dividend-accuracy.md)；開 [I024](issues/I024-dividend-rights-issue-as-event.md)（S3＋S4） |
| 2026-11-27（第 4 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q012](questions/Q012-annual-eps-accuracy.md)（passing，第一個 accuracy 通過）；出 [Q015](questions/Q015-flow-foreign-ratio-internal.md)；沒有新 issue |
| 2026-11-27（第 5 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q015](questions/Q015-flow-foreign-ratio-internal.md)（passing）；出 [Q016](questions/Q016-valuation-pbr-percentile.md)；開 [I025](issues/I025-valuation-drops-report-period.md)（S3） |
| 2026-11-27（第 6 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q016](questions/Q016-valuation-pbr-percentile.md)（passing）；出 [Q017](questions/Q017-basic-info-capital-listing.md)；[I023](issues/I023-mops-revenue-page-truncated.md) 上游恢復 |
| 2026-11-27（第 7 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q013](questions/Q013-monthly-revenue-two-sources.md)（passing）；出 [Q018](questions/Q018-institutional-share-of-volume.md)；沒有新 issue |
| 2026-11-27（第 8 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q017](questions/Q017-basic-info-capital-listing.md)（passing）；出 [Q019](questions/Q019-liquidity-ratios-internal.md)；沒有新 issue |
| 2026-11-27（第 9 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q018](questions/Q018-institutional-share-of-volume.md)（passing）；回歸 12 題全過；出 [Q020](questions/Q020-dividend-dates-two-sources.md)；沒有新 issue |
| 2026-11-27（第 10 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q019](questions/Q019-liquidity-ratios-internal.md)（passing）；出 [Q021](questions/Q021-tsmc-monthly-revenue-accuracy.md)；沒有新 issue |
| 2026-11-27（第 11 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q020](questions/Q020-dividend-dates-two-sources.md)（passing，決策情境 L7 改寫）；出 [Q022](questions/Q022-chain-coverage-consistency.md)；沒有新 issue |
| 2026-11-27（第 12 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q021](questions/Q021-tsmc-monthly-revenue-accuracy.md)（passing）；出 [Q023](questions/Q023-market-cap-vs-taiex.md)；沒有新 issue |
| 2026-11-27（第 13 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q022](questions/Q022-chain-coverage-consistency.md)（passing）；出 [Q024](questions/Q024-otc-semis-per-tpex.md)；沒有新 issue |
| 2026-11-27（第 14 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q023](questions/Q023-market-cap-vs-taiex.md)（passing）；出 [Q025](questions/Q025-otc-revenue-quarterly-vs-monthly.md)；沒有新 issue |
| 2026-11-27（第 15 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q024](questions/Q024-otc-semis-per-tpex.md)（passing）；出 [Q026](questions/Q026-otc-foreign-ratio-internal.md)；沒有新 issue |
| 2026-11-27（第 16 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q025](questions/Q025-otc-revenue-quarterly-vs-monthly.md)（passing）；出 [Q027](questions/Q027-otc-sbl-fee-pressure.md)；沒有新 issue |
| 2026-11-27（第 17 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q026](questions/Q026-otc-foreign-ratio-internal.md)（passing）；出 [Q028](questions/Q028-otc-institutional-share-of-volume.md)；沒有新 issue |
| 2026-11-27（第 18 輪指令 7） | 96.0 | 同上（皆為已知的合法無資料） | 13（不變） | 701（不變） | 執行 [Q027](questions/Q027-otc-sbl-fee-pressure.md)（passing）；出 [Q029](questions/Q029-otc-dividend-two-sources.md)；沒有新 issue |
| 2026-11-27（第 19 輪指令 7） | 96.1 | 同上（`raw_sbl_history` 77.0 → 79.1，[Q027](questions/Q027-otc-sbl-fee-pressure.md) 新增 36 列全可用） | 13（不變） | 701（不變） | 執行 [Q028](questions/Q028-otc-institutional-share-of-volume.md)（passing）；出 [Q030](questions/Q030-bank-pbr-percentile.md)；沒有新 issue |
| 2026-11-27（第 20 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q029](questions/Q029-otc-dividend-two-sources.md)（failing）；開 [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（S1，L0）；出 [Q031](questions/Q031-otc-dividend-accuracy-tpex.md) |
| 2026-11-27（第 21 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q030](questions/Q030-bank-pbr-percentile.md)（passing）；沒有新 issue；主機記憶體不足暫停 |
| 2026-11-27（第 22 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q031](questions/Q031-otc-dividend-accuracy-tpex.md)（passing）；出 [Q032](questions/Q032-otc-basic-info-capital.md)；沒有新 issue |
| 2026-11-27（第 23 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q032](questions/Q032-otc-basic-info-capital.md)（passing）；出 [Q033](questions/Q033-otc-3264-revenue-accuracy.md)；沒有新 issue |
| 2026-11-27（第 24 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q033](questions/Q033-otc-3264-revenue-accuracy.md)（passing）；出 [Q034](questions/Q034-tsmc-quarterly-accuracy.md)；沒有新 issue |
| 2026-11-28（第 25 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q034](questions/Q034-tsmc-quarterly-accuracy.md)（passing）；出 [Q035](questions/Q035-finmind-ttm-eps-vs-mops.md)；開 [I027](issues/I027-ttm-without-contiguity-check.md)（S1） |
| 2026-11-28（第 26 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q035](questions/Q035-finmind-ttm-eps-vs-mops.md)（passing）；出 [Q036](questions/Q036-tsmc-news-heat.md)；沒有新 issue |
| 2026-11-28（第 27 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q036](questions/Q036-tsmc-news-heat.md)（passing）；出 [Q037](questions/Q037-foxconn-ytd-eps-accuracy.md)；沒有新 issue |
| 2026-11-28（第 28 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q037](questions/Q037-foxconn-ytd-eps-accuracy.md)（passing）；出 [Q038](questions/Q038-market-pbr-5y-vs-taiex.md)；沒有新 issue |
| 2026-11-28（第 29 輪指令 7） | 96.1 | 同上 | 13（不變） | 701（不變） | 執行 [Q038](questions/Q038-market-pbr-5y-vs-taiex.md)（passing）；出 [Q039](questions/Q039-mediatek-q3-accuracy.md)；沒有新 issue |
| 2026-11-28（第 30 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q039](questions/Q039-mediatek-q3-accuracy.md)（passing）；回歸 passing 32 題全過；沒有新 issue |
| 2026-11-29（第 31 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q001](questions/Q001-valuation-per-percentile.md)（passing，C3 改寫、新增 C6）；出 [Q040](questions/Q040-institutional-accuracy-twt38u.md)、[Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md)；沒有新 issue |
| 2026-11-29（第 32 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q040](questions/Q040-institutional-accuracy-twt38u.md)（passing）；出 [Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md)、[Q043](questions/Q043-finmind-revenue-accuracy.md)；沒有新 issue |
| 2026-11-29（第 33 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md)（passing）；出 [Q044](questions/Q044-finmind-quarter-eps-accuracy.md)；沒有新 issue |
| 2026-11-29（第 34 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md)（passing）；出 [Q045](questions/Q045-foreign-ratio-trend-availability.md)；沒有新 issue |
| 2026-11-29（第 35 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q043](questions/Q043-finmind-revenue-accuracy.md)（passing）；出 [Q046](questions/Q046-basic-info-listing-isin.md)；沒有新 issue |
| 2026-11-29（第 36 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q044](questions/Q044-finmind-quarter-eps-accuracy.md)（passing）；出 [Q047](questions/Q047-market-yield-availability.md)；沒有新 issue |
| 2026-11-29（第 37 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q045](questions/Q045-foreign-ratio-trend-availability.md)（passing）；出 [Q048](questions/Q048-sbl-returns-precision.md)；沒有新 issue |
| 2026-11-29（第 38 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q046](questions/Q046-basic-info-listing-isin.md)（failing）；開 [I028](issues/I028-company-list-only-ic-chain-members.md)（S2）；出 [Q049](questions/Q049-foreign-flow-vs-price-calendar.md) |
| 2026-11-29（第 39 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q047](questions/Q047-market-yield-availability.md)（passing）；出 [Q050](questions/Q050-gross-margin-accuracy-reasonableness.md)；沒有新 issue |
| 2026-11-29（第 40 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q048](questions/Q048-sbl-returns-precision.md)（passing）；出 [Q051](questions/Q051-ex-dividend-day-reference.md)；沒有新 issue |
| 2026-11-29（第 41 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q049](questions/Q049-foreign-flow-vs-price-calendar.md)（passing）；出 [Q052](questions/Q052-roe-trend-financial-analysis-uniqueness.md)；沒有新 issue |
| 2026-11-29（第 42 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q050](questions/Q050-gross-margin-accuracy-reasonableness.md)（passing）；出 [Q053](questions/Q053-revenue-mom-two-sources.md)；沒有新 issue |
| 2026-11-29（第 43 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q051](questions/Q051-ex-dividend-day-reference.md)（passing）；出 [Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md)；沒有新 issue |
| 2026-11-30（第 44 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q052](questions/Q052-roe-trend-financial-analysis-uniqueness.md)（passing）；出 [Q055](questions/Q055-finmind-operating-margin-precision.md)；[Q053](questions/Q053-revenue-mom-two-sources.md)、[Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md) 補完整性斷言；沒有新 issue |
| 2026-11-30（第 45 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q053](questions/Q053-revenue-mom-two-sources.md)（passing）；出 [Q056](questions/Q056-business-items-design-share.md)、[Q057](questions/Q057-valuation-implied-roe.md)；開 [I029](issues/I029-business-item-code-in-description.md)（S3） |
| 2026-11-30（第 46 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md)（passing）；出 [Q058](questions/Q058-yfinance-dividend-accuracy-twt49u.md)；沒有新 issue |
| 2026-11-30（第 47 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q055](questions/Q055-finmind-operating-margin-precision.md)（passing）；出 [Q059](questions/Q059-otc-valuation-accuracy-peqrystock.md)；沒有新 issue |
| 2026-11-30（第 48 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q057](questions/Q057-valuation-implied-roe.md)（passing）；出 [Q060](questions/Q060-otc-daily-quotes-accuracy.md)；沒有新 issue |
| 2026-11-30（第 49 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q058](questions/Q058-yfinance-dividend-accuracy-twt49u.md)（passing）；出 [Q061](questions/Q061-news-heat-availability.md)；沒有新 issue |
| 2026-11-30（第 50 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q059](questions/Q059-otc-valuation-accuracy-peqrystock.md)（passing）；出 [Q062](questions/Q062-market-constituents-isin.md)；沒有新 issue |
| 2026-11-30（第 51 輪指令 7） | 96.1 | `raw_finmind_news` 72.6、`raw_sbl_history` 79.1、`raw_company_info` 82.3 | 13（不變） | 701（不變） | 執行 [Q060](questions/Q060-otc-daily-quotes-accuracy.md)（passing）；出 [Q063](questions/Q063-otc-quarterly-accuracy.md)；沒有新 issue |
| 2026-12-02（第 52 輪指令 7＋第一次 PIT 稽核） | 92.0（`raw_quarterly_financials_yfinance` 改成誠實的 found=false 後拉低） | `raw_quarterly_financials_yfinance` 0.1（I016：Yahoo 沒有多數台股的 Q4 EPS，合法）、`raw_finmind_news` 72.6、`raw_sbl_history` 79.1 | 5（13 → 5：I016 的 8 欄有值了） | 289（701 → 289：I017／I018／I019／I023 修好；剩 `company_business_items` 263 合法、`financial_quarterly_yfinance` 24、`finmind_news` 2） | PIT 稽核：K1 0、K2 0、K3 當期快照 0.25%、K4 2017 年存活者偏差 6.0%；開 [I032](issues/I032-pit-no-known-time-product-revenue-financial-analysis.md)–[I035](issues/I035-record-time-not-stored-backfill.md)、回歸開 [I036](issues/I036-implied-eps-vs-share-count-change.md)；執行 [Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md)（draft → passing） |
| 2026-12-05（第 53 輪指令 7，**資料庫清空重建後的基準點**） | —（4 個有列的 json 欄位 100.0；另 21 個 0 列） | — | 0（表是空的） | 0（表是空的） | 開 [I037](issues/I037-mi-qfiis-today-empty-body-frozen.md)；執行 [Q010](questions/Q010-financial-holding-valuation.md)（draft → passing）；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 54 輪指令 7，重建中） | 95.5（8 個有列；另 17 個 0 列） | `raw_company_info` 83.0（205 列 found=false，同清空前的興櫃／下市結構）、`raw_foreign_ownership` 98.3（I037 的 3 列） | 0 | 265（`company_business_items` 263 合法、`finmind_news` 2，同清空前基線） | 執行 [Q061](questions/Q061-news-heat-availability.md)（draft → passing）；出 [Q064](questions/Q064-latest-quarter-revenue-freshness.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 55 輪指令 7，重建中） | 95.5（8 個有列；另 17 個 0 列） | `raw_company_info` 82.7、`raw_foreign_ownership` 98.3（I037） | 0 | 265（不變，基線） | 執行 [Q063](questions/Q063-otc-quarterly-accuracy.md)（draft → passing）；出 [Q065](questions/Q065-momentum-bar-record-time.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 56 輪指令 7，重建中） | 95.6（8 個有列；另 17 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q064](questions/Q064-latest-quarter-revenue-freshness.md)（draft → passing）；出 [Q066](questions/Q066-food-industry-business-items.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 57 輪指令 7，重建中） | 97.0（12 個有列；另 13 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q065](questions/Q065-momentum-bar-record-time.md)（draft → passing）；出 [Q067](questions/Q067-product-mix-shift-filer-freeze.md)；新 issue [I038](issues/I038-product-revenue-filer-list-frozen-before-deadline.md)（出題時發現，還沒凍結）；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 58 輪指令 7，重建中） | 97.0（12 個有列；另 13 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q066](questions/Q066-food-industry-business-items.md)（draft → passing）；出 [Q068](questions/Q068-dividend-yield-event-freshness.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 59 輪指令 7，重建中） | 97.0（12 個有列；另 13 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q067](questions/Q067-product-mix-shift-filer-freeze.md)（draft → passing）；出 [Q069](questions/Q069-yfinance-quarterly-net-income.md)；新 issue [I039](issues/I039-yahoo-dropped-basic-eps-rows.md)（出題時發現）；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 60 輪指令 7，重建中） | 97.5（14 個有列；另 11 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q068](questions/Q068-dividend-yield-event-freshness.md)（draft → passing）；出 [Q070](questions/Q070-foreign-ownership-top20-accuracy.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 61 輪指令 7，重建中） | 97.9（17 個有列；另 8 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q062](questions/Q062-market-constituents-isin.md)（draft → passing）；出 [Q071](questions/Q071-yfinance-net-income-vs-company-reports.md)；沒有新 issue；母體回補完成；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 62 輪指令 7，重建中） | 98.0（18 個有列；另 7 個 0 列） | `raw_company_info` 83.1、`raw_foreign_ownership` 98.3（I037） | 0 | 不變（基線） | 執行 [Q069](questions/Q069-yfinance-quarterly-net-income.md)（draft → failing，I039）；出 [Q072](questions/Q072-cht-segment-revenue-accuracy.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 63 輪指令 7，重建中） | 88.2（20 個有列；另 5 個 0 列） | `raw_quarterly_financials_yfinance` 0.0、`raw_yearly_financials_yfinance` 0.0（Q069 的 9 列全是 found=false：I039＋I016 窗口外，不是新缺陷） | 0 | 不變（基線） | 執行 [Q070](questions/Q070-foreign-ownership-top20-accuracy.md)（draft → passing）；出 [Q073](questions/Q073-finmind-ttm-eps-year-start.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 64 輪指令 7，重建中） | 88.2（20 個有列；另 5 個 0 列） | `raw_quarterly_financials_yfinance` 0.0、`raw_yearly_financials_yfinance` 0.0（I039＋I016） | 0 | 不變（基線） | 執行 [Q071](questions/Q071-yfinance-net-income-vs-company-reports.md)（draft → passing）；出 [Q074](questions/Q074-monthly-revenue-company-announcements.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 65 輪指令 7，重建中） | 88.2（20 個有列；另 5 個 0 列） | `raw_quarterly_financials_yfinance` 0.0、`raw_yearly_financials_yfinance` 0.0（I039＋I016） | 0 | 不變（基線） | 執行 [Q072](questions/Q072-cht-segment-revenue-accuracy.md)（draft → passing）；出 [Q075](questions/Q075-delisted-financials-survivorship.md)；沒有新 issue；PIT K1 0、K2 0、K3b 0 |
| 2026-12-05（第 66 輪指令 7，重建中） | 88.2（20 個有列；另 5 個 0 列） | `raw_quarterly_financials_yfinance` 0.0、`raw_yearly_financials_yfinance` 0.0（I039＋I016） | 0 | 不變（基線） | 執行 [Q073](questions/Q073-finmind-ttm-eps-year-start.md)（draft → passing）；出 [Q076](questions/Q076-annual-ratios-eps-margin-cross-source.md)；新 issue [I040](issues/I040-ttm-float-sum-noise.md)（S4，執行時發現）；PIT K1 0、K2 0、K3b 0 |

## 最新盤點發現（2026-12-05 第 66 輪指令 7，`snapshots/2026-12-05_1259.json`）

- **第 65 輪提交**：`e957072` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.2%（yfinance 財報 found=false，I039＋I016）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q073](questions/Q073-finmind-ttm-eps-year-start.md)（第一次）。4／4 PASS，draft → passing：FinMind 年初快照的最新一季 6／6 都是前一年 Q3；2330 TTM 61.20、單季 17.44、2317 單季 4.15 和公司公布值誤差 0。2330 +52.9% 列入年度成長名單、2317 +19.2% 不動作、2882 −13.8% 移出。
- **新 issue [I040](issues/I040-ttm-float-sum-noise.md)（S4 精確性）**：決策輸出的 TTM 是 `13.709999999999999`。`app/service.py` 的 `_ttm_value`、`_yf_anchored_ttm` 直接 `sum()` 4 個 float，6 列中 3 列帶雜訊；Q055 C1 只驗單季位數所以之前沒抓到。只診斷（指令 7 不跑指令 5），建議方案 A：回傳前 `round(x, 2)`，6 列重爬。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q074、Q075），補 1 題：**[Q076](questions/Q076-annual-ratios-eps-margin-cross-source.md)**（體質；2025 年 ROE／負債比）。`financial_analysis` 的準確性只有 Q012 的 EPS（2330、2317、2454），本題補 2412、2603 的公司公布 EPS，並加跨頁一致性：年度純益率（t51sb02）對四季季報（t163sb06）營收加權。ROE、負債比沒有口徑一致的公司公布值（台積電法說會 ROE 35.4% 和財報比率網站 35.06% 不同），不拿來當 golden；年報 PDF 本機沒有文字工具可讀，寫進已知限制。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）；I040 可以和 I039 一起修（同一個檔案、同一組 TTM 函式，修好後 `raw_yearly_financials` 6 列重爬）。

## 前次盤點發現（2026-12-05 第 65 輪指令 7，`snapshots/2026-12-05_1256.json`）

- **第 64 輪提交**：`cd38454` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.2%（yfinance 財報 found=false，I039＋I016）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q072](questions/Q072-cht-segment-revenue-accuracy.md)（第一次）。3／3 PASS，draft → passing：中華電信產品別三個月加總 5／5 對上公司公布的事業群季營收；企業客戶 2026Q3 年增 8.2% → 不動作；國際電信 +6.6% 和公司新聞稿的「年增 6.6%」一致。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q073、Q074），補 1 題：**[Q075](questions/Q075-delisted-financials-survivorship.md)**（估值；2025-06-05 三檔之後併購下市的金融股）。依 §4.3 時點正確性的建議補「歷史橫斷面含已下市公司」：C2 從 golden 的最後交易日推期待集合（每月 5 日都要有 PBR），C3 守下市後沒有估值、資料日不晚於最後交易日；C1 下市日對證交所公告（出題時 3／3 已一致）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）。

## 重爬紀錄（crawl_delete_rows → crawl_insert_filtered）

| 日期 | seed | filters | 刪除列數 | pinned | 重爬後狀態 | 相關 issue |
| --- | --- | --- | ---: | ---: | --- | --- |
| 2026-11-25 | `sbl_history_monthly_list` | `{stk_code: "2330", month_start_date: "2015-08-05"}` | 1 | 1 | 原本 NULL（404）→ 可用，49 筆借券紀錄 | 指令 0 實測 |
| 2026-11-25 | `mops_quarterly_financials_quarter_list` | 16 檔全部（依 http_log 還原 356 組） | 355 | 355 | 單季值；NULL 12 → 1（8463 上市前） | [I001](issues/I001-mops-quarterly-financials-ytd.md)、[I009](issues/I009-mops-quarterly-financial-companies.md) |
| 2026-11-25 | `financial_analysis_year_list` | `{year: 2026}` | 21 | 21 | 不再產生（seed 終點修正） | [I008](issues/I008-financial-analysis-current-year.md) |
| 2026-11-25 | `dividend_event_yfinance_list` | 126 檔、最後一次 split 之前的事件 | 163 | 163 | 還原成實際配發金額 | [I003](issues/I003-yfinance-dividend-adjusted.md) |
| 2026-11-25 | `institutional_monthly_list` | `row` 為空的 448 列 | 448 | 448 | **中斷**：288 列重新 insert（多數仍空）、160 列待爬；TWSE 開始封鎖 | [I007](issues/I007-institutional-weekend-no-fallback.md)、[I010](issues/I010-t86-failed-day-cached-as-empty.md) |
| 2026-11-26 | 全部 seed（重建） | §10.6：`create_views()` → `create_mat_views(recreate=True)`，再依備份還原 seed key | — | — | 零漂移；TWSE 中途 307 封鎖造成的 NULL 交給 retry_failed | [I002](issues/I002-point-in-time-look-ahead.md)、[I005](issues/I005-otc-valuation-missing.md)、[I006](issues/I006-otc-foreign-ownership-missing.md) |
| 2026-11-26 | 13 個 raw 的 seed | `retry_failed.py --apply`（NULL 或 `source_errors`；OHLCV 加 `--include-not-found`） | ≈1,240 | 同左 | OHLCV 空月 454 → 0、月營收 111 → 0、FinMind 年報／股利歷史全數可用；被 rollback 的分歧列見 [I011](issues/I011-raw-and-normalized-immv-diverge.md) | [I007](issues/I007-institutional-weekend-no-fallback.md)、[I010](issues/I010-t86-failed-day-cached-as-empty.md)、[I011](issues/I011-raw-and-normalized-immv-diverge.md) |
| 2026-11-26 | `dividend_event_list` | `refresh_immv` raw_dividend → dividend | 51 | — | 可用 33 → 51，reference_date＝as_of 51／51 | [I011](issues/I011-raw-and-normalized-immv-diverge.md)、[I012](issues/I012-finmind-dividend-window-drops-event.md) |
| 2026-11-26 | `institutional_monthly_list` | `refresh_immv` raw → 正規化 | 533 | — | 失敗 11 → 0 | [I011](issues/I011-raw-and-normalized-immv-diverge.md) |
| 2026-11-26 | 8 張正規化 IMMV 的 seed | `pin_seed_responses` → `update_mat_views` → `unpin_responses` | — | 3,586 | 列數不變、NULL 主鍵 0、上游呼叫 0 | [I004](issues/I004-normalized-as-of-from-response.md) |
| 2026-11-26 | `product_revenue_filer_list` | `retry_failed.py raw_product_revenue --apply --include-not-found` | 2 | 2 | 5206 營收 0 → found；2637 → 免申報（合法無資料） | [I013](issues/I013-mops-product-revenue-legit-pages-as-failure.md) |
| 2026-11-26 | `company_list` | `retry_failed.py raw_dividend_history_yfinance --apply`（4587 逾時後另以 reinsert 補回） | 184 | 184 | 上市櫃代號全部可用；剩 154 列為興櫃／下市代號 | [I014](issues/I014-empty-answers-treated-as-failures.md) |
| 2026-11-26 | `financial_year_yfinance_list`、`company_valuation_monthly_list`、`financial_month_list` | `retry_failed.py --apply` | 6 | 6 | 6913／7772 → Yahoo 未收錄（found=false）；1264 回溯到有收盤價的交易日；FinMind 月營收可用 | [I014](issues/I014-empty-answers-treated-as-failures.md) |
| 2026-11-26 | `company_basic_info_list`（`raw_dividend_history_yfinance` 換 seed） | `pin_seed_responses` → `update_mat_views` → `unpin_responses` | 187（非上市櫃，全為空） | 870 | 870 列全可用、有事件的列 834 不變、上游呼叫 0 | [I015](issues/I015-company-list-scope-unlisted-codes.md) |
| 2026-11-26 | `company_finmind_list` | `update_mat_views`（replace_hidden_view）→ `delete_seed_rows {stk_code: 91 個非上市櫃代號}` | 91 | 91 | `raw_dividend_history` 514 → 423、`dividend_event_list` 不變、上游呼叫 0 | [I015](issues/I015-company-list-scope-unlisted-codes.md) |
| 2026-11-27 | `sbl_history_monthly_list`（只改正規化 SQL） | `pin_seed_responses` → `update_mat_views(['sbl_history'])` → `unpin_responses` | 296（正規化列） | 370 | 列數 27,058 → 26,762、跨 as_of 重複 0、上游呼叫 0 | [I017](issues/I017-sbl-window-overlap-duplicates.md) |
| 2026-11-27 | `ohlcv_monthly_list` | `{stk_code: [2330, 2317, 6488], month_start_date: 2026-11-01}`（§8.3 規則 5） | 3 | 3 | `ohlcv_daily` 每檔 11 月 18 → 20 個交易日，最新 2026-11-27；3 次 API 請求 | [I021](issues/I021-ohlcv-current-month-frozen.md)（[Q011](questions/Q011-technical-ma60-volatility.md)） |
| 2026-11-30 | `company_list` | `{stk_code: "6695"}` | 1 | 2 | 營業項目代碼 0 → 6（`company_business_items` 20,032 → 20,038） | I029 |
| 2026-11-30 | `financial_year_list` | `{stk_code: [1103, 2330], year_start_date: 2001-01-01}` | 2 | 2 | TTM EPS −0.40、5.76（跨 5 季）→ NULL；FinMind 2 次 | [I027](issues/I027-ttm-without-contiguity-check.md) |
| 2026-11-30 | `financial_month_twse_list` | `{stk_code: [2308, 2882, 3045], as_of_date: [2026-10-10, 2026-11-10]}` | 6 | 6 | as_of 2026-10-10 回 2026/09（修前 2026/08）、TTM 重算；重複 3 → 0；先 curl 暖快取 | [I023](issues/I023-mops-revenue-page-truncated.md)、[I027](issues/I027-ttm-without-contiguity-check.md) |
| 2026-11-30 | `product_revenue_filer_list` | I022 全表 21 組（13 檔 × `{stk_code, ym: [...]}`） | 21 | 21 | 負數項目保留：`product_revenue` 627 → 673 列，全表 C1 違規 21 → 0；先 curl 暖快取 | [I022](issues/I022-product-revenue-negative-items-dropped.md) |
| 2026-11-30 | `mops_quarterly_financials_quarter_list` | `{stk_code: 2882, as_of_date: [2024–2026 的 05-15、11-14]}` → 新期限 05-30、11-29 | 6 | 6 | seed 改金控期限（L3，replace_hidden_view）後舊列成孤兒；重複季度 1 → 0，2882 2026Q3 第一次進 pop | [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) |
| 2026-11-30 | `listed_company_list`（新根節點 seed） | 全部（`/api/companies/listed` 1 次） | 0 | 0 | insert 1,997；排除 TDR 後刪 10 → 1,987 | [I028](issues/I028-company-list-only-ic-chain-members.md) |
| 2026-12-01 | `company_list` | 不在產業鏈上的上市櫃公司 142 家（每批 20） | 0 | — | 142／142 found=true；109 家經濟部營業項目錯誤，刪 109（pin 218）重爬結果相同 → [I031](issues/I031-gcis-empty-body-as-error.md)；TDR 10 家刪除 | [I028](issues/I028-company-list-only-ic-chain-members.md) |
| 2026-12-01 | `company_basic_info_list` | 同上 142 家 | 10（TDR） | 10 | yfinance 股利歷史 142 次、0 NULL；TDR 10 家刪除後母體多 132 家 | [I028](issues/I028-company-list-only-ic-chain-members.md) |
| 2026-12-01 | `company_list` | 營業項目全空的 111 家＋再 12 家 | 123 | 246 | GCIS source_errors 99 → 0；`not_in_gcis` 99、`no_business_items` 12 | [I031](issues/I031-gcis-empty-body-as-error.md) |
| 2026-12-01 | `dividend_event_list` | `{stk_code: 2882, reference_date: 2022-12-05}` | 1 | 1 | seed 排除全 0 事件後（hidden 5,451 → 5,120）刪掉 pop 唯一一列；`dividend` 1 → 0，0 次 HTTP | [I024](issues/I024-dividend-rights-issue-as-event.md) |
| 2026-12-01 | `company_valuation_monthly_list` | 全部 83 檔（逐檔刪、每批 12 列重爬；先預熱 BWIBBU／TPEx 230 次） | 1,798 | 1,798 | raw 全部帶 `financial_report_period`／`dividend_year`；正規化以 pin 重建（0 次 HTTP），上市 1,551 列有財報年/季、上櫃 247 列 NULL | [I025](issues/I025-valuation-drops-report-period.md) |
| 2026-12-01 | `ohlcv_monthly_list` | `{month_start_date: 2026-11-01}`（11 月中 insert 的 15 列） | 15 | 15 | 全部補到 11-30（21 個交易日）；重試條件少了 stk_code，多補 36 檔原本沒爬的 11 月 | [I021](issues/I021-ohlcv-current-month-frozen.md) |
| 2026-12-01 | `finmind_news_monthly_list` | `{stk_code: 2330}`（95 個取樣日，每批 5） | 95 | 95 | adapter 去重後重爬：69 列有新聞、26 列 404（同修前）；`finmind_news` 1,955 → 1,526 列，同日重複 0；FinMind 95 次 | [I018](issues/I018-finmind-news-duplicates-single-day.md) |
| 2026-12-01 | `finmind_news_daily_list`（新） | `{stk_code: 2330, news_date: 2026-11-01..30}` | 0 | — | 30／30 found、1,325 則；FinMind 30 次 | [I018](issues/I018-finmind-news-duplicates-single-day.md) |
| 2026-12-01 | `financial_quarter_yfinance_list` | 舊母體 562 列（as_of 季末日）→ 新母體 770 家 × 最近 2 個期限 | 562＋690 | 1,252 | seed 改期限取樣；1,540 列：found 2、eps_not_reported 1,363、outside 139、not_yet 32、not_covered 4；淨利 TTM 0 → 1,334 | [I016](issues/I016-yfinance-financials-ttm-always-null.md) |
| 2026-12-01 | `financial_year_yfinance_list` | 舊母體 769 列（as_of 1/1） | 769 | 769 | 全刪；新母體 2026-03-31 已出 Yahoo 窗口，不補爬（2027-03-31 起） | [I016](issues/I016-yfinance-financials-ttm-always-null.md) |
| 2026-12-02 | `market_valuation_date_list` | 全部 115 個取樣日（每批 12；先預熱 MI_QFIIS 115 天） | 115 | 115 | 股數改用當天 MI_QFIIS：缺股數排除 54（2017-05）→ 0，下市家數改記在 `not_in_current_list` | [I033](issues/I033-market-valuation-uses-current-shares.md) |
| 2026-12-02 | `foreign_ownership_monthly_list` | `{stk_code: [2330, 2317, 6488], month_start_date: 2022-07-05..2025-08-05}`（新補，不刪） | 0 | 113 | Q001 C6 股數區間用：三檔 2022-07～2026-11 每月都有 `issued_shares`；上游日檔 TWSE 24＋TPEx 59 次 | [I036](issues/I036-implied-eps-vs-share-count-change.md) |
| 2026-12-03 | `delisted_company_list`（新） | 全部 | 0 | 653 | TWSE 終止上市＋TPEx 終止上櫃、不在現行清單；1 次 HTTP | [I034](issues/I034-population-survivorship-and-current-attributes.md) |
| 2026-12-03 | `foreign_ownership_monthly_list` | 已下市 124 家，2017-05 起到終止日前 | 0 | 6,255 | found 6,035（96.5%），其餘上市前或停止交易 | [I034](issues/I034-population-survivorship-and-current-attributes.md) |
| 2026-12-03 | `company_valuation_monthly_list` | 同上 | 0 | 6,255 | found 5,818（93.0%）；437 列 404 不在當日估值表；股數用當天 MI_QFIIS／TPEx qfii | [I034](issues/I034-population-survivorship-and-current-attributes.md) |
| 2026-12-03 | `institutional_monthly_list` | 同上 | 0 | 6,255 | 4,211 列有當日法人明細（其餘當天沒有法人交易，L0） | [I034](issues/I034-population-survivorship-and-current-attributes.md) |
| 2026-12-03 | `ohlcv_monthly_list` | 同上（月初） | 0 | 6,271 | 5,872 個月有日 K，`ohlcv_daily` +118,681 列（121 家） | [I034](issues/I034-population-survivorship-and-current-attributes.md) |
| 2026-12-03 | `sbl_history_monthly_list` | 同上 | 5,964（`retry_failed.py`，第一輪 502） | 6,255 | 2,065 列有還券（`sbl_history` +21,907 筆）；4,150 列 404；40 列 502 留著（I011 情況） | [I034](issues/I034-population-survivorship-and-current-attributes.md) |
| 2026-12-05 | 根節點 seed（重建） | `listed_company_list`、`delisted_company_list`、`chain_list`、`chain_info_list` 全部 | 0 | — | 1,988／653／47／6,944 列；`raw_chain_info` 47 次（`data/icchain.json` 快取） | README §10.7 |
| 2026-12-05 | `mops_quarterly_financials_quarter_list` | `refresh_immv` raw → 正規化（2886 三列 raw 502、正規化 200） | — | — | raw NULL 3 → 0，0 次 HTTP（命中一小時內 http_cache） | [I011](issues/I011-raw-and-normalized-immv-diverge.md) 流程（[Q010](questions/Q010-financial-holding-valuation.md)） |
