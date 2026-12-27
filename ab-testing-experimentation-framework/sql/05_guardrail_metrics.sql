-- 05_guardrail_metrics.sql
-- Guardrail health checks for EXP-01: refund rate, delivery fee absorbed, AOV, and checkout latency.

SELECT
    e.variant,
    COUNT(DISTINCT e.user_id) AS assigned_users,
    COUNT(DISTINCT o.order_id) AS total_orders,
    COUNT(DISTINCT CASE WHEN o.status = 'refunded' THEN o.order_id END) AS refunded_orders,
    ROUND(
        COUNT(DISTINCT CASE WHEN o.status = 'refunded' THEN o.order_id END) * 100.0
        / NULLIF(COUNT(DISTINCT o.order_id), 0),
        2
    ) AS refund_rate_pct,
    ROUND(AVG(CASE WHEN o.status = 'completed' THEN o.order_total END), 2) AS avg_order_value,
    ROUND(AVG(CASE WHEN o.status = 'completed' THEN o.delivery_fee_charged END), 2) AS avg_delivery_fee,
    ROUND(AVG(CASE WHEN o.status = 'completed' THEN o.gross_margin END), 2) AS avg_order_margin,
    ROUND(AVG(e.checkout_latency_ms), 1) AS avg_checkout_latency_ms
FROM assignments e
LEFT JOIN orders o
    ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
WHERE e.experiment_id = 'EXP-01-FREE-DELIVERY'
GROUP BY e.variant
ORDER BY e.variant;
