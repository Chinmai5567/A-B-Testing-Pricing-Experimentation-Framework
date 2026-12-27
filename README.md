# A-B-Testing-Pricing-Experimentation-Framework
# A/B Testing & Pricing Experimentation Framework

A zero-setup **Python + SQLite + SQL** experimentation engine built without black-box libraries so every statistical formula—from two-proportion z-tests and Welch's t-tests to chi-square SRM checks, statistical power, and Bonferroni correction—is transparent and interview-ready.

> **Zero setup:** Uses only Python 3's standard library (`math`, `sqlite3`, `csv`, `json`, `random`, `datetime`)—no `pip install` or external database server required.

## Quick Start

```bash
python3 run_pipeline.py
open outputs/dashboard.html
```

This single command:
1. Generates deterministic messy assignment and order logs for two experiments (`EXP-01-FREE-DELIVERY` and `EXP-02-PRICING-BANNER`).
2. Audits and cleans duplicates, flicker users (cross-variant contamination), whale/bot outliers, and missing/inconsistent fields (`data/clean/data_quality_report.json`).
3. Loads indexed relational tables into `data/experiments.db` (SQLite).
4. Runs 5 SQL scripts in `sql/` and executes the pure-Python statistics engine.
5. Exports 7 plain CSVs and builds a standalone light sky-blue tactile dashboard at `outputs/dashboard.html`.

## Headline Results

- **EXP-01 (Free Delivery Threshold ₹799 → ₹499 + Fast Checkout) — SHIP (SRM PASS):**
  - **CVR:** `11.316% → 13.449%` (**+2.133 pp / +18.85% lift**, 95% CI `[+1.333, +2.933]` pp, `p < 0.0001`, power `99.9%`).
  - **Revenue per User:** `₹156.19 → ₹174.96` (**+12.02%**, `p = 0.0013`).
  - **Gross Margin per User:** `₹48.03 → ₹52.82` (**+9.96%**, `p = 0.0078`) — net positive despite AOV dipping `₹1,380 → ₹1,301`.
- **EXP-02 (Pricing Banner) — BLOCK (SRM FAIL):**
  - Naive p-value looks significant (`p = 0.04997`), **but traffic split failed SRM (`47.3% / 52.7%`, χ² = `29.16`, `p < 0.0001`)**. Flagged as invalid.

## Project Structure

```text
ab-testing-experimentation-framework/
├── run_pipeline.py               # Pure-Python stats engine + ETL + HTML dashboard builder
├── data/
│   ├── raw/                      # Messy assignments & orders CSVs
│   ├── clean/                    # Cleaned CSVs + data_quality_report.json
│   └── experiments.db            # Indexed SQLite experiment warehouse
├── sql/
│   ├── 01_experiment_summary.sql # Users, CVR, revenue, RPU, margin/user, AOV
│   ├── 02_srm_check.sql          # Observed vs expected 50/50 split counts
│   ├── 03_daily_novelty_effect.sql # 28-day daily CVR & RPU trend
│   ├── 04_segment_breakdown.sql  # Device, tier & channel slices via UNION ALL
│   └── 05_guardrail_metrics.sql  # Refund rate, delivery fee, order margin, latency
├── outputs/
│   ├── dashboard.html            # Standalone light sky-blue tactile dashboard
│   ├── experiment_summary.csv
│   ├── experiment_results.csv
│   ├── srm_checks.csv
│   ├── daily_trends.csv
│   ├── segment_analysis.csv
│   ├── guardrail_metrics.csv
│   └── sample_size_curve.csv
├── INSIGHTS.md                   # Executive Ship / No-Ship memo
└── LEARNING_GUIDE.md             # Study & interview-prep guide
```

## Statistical Methods Implemented from Scratch

- **Two-Proportion Z-Test** (pooled SE for hypothesis test, unpooled SE for 95% confidence interval, observed power).
- **Welch's Two-Sample T-Test** (unequal variance test for skewed continuous metrics like RPU and Gross Margin/User).
- **Chi-Square SRM Check** (df = 1 goodness-of-fit against expected 50/50 assignment at `p < 0.001`).
- **Bonferroni Multiple-Testing Correction** (`α_adj = 0.05 / 9 = 0.00556` across 9 segment tests).
- **Sample Size & MDE Power Curve** (80% vs. 90% power across 5%–25% relative lifts).
