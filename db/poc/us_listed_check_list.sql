-- us_listed_check_list
-- 上游：無（DAG 根節點 seed）。母體是「讀到 SEC 清單的日子」，一天一列。
-- 設計理念（rule 11）：一次請求涵蓋全市場，所以一天只需要一列。
-- 邊界（rule 13）：只有今天（台北）。SEC 只提供現在的清單，漏掉的日子補不回來，也不用後來的清單回填。
-- 排程：pg_cron。當天已經有列就不會再請求；上游失敗時不寫入，由 job_control.seed_failure 安排重試。
SELECT (now() AT TIME ZONE 'Asia/Taipei')::DATE AS obtained_date
