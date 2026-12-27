-- 03_daily_novelty_effect.sql
-- Daily conversion rate and RPU by variant to detect novelty, primacy, or weekend effects.

SELECT
    e.experiment_id,
    e.assign_date AS exp_date,
    e.variant,
    COUNT(DISTINCT e.user_id) AS users,
    COUNT(DISTINCT CASE WHEN o.status = 'completed' THEN e.user_id END) AS converters,
    ROUND(
        COUNT(DISTINCT CASE WHEN o.status = 'completed' THEN e.user_id END) * 100.0
        / NULLIF(COUNT(DISTINCT e.user_id), 0),
        2
    ) AS daily_cvr_pct,
    ROUND(
        SUM(CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END)
        / NULLIF(COUNT(DISTINCT e.user_id), 0),
        2
    ) AS daily_rpu
FROM assignments e
LEFT JOIN orders o
    ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
WHERE e.experiment_id = 'EXP-01-FREE-DELIVERY'
GROUP BY e.experiment_id, e.assign_date, e.variant
ORDER BY e.assign_date, e.variant;
