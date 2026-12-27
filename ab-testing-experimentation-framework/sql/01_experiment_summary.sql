-- 01_experiment_summary.sql
-- Core metrics per experiment and variant: users, converters, CVR, orders, revenue, AOV, RPU, refunds.

SELECT
    e.experiment_id,
    e.variant,
    COUNT(DISTINCT e.user_id) AS assigned_users,
    COUNT(DISTINCT CASE WHEN o.order_id IS NOT NULL AND o.status = 'completed' THEN e.user_id END) AS converting_users,
    ROUND(
        COUNT(DISTINCT CASE WHEN o.order_id IS NOT NULL AND o.status = 'completed' THEN e.user_id END) * 100.0
        / NULLIF(COUNT(DISTINCT e.user_id), 0),
        3
    ) AS conversion_rate_pct,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END), 2) AS total_revenue,
    ROUND(
        SUM(CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END)
        / NULLIF(COUNT(DISTINCT e.user_id), 0),
        2
    ) AS revenue_per_user,
    ROUND(
        SUM(CASE WHEN o.status = 'completed' THEN o.gross_margin ELSE 0 END)
        / NULLIF(COUNT(DISTINCT e.user_id), 0),
        2
    ) AS margin_per_user,
    ROUND(
        AVG(CASE WHEN o.status = 'completed' THEN o.order_total END),
        2
    ) AS avg_order_value
FROM assignments e
LEFT JOIN orders o
    ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
GROUP BY e.experiment_id, e.variant
ORDER BY e.experiment_id, e.variant;
