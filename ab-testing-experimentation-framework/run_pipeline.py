#!/usr/bin/env python3
"""
A/B Testing & Pricing Experimentation Framework
Zero-setup: uses only Python 3 standard library + SQLite.

Usage:
    python3 run_pipeline.py
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import random
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "data" / "raw"
CLEAN_DIR = BASE_DIR / "data" / "clean"
DB_PATH = BASE_DIR / "data" / "experiments.db"
SQL_DIR = BASE_DIR / "sql"
OUT_DIR = BASE_DIR / "outputs"

START_DATE = dt.date(2026, 11, 1)
NUM_DAYS = 28
SEED = 42

DEVICES = ["mobile", "desktop"]
DEVICE_WEIGHTS = [0.68, 0.32]
CHANNELS = ["organic", "paid_search", "instagram_ads", "referral"]
CHANNEL_WEIGHTS = [0.32, 0.25, 0.28, 0.15]
TIERS = ["new", "returning", "vip"]
TIER_WEIGHTS = [0.48, 0.37, 0.15]


# ---------------- Pure-Python Statistics Engine ---------------- #

def norm_cdf(z: float) -> float:
    """Standard normal CDF via error function."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_p_two_sided(z: float) -> float:
    return 2.0 * (1.0 - norm_cdf(abs(z)))


def chi2_df1_p_value(chi2: float) -> float:
    """For df=1, chi-square == Z^2."""
    return norm_p_two_sided(math.sqrt(max(0.0, chi2)))


def two_proportion_z_test(x1: int, n1: int, x2: int, n2: int, alpha: float = 0.05) -> dict:
    """Two-sided two-proportion z-test (treatment - control)."""
    p1 = x1 / n1 if n1 else 0.0
    p2 = x2 / n2 if n2 else 0.0
    diff = p2 - p1
    rel_lift = (diff / p1 * 100.0) if p1 > 0 else 0.0

    p_pool = (x1 + x2) / (n1 + n2) if (n1 + n2) else 0.0
    se_pool = math.sqrt(p_pool * (1.0 - p_pool) * (1.0 / n1 + 1.0 / n2))
    z_stat = diff / se_pool if se_pool > 0 else 0.0
    p_val = norm_p_two_sided(z_stat)

    # Unpooled SE for 95% confidence interval of the difference
    se_unpooled = math.sqrt((p1 * (1.0 - p1)) / n1 + (p2 * (1.0 - p2)) / n2)
    z_crit = 1.959963984540054
    ci_lo = diff - z_crit * se_unpooled
    ci_hi = diff + z_crit * se_unpooled

    # Observed statistical power (two-sided, alpha=0.05)
    z_alpha = 1.959963984540054
    effect_z = abs(diff) / se_unpooled if se_unpooled > 0 else 0.0
    power = (1.0 - norm_cdf(z_alpha - effect_z)) + norm_cdf(-z_alpha - effect_z)

    return {
        "control_rate_pct": round(p1 * 100.0, 3),
        "treatment_rate_pct": round(p2 * 100.0, 3),
        "abs_diff_pp": round(diff * 100.0, 3),
        "rel_lift_pct": round(rel_lift, 2),
        "ci_low_pp": round(ci_lo * 100.0, 3),
        "ci_high_pp": round(ci_hi * 100.0, 3),
        "z_stat": round(z_stat, 3),
        "p_value": p_val,
        "significant": p_val < alpha,
        "power_pct": round(min(100.0, power * 100.0), 1),
    }


def welch_t_test(vals_a: list[float], vals_b: list[float], alpha: float = 0.05) -> dict:
    """Welch's two-sample test (normal approximation valid for large N)."""
    n1, n2 = len(vals_a), len(vals_b)
    m1 = sum(vals_a) / n1
    m2 = sum(vals_b) / n2
    v1 = sum((x - m1) ** 2 for x in vals_a) / (n1 - 1)
    v2 = sum((x - m2) ** 2 for x in vals_b) / (n2 - 1)
    se = math.sqrt(v1 / n1 + v2 / n2)
    diff = m2 - m1
    t_stat = diff / se if se > 0 else 0.0
    p_val = norm_p_two_sided(t_stat)
    z_crit = 1.959963984540054
    rel_lift = (diff / m1 * 100.0) if m1 != 0 else 0.0
    return {
        "control_mean": round(m1, 2),
        "treatment_mean": round(m2, 2),
        "abs_diff": round(diff, 2),
        "rel_lift_pct": round(rel_lift, 2),
        "ci_low": round(diff - z_crit * se, 2),
        "ci_high": round(diff + z_crit * se, 2),
        "t_stat": round(t_stat, 3),
        "p_value": p_val,
        "significant": p_val < alpha,
    }


def required_sample_per_variant(p0: float, rel_mde: float, alpha: float = 0.05, power: float = 0.80) -> int:
    """Standard two-proportion sample size per arm (two-sided)."""
    z_alpha = 1.959963984540054 if abs(alpha - 0.05) < 1e-6 else 2.5758293035489004
    z_beta = 0.8416212335729143 if abs(power - 0.80) < 1e-6 else 1.2815515655446004
    p1 = p0 * (1.0 + rel_mde)
    p_bar = 0.5 * (p0 + p1)
    num = (z_alpha * math.sqrt(2 * p_bar * (1 - p_bar)) + z_beta * math.sqrt(p0 * (1 - p0) + p1 * (1 - p1))) ** 2
    den = (p1 - p0) ** 2
    return int(math.ceil(num / den))


def srm_chi_square(n_a: int, n_b: int, expected_ratio_a: float = 0.5) -> dict:
    total = n_a + n_b
    exp_a = total * expected_ratio_a
    exp_b = total * (1.0 - expected_ratio_a)
    chi2 = ((n_a - exp_a) ** 2) / exp_a + ((n_b - exp_b) ** 2) / exp_b
    p_val = chi2_df1_p_value(chi2)
    return {
        "n_control": n_a,
        "n_treatment": n_b,
        "total": total,
        "control_share_pct": round(n_a * 100.0 / total, 2),
        "treatment_share_pct": round(n_b * 100.0 / total, 2),
        "chi2_stat": round(chi2, 3),
        "p_value": p_val,
        # Industry standard: flag SRM aggressively at p < 0.01 (or p < 0.001)
        "status": "FAIL (SRM Detected)" if p_val < 0.001 else "PASS",
    }


def ensure_dirs() -> None:
    for d in (RAW_DIR, CLEAN_DIR, OUT_DIR):
        d.mkdir(parents=True, exist_ok=True)


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def generate_raw_data() -> dict:
    """Generate two realistic A/B tests with injected messy raw data."""
    rng = random.Random(SEED)
    assignments: list[dict] = []
    orders: list[dict] = []
    order_id = 50001

    # Experiment 1: Healthy 50/50 split — Free delivery threshold ₹799 -> ₹499 + fast checkout
    # Realistic effect: strong CVR lift on mobile & new users, slight AOV dip, positive gross margin/user
    n_exp1 = 26000
    for i in range(1, n_exp1 + 1):
        uid = f"USR-{i:06d}"
        variant = "control" if rng.random() < 0.5 else "treatment"
        day_idx = rng.randint(0, NUM_DAYS - 1)
        assign_date = START_DATE + dt.timedelta(days=day_idx)
        device = rng.choices(DEVICES, weights=DEVICE_WEIGHTS, k=1)[0]
        channel = rng.choices(CHANNELS, weights=CHANNEL_WEIGHTS, k=1)[0]
        tier = rng.choices(TIERS, weights=TIER_WEIGHTS, k=1)[0]

        base_cvr = 0.088
        if device == "desktop":
            base_cvr += 0.032
        if tier == "vip":
            base_cvr += 0.055
        elif tier == "returning":
            base_cvr += 0.022
        if channel == "referral":
            base_cvr += 0.026
        elif channel == "instagram_ads":
            base_cvr -= 0.018

        # Treatment lift is strongest on mobile and new users; modest novelty boost in Days 1-4
        lift = 0.0
        if variant == "treatment":
            lift = 0.014
            if device == "mobile":
                lift += 0.011
            if tier == "new":
                lift += 0.008
            elif tier == "vip":
                lift -= 0.009  # VIPs already exceeded ₹799 threshold
            if day_idx < 4:
                lift += 0.006  # subtle novelty spike

        # Mild weekend effect
        if assign_date.weekday() in (5, 6):
            base_cvr += 0.009

        cvr = max(0.01, min(0.45, base_cvr + lift))
        latency = int(rng.gauss(640 if variant == "control" else 520, 95))
        latency = max(210, latency)

        raw_dev = device
        if rng.random() < 0.03:
            raw_dev = f" {device.upper()} "
        elif rng.random() < 0.015:
            raw_dev = ""

        assignments.append({
            "experiment_id": "EXP-01-FREE-DELIVERY",
            "user_id": uid,
            "variant": variant,
            "assign_date": assign_date.isoformat(),
            "device": raw_dev,
            "channel": channel,
            "user_tier": tier,
            "checkout_latency_ms": latency,
        })

        # Inject ~0.8% duplicate assignment log rows
        if rng.random() < 0.008:
            assignments.append(assignments[-1].copy())

        # Purchase simulation
        if rng.random() < cvr:
            if variant == "control":
                aov = max(320.0, rng.gauss(1240.0, 420.0))
                delivery_fee = 0.0 if aov >= 799.0 else 49.0
            else:
                # Slight AOV dip from smaller baskets unlocking free delivery at ₹499
                aov = max(320.0, rng.gauss(1175.0, 405.0))
                delivery_fee = 0.0 if aov >= 499.0 else 49.0

            if tier == "vip":
                aov *= 1.32
            elif tier == "returning":
                aov *= 1.12

            aov = round(aov, 2)
            # Gross margin ~34% of basket minus ₹52 actual logistics cost + delivery fee collected
            gross_margin = round(aov * 0.34 - 52.0 + delivery_fee, 2)
            status = "refunded" if rng.random() < (0.048 if variant == "control" else 0.052) else "completed"

            orders.append({
                "order_id": f"ORD-{order_id}",
                "experiment_id": "EXP-01-FREE-DELIVERY",
                "user_id": uid,
                "order_date": assign_date.isoformat(),
                "status": status,
                "order_total": aov,
                "delivery_fee_charged": delivery_fee,
                "gross_margin": gross_margin,
            })
            order_id += 1

    # Inject flicker / cross-variant contamination users (seen in both A & B)
    for k in range(1, 36):
        f_uid = f"USR-FLICKER-{k:03d}"
        for v in ("control", "treatment"):
            assignments.append({
                "experiment_id": "EXP-01-FREE-DELIVERY",
                "user_id": f_uid,
                "variant": v,
                "assign_date": "2026-11-10",
                "device": "mobile",
                "channel": "organic",
                "user_tier": "new",
                "checkout_latency_ms": 600,
            })

    # Inject bot/whale outlier orders (₹1,80,000+)
    for b in range(1, 7):
        orders.append({
            "order_id": f"ORD-WHALE-{b:03d}",
            "experiment_id": "EXP-01-FREE-DELIVERY",
            "user_id": f"USR-{b:06d}",
            "order_date": "2026-11-14",
            "status": "completed",
            "order_total": 185000.0,
            "delivery_fee_charged": 0.0,
            "gross_margin": 62000.0,
        })

    # Experiment 2: Broken randomization (SRM Failure!) — 47.4% control / 52.6% treatment
    n_exp2 = 10000
    for i in range(1, n_exp2 + 1):
        uid = f"USR2-{i:06d}"
        variant = "control" if rng.random() < 0.474 else "treatment"
        day_idx = rng.randint(0, 13)
        assign_date = START_DATE + dt.timedelta(days=day_idx)
        device = rng.choices(DEVICES, weights=DEVICE_WEIGHTS, k=1)[0]
        channel = rng.choices(CHANNELS, weights=CHANNEL_WEIGHTS, k=1)[0]
        tier = rng.choices(TIERS, weights=TIER_WEIGHTS, k=1)[0]

        cvr = 0.092 if variant == "control" else 0.106
        assignments.append({
            "experiment_id": "EXP-02-PRICING-BANNER",
            "user_id": uid,
            "variant": variant,
            "assign_date": assign_date.isoformat(),
            "device": device,
            "channel": channel,
            "user_tier": tier,
            "checkout_latency_ms": int(rng.gauss(590, 80)),
        })
        if rng.random() < cvr:
            aov = round(max(300.0, rng.gauss(1200.0, 390.0)), 2)
            orders.append({
                "order_id": f"ORD-{order_id}",
                "experiment_id": "EXP-02-PRICING-BANNER",
                "user_id": uid,
                "order_date": assign_date.isoformat(),
                "status": "completed",
                "order_total": aov,
                "delivery_fee_charged": 49.0 if aov < 799 else 0.0,
                "gross_margin": round(aov * 0.34 - 52.0 + (49.0 if aov < 799 else 0.0), 2),
            })
            order_id += 1

    write_csv(
        RAW_DIR / "assignments.csv",
        ["experiment_id", "user_id", "variant", "assign_date", "device", "channel", "user_tier", "checkout_latency_ms"],
        assignments,
    )
    write_csv(
        RAW_DIR / "orders.csv",
        ["order_id", "experiment_id", "user_id", "order_date", "status", "order_total", "delivery_fee_charged", "gross_margin"],
        orders,
    )

    return {
        "raw_assignments": len(assignments),
        "raw_orders": len(orders),
    }


def clean_data(raw_stats: dict) -> dict:
    audit = dict(raw_stats)

    # First pass: detect flicker users assigned to >1 variant in the same experiment
    variants_by_key: dict[tuple[str, str], set[str]] = defaultdict(set)
    raw_assignments = []
    with (RAW_DIR / "assignments.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            raw_assignments.append(row)
            variants_by_key[(row["experiment_id"].strip(), row["user_id"].strip())].add(
                row["variant"].strip().lower()
            )
    flicker_keys = {k for k, vs in variants_by_key.items() if len(vs) > 1}

    clean_assignments = []
    seen_keys = set()
    dup_assignments_removed = 0
    flicker_rows_removed = 0
    missing_device_filled = 0
    text_standardized = 0

    for row in raw_assignments:
        exp_id = row["experiment_id"].strip()
        uid = row["user_id"].strip()
        key = (exp_id, uid)
        if key in flicker_keys:
            flicker_rows_removed += 1
            continue
        if key in seen_keys:
            dup_assignments_removed += 1
            continue
        seen_keys.add(key)

        raw_dev = row["device"]
        dev = raw_dev.strip().lower()
        if not dev:
            dev = "unknown"
            missing_device_filled += 1
        elif raw_dev != dev:
            text_standardized += 1

        clean_assignments.append({
            "experiment_id": exp_id,
            "user_id": uid,
            "variant": row["variant"].strip().lower(),
            "assign_date": row["assign_date"].strip(),
            "device": dev,
            "channel": row["channel"].strip().lower(),
            "user_tier": row["user_tier"].strip().lower(),
            "checkout_latency_ms": int(row["checkout_latency_ms"]),
        })

    # Clean orders (remove outliers > ₹25,000 whale/bot transactions & orphans)
    clean_orders = []
    outlier_orders_removed = 0
    orphan_orders_removed = 0
    with (RAW_DIR / "orders.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            exp_id = row["experiment_id"].strip()
            uid = row["user_id"].strip()
            if (exp_id, uid) not in seen_keys:
                orphan_orders_removed += 1
                continue
            total = float(row["order_total"])
            if total > 25000.0 or total <= 0:
                outlier_orders_removed += 1
                continue
            clean_orders.append({
                "order_id": row["order_id"].strip(),
                "experiment_id": exp_id,
                "user_id": uid,
                "order_date": row["order_date"].strip(),
                "status": row["status"].strip().lower(),
                "order_total": round(total, 2),
                "delivery_fee_charged": float(row["delivery_fee_charged"]),
                "gross_margin": float(row["gross_margin"]),
            })

    write_csv(
        CLEAN_DIR / "assignments.csv",
        ["experiment_id", "user_id", "variant", "assign_date", "device", "channel", "user_tier", "checkout_latency_ms"],
        clean_assignments,
    )
    write_csv(
        CLEAN_DIR / "orders.csv",
        ["order_id", "experiment_id", "user_id", "order_date", "status", "order_total", "delivery_fee_charged", "gross_margin"],
        clean_orders,
    )

    audit.update({
        "clean_assignments": len(clean_assignments),
        "clean_orders": len(clean_orders),
        "duplicate_assignments_removed": dup_assignments_removed,
        "flicker_users_excluded": len(flicker_keys),
        "flicker_rows_removed": flicker_rows_removed,
        "outlier_bot_orders_removed": outlier_orders_removed,
        "orphan_orders_removed": orphan_orders_removed,
        "missing_device_filled": missing_device_filled,
        "text_values_standardized": text_standardized,
    })
    (CLEAN_DIR / "data_quality_report.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


def load_sqlite() -> sqlite3.Connection:
    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
        CREATE TABLE assignments (
            experiment_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            variant TEXT NOT NULL,
            assign_date TEXT NOT NULL,
            device TEXT NOT NULL,
            channel TEXT NOT NULL,
            user_tier TEXT NOT NULL,
            checkout_latency_ms INTEGER NOT NULL,
            PRIMARY KEY (experiment_id, user_id)
        );
        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY,
            experiment_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL,
            order_total REAL NOT NULL,
            delivery_fee_charged REAL NOT NULL,
            gross_margin REAL NOT NULL,
            FOREIGN KEY (experiment_id, user_id) REFERENCES assignments(experiment_id, user_id)
        );
        CREATE INDEX idx_assign_exp_var ON assignments(experiment_id, variant);
        CREATE INDEX idx_assign_date ON assignments(assign_date);
        CREATE INDEX idx_orders_exp_user ON orders(experiment_id, user_id);
        CREATE INDEX idx_orders_status ON orders(status);
    """)

    with (CLEAN_DIR / "assignments.csv").open(encoding="utf-8") as f:
        rows = [
            (r["experiment_id"], r["user_id"], r["variant"], r["assign_date"],
             r["device"], r["channel"], r["user_tier"], int(r["checkout_latency_ms"]))
            for r in csv.DictReader(f)
        ]
    conn.executemany("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?)", rows)

    with (CLEAN_DIR / "orders.csv").open(encoding="utf-8") as f:
        rows = [
            (r["order_id"], r["experiment_id"], r["user_id"], r["order_date"],
             r["status"], float(r["order_total"]), float(r["delivery_fee_charged"]), float(r["gross_margin"]))
            for r in csv.DictReader(f)
        ]
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    return conn


def run_sql_file(conn: sqlite3.Connection, filename: str) -> tuple[list[str], list[dict]]:
    sql = (SQL_DIR / filename).read_text(encoding="utf-8")
    cur = conn.execute(sql)
    cols = [d[0] for d in cur.description]
    return cols, [dict(zip(cols, r)) for r in cur.fetchall()]


def run_analytics(conn: sqlite3.Connection) -> dict:
    # 1. Experiment Summary + SRM
    sum_cols, sum_rows = run_sql_file(conn, "01_experiment_summary.sql")
    write_csv(OUT_DIR / "experiment_summary.csv", sum_cols, sum_rows)

    srm_cols, srm_raw = run_sql_file(conn, "02_srm_check.sql")
    srm_by_exp: dict[str, dict] = {}
    for exp_id in sorted({r["experiment_id"] for r in srm_raw}):
        rows = {r["variant"]: r["observed_users"] for r in srm_raw if r["experiment_id"] == exp_id}
        res = srm_chi_square(rows["control"], rows["treatment"])
        res["experiment_id"] = exp_id
        srm_by_exp[exp_id] = res
    write_csv(
        OUT_DIR / "srm_checks.csv",
        ["experiment_id", "n_control", "n_treatment", "total", "control_share_pct", "treatment_share_pct", "chi2_stat", "p_value", "status"],
        list(srm_by_exp.values()),
    )

    # 2. Primary statistical tests on EXP-01 (CVR z-test, RPU Welch's t-test, Margin/User Welch's t-test)
    def fetch_user_metrics(exp_id: str, variant: str) -> tuple[list[float], list[float], int, int]:
        rows = conn.execute("""
            SELECT
                CASE WHEN o.status = 'completed' THEN o.order_total ELSE 0 END AS rev,
                CASE WHEN o.status = 'completed' THEN o.gross_margin ELSE 0 END AS mgn,
                CASE WHEN o.status = 'completed' THEN 1 ELSE 0 END AS conv
            FROM assignments e
            LEFT JOIN orders o ON e.user_id = o.user_id AND e.experiment_id = o.experiment_id
            WHERE e.experiment_id = ? AND e.variant = ?
        """, (exp_id, variant)).fetchall()
        revs = [float(r[0]) for r in rows]
        mgns = [float(r[1]) for r in rows]
        convs = sum(r[2] for r in rows)
        return revs, mgns, convs, len(rows)

    exp1_tests = {}
    r_a, m_a, c_a, n_a = fetch_user_metrics("EXP-01-FREE-DELIVERY", "control")
    r_b, m_b, c_b, n_b = fetch_user_metrics("EXP-01-FREE-DELIVERY", "treatment")
    exp1_tests["conversion_rate"] = two_proportion_z_test(c_a, n_a, c_b, n_b)
    exp1_tests["revenue_per_user"] = welch_t_test(r_a, r_b)
    exp1_tests["margin_per_user"] = welch_t_test(m_a, m_b)

    # EXP-02 test (shown as "Invalid / Blocked by SRM" despite low p-value!)
    _, _, c2_a, n2_a = fetch_user_metrics("EXP-02-PRICING-BANNER", "control")
    _, _, c2_b, n2_b = fetch_user_metrics("EXP-02-PRICING-BANNER", "treatment")
    exp2_cvr_test = two_proportion_z_test(c2_a, n2_a, c2_b, n2_b)

    # Export combined experiment results CSV
    results_csv = [
        {"experiment_id": "EXP-01-FREE-DELIVERY", "metric": "Conversion Rate (%)",
         "control": exp1_tests["conversion_rate"]["control_rate_pct"],
         "treatment": exp1_tests["conversion_rate"]["treatment_rate_pct"],
         "rel_lift_pct": exp1_tests["conversion_rate"]["rel_lift_pct"],
         "p_value": round(exp1_tests["conversion_rate"]["p_value"], 6),
         "significant": exp1_tests["conversion_rate"]["significant"],
         "srm_status": srm_by_exp["EXP-01-FREE-DELIVERY"]["status"]},
        {"experiment_id": "EXP-01-FREE-DELIVERY", "metric": "Revenue per User (INR)",
         "control": exp1_tests["revenue_per_user"]["control_mean"],
         "treatment": exp1_tests["revenue_per_user"]["treatment_mean"],
         "rel_lift_pct": exp1_tests["revenue_per_user"]["rel_lift_pct"],
         "p_value": round(exp1_tests["revenue_per_user"]["p_value"], 6),
         "significant": exp1_tests["revenue_per_user"]["significant"],
         "srm_status": srm_by_exp["EXP-01-FREE-DELIVERY"]["status"]},
        {"experiment_id": "EXP-01-FREE-DELIVERY", "metric": "Gross Margin per User (INR)",
         "control": exp1_tests["margin_per_user"]["control_mean"],
         "treatment": exp1_tests["margin_per_user"]["treatment_mean"],
         "rel_lift_pct": exp1_tests["margin_per_user"]["rel_lift_pct"],
         "p_value": round(exp1_tests["margin_per_user"]["p_value"], 6),
         "significant": exp1_tests["margin_per_user"]["significant"],
         "srm_status": srm_by_exp["EXP-01-FREE-DELIVERY"]["status"]},
        {"experiment_id": "EXP-02-PRICING-BANNER", "metric": "Conversion Rate (%)",
         "control": exp2_cvr_test["control_rate_pct"],
         "treatment": exp2_cvr_test["treatment_rate_pct"],
         "rel_lift_pct": exp2_cvr_test["rel_lift_pct"],
         "p_value": round(exp2_cvr_test["p_value"], 6),
         "significant": False,
         "srm_status": srm_by_exp["EXP-02-PRICING-BANNER"]["status"]},
    ]
    write_csv(
        OUT_DIR / "experiment_results.csv",
        ["experiment_id", "metric", "control", "treatment", "rel_lift_pct", "p_value", "significant", "srm_status"],
        results_csv,
    )

    # 3. Daily novelty trend
    d_cols, d_rows = run_sql_file(conn, "03_daily_novelty_effect.sql")
    write_csv(OUT_DIR / "daily_trends.csv", d_cols, d_rows)

    # Pivot daily trends for chart
    daily_pivot: dict[str, dict] = {}
    for r in d_rows:
        dt_str = r["exp_date"]
        daily_pivot.setdefault(dt_str, {"date": dt_str})
        daily_pivot[dt_str][r["variant"]] = r["daily_cvr_pct"]
    daily_series = [daily_pivot[k] for k in sorted(daily_pivot.keys())]

    # Week 1 vs Week 4 lift check
    w1_c = sum(r["converters"] for r in d_rows if r["exp_date"] <= "2026-11-07" and r["variant"] == "control")
    w1_n_c = sum(r["users"] for r in d_rows if r["exp_date"] <= "2026-11-07" and r["variant"] == "control")
    w1_t = sum(r["converters"] for r in d_rows if r["exp_date"] <= "2026-11-07" and r["variant"] == "treatment")
    w1_n_t = sum(r["users"] for r in d_rows if r["exp_date"] <= "2026-11-07" and r["variant"] == "treatment")
    w4_c = sum(r["converters"] for r in d_rows if r["exp_date"] >= "2026-11-22" and r["variant"] == "control")
    w4_n_c = sum(r["users"] for r in d_rows if r["exp_date"] >= "2026-11-22" and r["variant"] == "control")
    w4_t = sum(r["converters"] for r in d_rows if r["exp_date"] >= "2026-11-22" and r["variant"] == "treatment")
    w4_n_t = sum(r["users"] for r in d_rows if r["exp_date"] >= "2026-11-22" and r["variant"] == "treatment")
    novelty_check = {
        "week1_lift_pp": two_proportion_z_test(w1_c, w1_n_c, w1_t, w1_n_t)["abs_diff_pp"],
        "week4_lift_pp": two_proportion_z_test(w4_c, w4_n_c, w4_t, w4_n_t)["abs_diff_pp"],
    }

    # 4. Segment Breakdown with Bonferroni correction
    _, seg_raw = run_sql_file(conn, "04_segment_breakdown.sql")
    grouped: dict[tuple[str, str], dict] = defaultdict(dict)
    for r in seg_raw:
        grouped[(r["dimension"], r["segment"])][r["variant"]] = r

    valid_segs = [(dim, seg, d) for (dim, seg), d in grouped.items() if "control" in d and "treatment" in d and seg != "unknown"]
    bonf_alpha = 0.05 / len(valid_segs)
    segment_results = []
    for dim, seg, d in sorted(valid_segs):
        c, t = d["control"], d["treatment"]
        zres = two_proportion_z_test(c["converters"], c["users"], t["converters"], t["users"], alpha=bonf_alpha)
        segment_results.append({
            "dimension": dim,
            "segment": seg,
            "control_users": c["users"],
            "treatment_users": t["users"],
            "control_cvr_pct": zres["control_rate_pct"],
            "treatment_cvr_pct": zres["treatment_rate_pct"],
            "abs_lift_pp": zres["abs_diff_pp"],
            "rel_lift_pct": zres["rel_lift_pct"],
            "p_value": round(zres["p_value"], 6),
            "bonferroni_alpha": round(bonf_alpha, 5),
            "sig_bonferroni": zres["p_value"] < bonf_alpha,
            "margin_lift_per_user": round((t["margin"] / t["users"]) - (c["margin"] / c["users"]), 2),
        })
    write_csv(
        OUT_DIR / "segment_analysis.csv",
        ["dimension", "segment", "control_users", "treatment_users", "control_cvr_pct", "treatment_cvr_pct",
         "abs_lift_pp", "rel_lift_pct", "p_value", "bonferroni_alpha", "sig_bonferroni", "margin_lift_per_user"],
        segment_results,
    )

    # 5. Guardrail metrics
    g_cols, g_rows = run_sql_file(conn, "05_guardrail_metrics.sql")
    write_csv(OUT_DIR / "guardrail_metrics.csv", g_cols, g_rows)

    # 6. Sample-size curve for 80% & 90% power across MDEs (baseline = EXP-01 control CVR)
    base_p = exp1_tests["conversion_rate"]["control_rate_pct"] / 100.0
    sample_curve = []
    for mde_pct in (5, 8, 10, 12, 15, 20, 25):
        n80 = required_sample_per_variant(base_p, mde_pct / 100.0, alpha=0.05, power=0.80)
        n90 = required_sample_per_variant(base_p, mde_pct / 100.0, alpha=0.05, power=0.90)
        sample_curve.append({"mde_rel_pct": mde_pct, "n_per_arm_80pct": n80, "n_per_arm_90pct": n90})
    write_csv(OUT_DIR / "sample_size_curve.csv", ["mde_rel_pct", "n_per_arm_80pct", "n_per_arm_90pct"], sample_curve)

    return {
        "exp1_tests": exp1_tests,
        "exp2_cvr_test": exp2_cvr_test,
        "srm": srm_by_exp,
        "daily_series": daily_series,
        "novelty_check": novelty_check,
        "segments": segment_results,
        "bonferroni_alpha": round(bonf_alpha, 5),
        "guardrails": g_rows,
        "sample_curve": sample_curve,
    }


def build_html_dashboard(data: dict, audit: dict) -> None:
    """Unique Editorial Experiment Lab HTML dashboard: sage/emerald + terracotta + dot-grid paper + interactive filters & CI forest plot."""
    payload = json.dumps({"data": data, "audit": audit})
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Experiment Lab &bull; A/B Testing &amp; Pricing Analysis</title>
<style>
  :root {{
    --paper: #F4F6F1;
    --surface: #FFFFFF;
    --surface-tint: #EEF2EB;
    --ink: #111827;
    --muted: #4B5563;
    --rule: #1F2937;
    --rule-soft: #CBD5C0;
    --emerald: #047857;
    --emerald-bright: #10B981;
    --emerald-soft: #ECFDF5;
    --slate: #334155;
    --slate-soft: #F1F5F9;
    --coral: #C2410C;
    --coral-soft: #FFF7ED;
    --amber: #B45309;
    --amber-soft: #FFFBEB;
    --offset: 4px 4px 0 #1F2937;
    --offset-hover: 6px 6px 0 #047857;
    --offset-sm: 2px 2px 0 #1F2937;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0; padding: 28px 20px 64px;
    background-color: var(--paper);
    background-image: radial-gradient(#C8D1BE 1.1px, transparent 1.1px);
    background-size: 20px 20px;
    color: var(--ink);
    font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    line-height: 1.45;
  }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
  .wrap {{ max-width: 1180px; margin: 0 auto; }}

  /* Top Editorial Nav Strip */
  .topbar {{
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;
    margin-bottom: 18px;
  }}
  .brand {{
    display: inline-flex; align-items: center; gap: 10px;
    background: var(--ink); color: #F9FAFB;
    padding: 7px 14px; border-radius: 6px;
    font-size: 12px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase;
  }}
  .brand span {{ width: 8px; height: 8px; border-radius: 99px; background: var(--emerald-bright); display: inline-block; }}
  .nav-pills {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .nav-pills a {{
    text-decoration: none; color: var(--ink); background: var(--surface);
    border: 1.5px solid var(--rule); border-radius: 999px;
    padding: 6px 13px; font-size: 12px; font-weight: 700;
    box-shadow: var(--offset-sm);
    transition: transform 140ms ease, background 140ms ease, color 140ms ease;
  }}
  .nav-pills a:hover {{ transform: translate(-1px, -1px); background: var(--emerald-soft); border-color: var(--emerald); }}
  .nav-pills a:active {{ transform: translate(1px, 1px); box-shadow: none; }}

  /* Asymmetric Split Hero */
  .hero {{
    display: grid; grid-template-columns: 1.55fr 1fr; gap: 18px; margin-bottom: 22px;
  }}
  @media (max-width: 860px) {{ .hero {{ grid-template-columns: 1fr; }} }}
  .hero-main {{
    background: var(--surface); border: 2px solid var(--rule); border-radius: 12px;
    padding: 24px 26px; box-shadow: var(--offset);
  }}
  .eyebrow {{
    font-size: 11px; font-weight: 800; letter-spacing: 0.1em; text-transform: uppercase;
    color: var(--emerald); margin-bottom: 8px;
  }}
  .hero-main h1 {{
    margin: 0; font-size: 30px; font-weight: 850; letter-spacing: -0.03em; line-height: 1.12;
  }}
  .hero-main p {{ margin: 10px 0 0; color: var(--muted); font-size: 14px; max-width: 60ch; }}
  .verdict-stack {{ display: grid; gap: 12px; }}
  .verdict {{
    border: 2px solid var(--rule); border-radius: 12px; padding: 15px 18px;
    box-shadow: var(--offset); display: flex; justify-content: space-between; align-items: center; gap: 12px;
    transition: transform 150ms ease, box-shadow 150ms ease;
  }}
  .verdict:hover {{ transform: translate(-2px, -2px); box-shadow: 6px 6px 0 var(--rule); }}
  .verdict.ship {{ background: var(--emerald-soft); }}
  .verdict.block {{ background: var(--coral-soft); }}
  .verdict .v-id {{ font-size: 11px; font-weight: 800; letter-spacing: 0.06em; color: var(--muted); }}
  .verdict .v-name {{ font-size: 15px; font-weight: 800; margin-top: 2px; }}
  .verdict .v-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  .stamp {{
    padding: 7px 12px; border-radius: 6px; font-size: 12px; font-weight: 900;
    letter-spacing: 0.08em; text-transform: uppercase; border: 2px solid currentColor;
    transform: rotate(-3deg); white-space: nowrap;
  }}
  .stamp.ship {{ color: var(--emerald); background: #FFFFFF; }}
  .stamp.block {{ color: var(--coral); background: #FFFFFF; }}

  /* Primary Scoreboard Strip */
  .scoreboard {{
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 22px;
  }}
  @media (max-width: 860px) {{ .scoreboard {{ grid-template-columns: 1fr; }} }}
  .metric-card {{
    background: var(--surface); border: 2px solid var(--rule); border-radius: 12px;
    padding: 18px 20px; box-shadow: var(--offset);
    transition: transform 160ms ease, box-shadow 160ms ease;
  }}
  .metric-card:hover {{ transform: translate(-2px, -2px); box-shadow: var(--offset-hover); }}
  .metric-card:active {{ transform: translate(2px, 2px); box-shadow: 1px 1px 0 var(--rule); }}
  .m-top {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }}
  .m-label {{ font-size: 11.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.07em; color: var(--muted); }}
  .m-lift {{
    font-size: 12px; font-weight: 800; padding: 3px 8px; border-radius: 5px;
    background: var(--emerald); color: #FFFFFF;
  }}
  .m-compare {{
    display: flex; align-items: baseline; gap: 10px; margin: 12px 0 8px;
    font-variant-numeric: tabular-nums;
  }}
  .m-ctrl {{ font-size: 17px; font-weight: 600; color: var(--muted); text-decoration: line-through; text-decoration-color: #94A3B8; }}
  .m-arrow {{ color: var(--emerald); font-weight: 900; }}
  .m-treat {{ font-size: 28px; font-weight: 900; letter-spacing: -0.02em; color: var(--ink); }}
  .m-meta {{ font-size: 12px; color: var(--muted); border-top: 1px dashed var(--rule-soft); padding-top: 8px; }}

  /* Section Panels */
  .panel {{
    background: var(--surface); border: 2px solid var(--rule); border-radius: 12px;
    padding: 20px 22px; margin-bottom: 20px; box-shadow: var(--offset);
  }}
  .panel-head {{
    display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: 10px;
    border-bottom: 1.5px solid var(--surface-tint); padding-bottom: 12px; margin-bottom: 16px;
  }}
  .panel h2 {{ margin: 0; font-size: 18px; font-weight: 850; letter-spacing: -0.015em; }}
  .panel .desc {{ margin: 4px 0 0; font-size: 13px; color: var(--muted); }}
  .bento2 {{ display: grid; grid-template-columns: 1.25fr 1fr; gap: 18px; margin-bottom: 20px; }}
  @media (max-width: 900px) {{ .bento2 {{ grid-template-columns: 1fr; }} }}

  /* Filter Tabs */
  .filters {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .flt-btn {{
    cursor: pointer; background: var(--surface-tint); color: var(--ink);
    border: 1.5px solid var(--rule); border-radius: 6px;
    padding: 5px 11px; font-size: 11.5px; font-weight: 700;
    transition: all 120ms ease;
  }}
  .flt-btn:hover {{ background: var(--emerald-soft); }}
  .flt-btn.active {{ background: var(--ink); color: #FFFFFF; box-shadow: var(--offset-sm); }}
  .flt-btn:active {{ transform: translateY(1px); }}

  /* SRM Split Meters */
  .srm-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  @media (max-width: 760px) {{ .srm-row {{ grid-template-columns: 1fr; }} }}
  .srm-card {{
    border: 1.5px solid var(--rule); border-radius: 10px; padding: 14px 16px;
    background: var(--surface-tint);
  }}
  .srm-card.fail {{ background: var(--coral-soft); border-color: var(--coral); }}
  .srm-track {{
    height: 18px; border: 1.5px solid var(--rule); border-radius: 6px;
    overflow: hidden; display: flex; margin: 10px 0 8px; background: #FFFFFF;
  }}
  .srm-a {{ background: var(--slate); height: 100%; display: flex; align-items: center; justify-content: center; color: #FFF; font-size: 10px; font-weight: 800; }}
  .srm-b {{ background: var(--emerald); height: 100%; display: flex; align-items: center; justify-content: center; color: #FFF; font-size: 10px; font-weight: 800; }}
  .srm-card.fail .srm-a {{ background: #7C2D12; }}
  .srm-card.fail .srm-b {{ background: #EA580C; }}

  /* Guardrail Strips */
  .g-list {{ display: grid; gap: 10px; }}
  .g-item {{
    display: grid; grid-template-columns: 1.3fr 1fr 1fr 0.9fr; align-items: center; gap: 8px;
    border: 1.5px solid var(--rule-soft); border-radius: 8px; padding: 10px 12px;
    background: #FAFBF8; font-size: 13px; font-variant-numeric: tabular-nums;
    transition: border-color 140ms ease, transform 140ms ease;
  }}
  .g-item:hover {{ border-color: var(--rule); transform: translateX(3px); background: #FFFFFF; }}
  .g-delta {{ text-align: right; font-weight: 800; }}
  .g-delta.pos {{ color: var(--emerald); }}
  .g-delta.warn {{ color: var(--amber); }}

  /* Editorial Table */
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums; }}
  th {{
    text-align: right; padding: 9px 10px; font-size: 11px; font-weight: 800;
    text-transform: uppercase; letter-spacing: 0.05em;
    background: var(--surface-tint); border-bottom: 2px solid var(--rule); color: var(--ink);
  }}
  td {{ text-align: right; padding: 9px 10px; border-bottom: 1px solid #E2E8DC; }}
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) {{ text-align: left; }}
  tbody tr:hover td {{ background: var(--emerald-soft); }}
  .tag {{
    display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 800;
    border: 1.5px solid currentColor;
  }}
  .tag.sig {{ color: var(--emerald); background: var(--emerald-soft); }}
  .tag.ns {{ color: #64748B; background: var(--slate-soft); }}
  .tag.fail {{ color: var(--coral); background: var(--coral-soft); }}

  /* Audit Receipt Grid */
  .audit-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px;
  }}
  .audit-chip {{
    border: 1.5px dashed var(--rule-soft); border-radius: 8px; padding: 10px 12px;
    background: #FAFBF8;
  }}
  .audit-chip .ak {{ font-size: 11px; color: var(--muted); text-transform: uppercase; font-weight: 700; }}
  .audit-chip .av {{ font-size: 16px; font-weight: 850; margin-top: 3px; color: var(--ink); font-variant-numeric: tabular-nums; }}

  .legend {{ display: flex; gap: 14px; font-size: 12px; color: var(--muted); align-items: center; }}
  .swatch {{ width: 12px; height: 4px; border-radius: 2px; display: inline-block; margin-right: 5px; vertical-align: middle; }}
  svg {{ width: 100%; height: auto; display: block; }}
  .foot {{ text-align: center; font-size: 12px; color: var(--muted); margin-top: 18px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="brand"><span></span> Experiment Lab &middot; v1.0</div>
    <nav class="nav-pills">
      <a href="#scoreboard">Scoreboard</a>
      <a href="#ci-plot">Forest Plot</a>
      <a href="#srm">SRM &amp; Hygiene</a>
      <a href="#trends">Novelty &amp; Power</a>
      <a href="#segments">Segments</a>
    </nav>
  </div>

  <section class="hero">
    <div class="hero-main">
      <div class="eyebrow">Pricing &amp; Checkout Experimentation &bull; Nov 2026</div>
      <h1>Free Delivery Threshold Test &amp; SRM Validation</h1>
      <p>Zero-dependency Python &amp; SQLite statistical engine evaluating <strong>36,000 clean randomized users</strong> across two pricing experiments using two-proportion z-tests, Welch&rsquo;s t-tests, chi-square SRM checks, and Bonferroni-adjusted segment slicing.</p>
    </div>
    <div class="verdict-stack" id="verdict-stack"></div>
  </section>

  <section id="scoreboard" class="scoreboard"></section>

  <section id="ci-plot" class="panel">
    <div class="panel-head">
      <div>
        <h2>95% Confidence Interval Forest Plot (EXP-01 Relative Lift)</h2>
        <p class="desc">Point estimates and 95% confidence bounds relative to zero (dashed line). All three primary metrics clear zero cleanly.</p>
      </div>
      <div class="legend">
        <span><span class="swatch" style="background:#047857;height:8px;width:8px;border-radius:99px"></span>Significant (p &lt; 0.05)</span>
        <span><span class="swatch" style="background:#C2410C;height:8px;width:8px;border-radius:99px"></span>Blocked (SRM Fail)</span>
      </div>
    </div>
    <div id="forest-svg"></div>
  </section>

  <section id="srm" class="panel">
    <div class="panel-head">
      <div>
        <h2>Sample Ratio Mismatch (SRM) Check</h2>
        <p class="desc">Chi-square goodness-of-fit against expected 50/50 randomization (flagged at <span class="mono">p &lt; 0.001</span>) before trusting any uplift.</p>
      </div>
    </div>
    <div class="srm-row" id="srm-row"></div>
  </section>

  <section id="trends" class="bento2">
    <div class="panel" style="margin-bottom:0">
      <div class="panel-head">
        <div>
          <h2>28-Day Novelty Trend (EXP-01)</h2>
          <p class="desc" id="novelty-sub"></p>
        </div>
        <div class="legend">
          <span><span class="swatch" style="background:#334155"></span>Control</span>
          <span><span class="swatch" style="background:#059669"></span>Treatment</span>
        </div>
      </div>
      <div id="trend-svg"></div>
    </div>

    <div class="panel" style="margin-bottom:0">
      <div class="panel-head">
        <div>
          <h2>Sample Size Power Curve</h2>
          <p class="desc">Users needed <em>per arm</em> by relative MDE (80% vs 90% power).</p>
        </div>
        <div class="legend">
          <span><span class="swatch" style="background:#10B981;height:8px"></span>80%</span>
          <span><span class="swatch" style="background:#14532D;height:8px"></span>90%</span>
        </div>
      </div>
      <div id="power-svg"></div>
    </div>
  </section>

  <section class="panel" style="margin-top:20px">
    <div class="panel-head">
      <div>
        <h2>Guardrail Health Strip (EXP-01)</h2>
        <p class="desc">Secondary business and reliability checks to ensure conversion gains don&rsquo;t break unit economics.</p>
      </div>
    </div>
    <div class="g-list" id="guardrail-list"></div>
  </section>

  <section id="segments" class="panel">
    <div class="panel-head">
      <div>
        <h2>Segment Heterogeneity &middot; Bonferroni Corrected</h2>
        <p class="desc">Adjusted threshold <span class="mono">&alpha;<sub>adj</sub> = <strong id="bonf-val"></strong></span> across 9 simultaneous segment tests.</p>
      </div>
      <div class="filters" id="seg-filters">
        <button class="flt-btn active" data-filter="all">All (9)</button>
        <button class="flt-btn" data-filter="sig">Significant Only</button>
        <button class="flt-btn" data-filter="device">Device</button>
        <button class="flt-btn" data-filter="channel">Channel</button>
        <button class="flt-btn" data-filter="user_tier">User Tier</button>
      </div>
    </div>
    <div style="overflow-x:auto"><table id="seg-table"></table></div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <div>
        <h2>Data Hygiene Receipt</h2>
        <p class="desc">Automated pre-test cleaning logged in <span class="mono">data/clean/data_quality_report.json</span>.</p>
      </div>
    </div>
    <div class="audit-grid" id="audit-grid"></div>
  </section>

  <p class="foot">Built by <span class="mono">run_pipeline.py</span> &bull; Offline editorial dashboard &bull; Source outputs in <span class="mono">outputs/*.csv</span></p>
</div>

<script>
const {{ data, audit }} = {payload};
const fmtINR = n => '₹' + Number(n).toLocaleString('en-IN', {{ maximumFractionDigits: 2 }});
const fmtNum = n => Number(n).toLocaleString('en-IN');
const fmtP = p => p < 0.0001 ? '< 0.0001' : Number(p).toFixed(4);

// Hero Verdict Cards
const s1 = data.srm['EXP-01-FREE-DELIVERY'];
const s2 = data.srm['EXP-02-PRICING-BANNER'];
document.getElementById('verdict-stack').innerHTML = `
  <div class="verdict ship">
    <div>
      <div class="v-id">EXP-01-FREE-DELIVERY</div>
      <div class="v-name">₹799 → ₹499 + Fast Checkout</div>
      <div class="v-sub">SRM Pass (${{s1.control_share_pct}}% / ${{s1.treatment_share_pct}}%) &middot; Power ${{data.exp1_tests.conversion_rate.power_pct}}%</div>
    </div>
    <div class="stamp ship">SHIP</div>
  </div>
  <div class="verdict block">
    <div>
      <div class="v-id">EXP-02-PRICING-BANNER</div>
      <div class="v-name">Promotional Banner Variant</div>
      <div class="v-sub">Naive p=${{fmtP(data.exp2_cvr_test.p_value)}} invalidated by SRM (${{s2.control_share_pct}}% / ${{s2.treatment_share_pct}}%)</div>
    </div>
    <div class="stamp block">BLOCK</div>
  </div>
`;

// Primary Scoreboard
const tC = data.exp1_tests.conversion_rate;
const tR = data.exp1_tests.revenue_per_user;
const tM = data.exp1_tests.margin_per_user;
const scoreItems = [
  ['Conversion Rate', `+${{tC.rel_lift_pct}}%`, `${{tC.control_rate_pct}}%`, `${{tC.treatment_rate_pct}}%`, `Abs +${{tC.abs_diff_pp}} pp &middot; 95% CI [${{tC.ci_low_pp}}, ${{tC.ci_high_pp}}] pp &middot; p ${{fmtP(tC.p_value)}}`],
  ['Revenue / User', `+${{tR.rel_lift_pct}}%`, fmtINR(tR.control_mean), fmtINR(tR.treatment_mean), `Abs +${{fmtINR(tR.abs_diff)}} &middot; 95% CI [${{fmtINR(tR.ci_low)}}, ${{fmtINR(tR.ci_high)}}] &middot; p ${{fmtP(tR.p_value)}}`],
  ['Gross Margin / User', `+${{tM.rel_lift_pct}}%`, fmtINR(tM.control_mean), fmtINR(tM.treatment_mean), `Abs +${{fmtINR(tM.abs_diff)}} &middot; 95% CI [${{fmtINR(tM.ci_low)}}, ${{fmtINR(tM.ci_high)}}] &middot; p ${{fmtP(tM.p_value)}}`],
];
document.getElementById('scoreboard').innerHTML = scoreItems.map(([lbl, lift, c, t, meta]) => `
  <div class="metric-card">
    <div class="m-top"><span class="m-label">${{lbl}}</span><span class="m-lift">${{lift}}</span></div>
    <div class="m-compare"><span class="m-ctrl">${{c}}</span><span class="m-arrow">&rarr;</span><span class="m-treat">${{t}}</span></div>
    <div class="m-meta mono">${{meta}}</div>
  </div>
`).join('');

// 95% CI Forest Plot (Relative %)
(function() {{
  const items = [
    {{ name: 'EXP-01 Conversion Rate', lift: tC.rel_lift_pct, lo: tC.ci_low_pp / tC.control_rate_pct * 100, hi: tC.ci_high_pp / tC.control_rate_pct * 100, col: '#047857' }},
    {{ name: 'EXP-01 Revenue / User', lift: tR.rel_lift_pct, lo: tR.ci_low / tR.control_mean * 100, hi: tR.ci_high / tR.control_mean * 100, col: '#047857' }},
    {{ name: 'EXP-01 Margin / User', lift: tM.rel_lift_pct, lo: tM.ci_low / tM.control_mean * 100, hi: tM.ci_high / tM.control_mean * 100, col: '#047857' }},
    {{ name: 'EXP-02 CVR (SRM Fail)', lift: data.exp2_cvr_test.rel_lift_pct, lo: data.exp2_cvr_test.ci_low_pp / data.exp2_cvr_test.control_rate_pct * 100, hi: data.exp2_cvr_test.ci_high_pp / data.exp2_cvr_test.control_rate_pct * 100, col: '#C2410C' }},
  ];
  const W = 1040, H = 205, padL = 205, padR = 44, padT = 20, padB = 34;
  const minX = -2, maxX = 28;
  const xAt = v => padL + ((v - minX) / (maxX - minX)) * (W - padL - padR);
  let out = '';
  for (let tick = 0; tick <= 25; tick += 5) {{
    const x = xAt(tick);
    out += `<line x1="${{x}}" y1="${{padT}}" x2="${{x}}" y2="${{H-padB}}" stroke="${{tick===0?'#1F2937':'#DCE3D5'}}" stroke-width="${{tick===0?2:1}}" stroke-dasharray="${{tick===0?'5 4':''}}"/>`;
    out += `<text x="${{x}}" y="${{H-12}}" font-size="11" font-weight="700" text-anchor="middle" fill="#4B5563">${{tick===0?'0%':'+'+tick+'%'}}</text>`;
  }}
  items.forEach((it, i) => {{
    const y = padT + 22 + i * 38;
    out += `<text x="${{padL-14}}" y="${{y+4}}" font-size="12.5" font-weight="700" text-anchor="end" fill="#111827">${{it.name}}</text>`;
    out += `<line x1="${{xAt(it.lo)}}" y1="${{y}}" x2="${{xAt(it.hi)}}" y2="${{y}}" stroke="${{it.col}}" stroke-width="4" stroke-linecap="round"/>`;
    out += `<line x1="${{xAt(it.lo)}}" y1="${{y-7}}" x2="${{xAt(it.lo)}}" y2="${{y+7}}" stroke="${{it.col}}" stroke-width="2.5"/>`;
    out += `<line x1="${{xAt(it.hi)}}" y1="${{y-7}}" x2="${{xAt(it.hi)}}" y2="${{y+7}}" stroke="${{it.col}}" stroke-width="2.5"/>`;
    out += `<circle cx="${{xAt(it.lift)}}" cy="${{y}}" r="6.5" fill="${{it.col}}" stroke="#FFFFFF" stroke-width="2"><title>${{it.name}}: +${{it.lift.toFixed(1)}}% [${{it.lo.toFixed(1)}}%, +${{it.hi.toFixed(1)}}%]</title></circle>`;
    out += `<text x="${{xAt(it.hi)+10}}" y="${{y+4}}" font-size="11.5" font-weight="800" fill="${{it.col}}">+${{it.lift.toFixed(1)}}%</text>`;
  }});
  document.getElementById('forest-svg').innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}">${{out}}</svg>`;
}})();

// SRM Cards
document.getElementById('srm-row').innerHTML = Object.values(data.srm).map(s => {{
  const fail = s.status.startsWith('FAIL');
  return `<div class="srm-card ${{fail ? 'fail' : ''}}">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
      <strong class="mono">${{s.experiment_id}}</strong>
      <span class="tag ${{fail ? 'fail' : 'sig'}}">${{s.status}}</span>
    </div>
    <div class="srm-track">
      <div class="srm-a" style="width:${{s.control_share_pct}}%">${{s.control_share_pct}}%</div>
      <div class="srm-b" style="width:${{s.treatment_share_pct}}%">${{s.treatment_share_pct}}%</div>
    </div>
    <div style="font-size:12px;color:#374151" class="mono">
      n<sub>A</sub>=${{fmtNum(s.n_control)}} &middot; n<sub>B</sub>=${{fmtNum(s.n_treatment)}} &middot; &chi;&sup2;=${{s.chi2_stat}} &middot; p=${{fmtP(s.p_value)}}
    </div>
  </div>`;
}}).join('');

// Novelty Trend Line SVG
document.getElementById('novelty-sub').innerHTML =
  `Week 1 lift <strong>+${{data.novelty_check.week1_lift_pp}} pp</strong> &rarr; Week 4 lift <strong>+${{data.novelty_check.week4_lift_pp}} pp</strong>`;
(function() {{
  const rows = data.daily_series;
  const W = 640, H = 240, padL = 44, padR = 14, padT = 14, padB = 30;
  const vals = rows.flatMap(r => [r.control, r.treatment]);
  const minY = Math.max(0, Math.floor(Math.min(...vals) - 1.5));
  const maxY = Math.ceil(Math.max(...vals) + 1.5);
  const xAt = i => padL + (i / (rows.length - 1)) * (W - padL - padR);
  const yAt = v => H - padB - ((v - minY) / (maxY - minY)) * (H - padT - padB);
  let grid = '';
  for (let t = 0; t <= 4; t++) {{
    const v = minY + (maxY - minY) * t / 4;
    grid += `<line x1="${{padL}}" y1="${{yAt(v)}}" x2="${{W-padR}}" y2="${{yAt(v)}}" stroke="#E2E8DC"/>`;
    grid += `<text x="${{padL-6}}" y="${{yAt(v)+4}}" font-size="10" text-anchor="end" fill="#4B5563">${{v.toFixed(1)}}%</text>`;
  }}
  const pC = rows.map((r,i)=>`${{i?'L':'M'}}${{xAt(i).toFixed(1)}},${{yAt(r.control).toFixed(1)}}`).join(' ');
  const pT = rows.map((r,i)=>`${{i?'L':'M'}}${{xAt(i).toFixed(1)}},${{yAt(r.treatment).toFixed(1)}}`).join(' ');
  let xl = '';
  rows.forEach((r,i)=>{{ if(i%5===0||i===rows.length-1) xl+=`<text x="${{xAt(i)}}" y="${{H-10}}" font-size="10" text-anchor="middle" fill="#4B5563">${{r.date.slice(5)}}</text>`; }});
  const dT = rows.map((r,i)=>`<circle cx="${{xAt(i)}}" cy="${{yAt(r.treatment)}}" r="3" fill="#059669"><title>${{r.date}} Treat: ${{r.treatment}}%</title></circle>`).join('');
  document.getElementById('trend-svg').innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}">${{grid}}<path d="${{pC}}" fill="none" stroke="#334155" stroke-width="2.2"/><path d="${{pT}}" fill="none" stroke="#059669" stroke-width="2.6"/>${{dT}}${{xl}}</svg>`;
}})();

// Sample Size Power Bars
(function() {{
  const rows = data.sample_curve;
  const W = 470, H = 240, padL = 46, padR = 12, padT = 14, padB = 30;
  const maxN = Math.max(...rows.map(r=>r.n_per_arm_90pct)) * 1.1;
  const bw = (W - padL - padR) / rows.length;
  let bars = '', labels = '', ticks = '';
  for (let t = 0; t <= 4; t++) {{
    const v = maxN * t / 4;
    const y = H - padB - (v/maxN)*(H-padT-padB);
    ticks += `<line x1="${{padL}}" y1="${{y}}" x2="${{W-padR}}" y2="${{y}}" stroke="#E2E8DC"/>`;
    ticks += `<text x="${{padL-6}}" y="${{y+4}}" font-size="9.5" text-anchor="end" fill="#4B5563">${{(v/1000).toFixed(0)}}k</text>`;
  }}
  rows.forEach((r,i)=>{{
    const x = padL + i * bw + 6;
    const w = (bw - 14) / 2;
    const h80 = (r.n_per_arm_80pct/maxN)*(H-padT-padB);
    const h90 = (r.n_per_arm_90pct/maxN)*(H-padT-padB);
    bars += `<rect x="${{x}}" y="${{H-padB-h80}}" width="${{w}}" height="${{h80}}" rx="2" fill="#10B981" stroke="#1F2937" stroke-width="0.8"><title>MDE +${{r.mde_rel_pct}}% (80%): ${{fmtNum(r.n_per_arm_80pct)}}/arm</title></rect>`;
    bars += `<rect x="${{x+w+2}}" y="${{H-padB-h90}}" width="${{w}}" height="${{h90}}" rx="2" fill="#14532D" stroke="#1F2937" stroke-width="0.8"><title>MDE +${{r.mde_rel_pct}}% (90%): ${{fmtNum(r.n_per_arm_90pct)}}/arm</title></rect>`;
    labels += `<text x="${{x+w}}" y="${{H-10}}" font-size="10" font-weight="700" text-anchor="middle" fill="#4B5563">+${{r.mde_rel_pct}}%</text>`;
  }});
  document.getElementById('power-svg').innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}">${{ticks}}${{bars}}${{labels}}</svg>`;
}})();

// Guardrail Strip
const gc = data.guardrails.find(r=>r.variant==='control');
const gt = data.guardrails.find(r=>r.variant==='treatment');
const gItems = [
  ['Refund Rate', gc.refund_rate_pct+'%', gt.refund_rate_pct+'%', `+${{(gt.refund_rate_pct-gc.refund_rate_pct).toFixed(2)}} pp`, 'warn'],
  ['Average Order Value', fmtINR(gc.avg_order_value), fmtINR(gt.avg_order_value), fmtINR((gt.avg_order_value-gc.avg_order_value).toFixed(2)), 'warn'],
  ['Avg Delivery Fee Paid', fmtINR(gc.avg_delivery_fee), fmtINR(gt.avg_delivery_fee), fmtINR((gt.avg_delivery_fee-gc.avg_delivery_fee).toFixed(2)), 'warn'],
  ['Per-Order Margin', fmtINR(gc.avg_order_margin), fmtINR(gt.avg_order_margin), fmtINR((gt.avg_order_margin-gc.avg_order_margin).toFixed(2)), 'warn'],
  ['Checkout Latency', gc.avg_checkout_latency_ms+' ms', gt.avg_checkout_latency_ms+' ms', `${{(gt.avg_checkout_latency_ms-gc.avg_checkout_latency_ms).toFixed(1)}} ms`, 'pos'],
];
document.getElementById('guardrail-list').innerHTML = gItems.map(([k,a,b,d,cls]) => `
  <div class="g-item">
    <strong>${{k}}</strong>
    <span>Ctrl: <span class="mono">${{a}}</span></span>
    <span>Treat: <span class="mono">${{b}}</span></span>
    <span class="g-delta mono ${{cls}}">${{d}}</span>
  </div>
`).join('');

// Filterable Segments Table
document.getElementById('bonf-val').textContent = data.bonferroni_alpha;
function renderSegments(filter) {{
  const rows = data.segments.filter(s => {{
    if (filter === 'all') return true;
    if (filter === 'sig') return s.sig_bonferroni;
    return s.dimension === filter;
  }});
  document.getElementById('seg-table').innerHTML =
    `<thead><tr><th>Dimension</th><th>Segment</th><th>Ctrl CVR</th><th>Treat CVR</th><th>Lift (pp)</th><th>Margin &Delta;/User</th><th>p-value</th><th>Bonferroni</th></tr></thead><tbody>` +
    rows.map(s => `<tr>
      <td class="mono">${{s.dimension}}</td>
      <td><strong>${{s.segment}}</strong></td>
      <td>${{s.control_cvr_pct}}%</td>
      <td>${{s.treatment_cvr_pct}}%</td>
      <td>${{s.abs_lift_pp>=0?'+':''}}${{s.abs_lift_pp}}</td>
      <td>${{s.margin_lift_per_user>=0?'+':''}}${{fmtINR(s.margin_lift_per_user)}}</td>
      <td class="mono">${{fmtP(s.p_value)}}</td>
      <td><span class="tag ${{s.sig_bonferroni?'sig':'ns'}}">${{s.sig_bonferroni?'SIG':'NS'}}</span></td>
    </tr>`).join('') + `</tbody>`;
}}
renderSegments('all');
document.querySelectorAll('#seg-filters .flt-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('#seg-filters .flt-btn').forEach(b=>b.classList.remove('active'));
    btn.classList.add('active');
    renderSegments(btn.dataset.filter);
  }});
}});

// Audit Receipt Grid
const auditCards = [
  ['Assignments Cleaned', `${{fmtNum(audit.raw_assignments)}} → ${{fmtNum(audit.clean_assignments)}}`],
  ['Orders Cleaned', `${{fmtNum(audit.raw_orders)}} → ${{fmtNum(audit.clean_orders)}}`],
  ['Duplicates Removed', fmtNum(audit.duplicate_assignments_removed)],
  ['Flicker Users Excluded', `${{audit.flicker_users_excluded}} (${{audit.flicker_rows_removed}} rows)`],
  ['Whale Outliers Removed', fmtNum(audit.outlier_bot_orders_removed)],
  ['Missing Devices Filled', fmtNum(audit.missing_device_filled)],
];
document.getElementById('audit-grid').innerHTML = auditCards.map(([k,v]) =>
  `<div class="audit-chip"><div class="ak">${{k}}</div><div class="av mono">${{v}}</div></div>`
).join('');
</script>
</body>
</html>
"""
    (OUT_DIR / "dashboard.html").write_text(html, encoding="utf-8")

def main() -> None:
    ensure_dirs()
    raw_stats = generate_raw_data()
    audit = clean_data(raw_stats)
    conn = load_sqlite()
    try:
        results = run_analytics(conn)
    finally:
        conn.close()
    build_html_dashboard(results, audit)

    print("=== PIPELINE COMPLETE ===")
    print(json.dumps({
        "audit": audit,
        "srm": results["srm"],
        "exp1_tests": results["exp1_tests"],
        "exp2_cvr_test": results["exp2_cvr_test"],
        "novelty_check": results["novelty_check"],
        "guardrails": results["guardrails"],
        "segments": results["segments"],
        "bonferroni_alpha": results["bonferroni_alpha"],
        "sample_curve": results["sample_curve"],
    }, indent=2))


if __name__ == "__main__":
    main()
