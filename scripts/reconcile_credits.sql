-- Read-only checks for the operator. Each of the first three queries should return no rows.
BEGIN READ ONLY;

WITH ledger AS (
    SELECT user_id, sum(credits) AS balance
    FROM credit_transactions GROUP BY user_id
)
SELECT count(*) AS mismatched_wallets
FROM credit_wallets w FULL JOIN ledger l USING (user_id)
WHERE w.balance IS DISTINCT FROM l.balance
HAVING count(*) > 0;

-- A completed request must agree with its measured calls. An incomplete
-- request can legitimately have calls with no charge (timeout, failure).
SELECT count(*) AS mismatched_answers
FROM (
    SELECT request_id FROM credit_transactions
    WHERE kind IN ('call', 'charge') GROUP BY request_id
    HAVING count(*) FILTER (WHERE kind='charge') > 0
       AND sum(cost_usd) FILTER (WHERE kind='charge')
           IS DISTINCT FROM sum(cost_usd) FILTER (WHERE kind='call')
) AS mismatches
HAVING count(*) > 0;

-- Platform-paid calls appear only in the global rollups. Verify that
-- every measured call is covered. Inspect any differences by model.
WITH calls AS (
    SELECT (created_at AT TIME ZONE 'UTC')::date AS day, feature, model,
           count(*) AS calls, sum(cost_usd) AS cost_usd
    FROM credit_transactions WHERE kind = 'call'
    GROUP BY 1, 2, 3
), usage AS (
    SELECT day, feature, model, sum(calls) AS calls, sum(cost_usd) AS cost_usd
    FROM llm_usage GROUP BY 1, 2, 3
)
SELECT day, feature, model, c.calls, u.calls, c.cost_usd, u.cost_usd
FROM calls c LEFT JOIN usage u USING (day, feature, model)
WHERE c.calls > coalesce(u.calls, 0) OR c.cost_usd > coalesce(u.cost_usd, 0);

-- Shadow week. Costs and sample size only, without identities or prompts.
SELECT channel, count(*) AS answers,
       count(*) FILTER (WHERE cost_usd * 100 >= 25) AS reached_25_credits,
       percentile_disc(ARRAY[0.50, 0.95, 0.99]) WITHIN GROUP (ORDER BY cost_usd * 100) AS cost_credits,
       floor(200 / nullif(avg(cost_usd) * 100, 0)) AS answers_per_200_credits
FROM credit_transactions
WHERE kind='charge' AND activity='shadow' AND created_at >= now() - interval '7 days'
GROUP BY channel;

-- Compare daily totals to provider dashboards. Include failed calls in spend.
SELECT day, calls, cost_usd FROM llm_daily_spend
WHERE day >= (now() AT TIME ZONE 'UTC')::date - 7 ORDER BY day;
COMMIT;
