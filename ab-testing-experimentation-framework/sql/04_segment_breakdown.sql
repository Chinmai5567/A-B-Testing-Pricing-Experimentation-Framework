-- 04_segment_breakdown.sql
-- Treatment effect sliced by device, user_tier, and acquisition_channel for EXP-01.

SELECT
    'device' AS dimension,
    e.device AS segment,
    e.variant,
    COUNT(DISTINCT e.user_id) AS users,
    COUNT(DISTINCT CASE WHEN o.status = 'completed' THEN e.user_id END) AS converters,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END), 2) AS revenue,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.gross_margin ELSE 0 END), 2) AS margin
FROM assignments e
LEFT JOIN orders o
    ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
WHERE e.experiment_id = 'EXP-01-FREE-DELIVERY'
GROUP BY e.device, e.variant

UNION ALL

SELECT
    'user_tier' AS dimension,
    e.user_tier AS segment,
    e.variant,
    COUNT(DISTINCT e.user_id) AS users,
    COUNT(DISTINCT CASE WHEN o.status = 'completed' THEN e.user_id END) AS converters,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END), 2) AS revenue,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.gross_margin ELSE 0 END), 2) AS margin
FROM assignments e
LEFT JOIN orders o
    ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
WHERE e.experiment_id = 'EXP-01-FREE-DELIVERY'
GROUP BY e.user_tier, e.variant

UNION ALL

SELECT
    'channel' AS dimension,
    e.channel AS segment,
    e.variant,
    COUNT(DISTINCT e.user_id) AS users,
    COUNT(DISTINCT CASE WHEN o.status = 'completed' THEN e.user_id END) AS converters,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END), 2) AS revenue,
    ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.gross_margin ELSE 0 END), 2) AS margin
FROM assignments e
LEFT JOIN orders o
    ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
WHERE e.experiment_id = 'EXP-01-FREE-DELIVERY'
GROUP BY e.channel, e.variant
ORDER BY dimension, segment, variant;
