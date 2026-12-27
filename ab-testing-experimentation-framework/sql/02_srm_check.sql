-- 02_srm_check.sql
-- Sample Ratio Mismatch (SRM) input counts: observed vs expected 50/50 split per experiment.

WITH counts AS (
    SELECT
        experiment_id,
        variant,
        COUNT(DISTINCT user_id) AS observed_users
    FROM assignments
    GROUP BY experiment_id, variant
),
totals AS (
    SELECT
        experiment_id,
        SUM(observed_users) AS total_users
    FROM counts
    GROUP BY experiment_id
)
SELECT
    c.experiment_id,
    c.variant,
    c.observed_users,
    ROUND(t.total_users * 0.5, 1) AS expected_users,
    ROUND(c.observed_users * 100.0 / NULLIF(t.total_users, 0), 3) AS actual_share_pct,
    ROUND(c.observed_users - (t.total_users * 0.5), 1) AS deviation_users
FROM counts c
INNER JOIN totals t ON c.experiment_id = t.experiment_id
ORDER BY c.experiment_id, c.variant;
