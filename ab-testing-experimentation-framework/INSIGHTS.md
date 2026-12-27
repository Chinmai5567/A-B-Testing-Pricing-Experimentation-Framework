# Executive Decision Memo: Pricing & Checkout Experiments

**Period:** Nov 1 – Nov 28, 2026 (28 days)  
**Clean Sample:** 36,000 randomized users (`EXP-01`: 26,000 · `EXP-02`: 10,000) · 4,386 clean orders  
**Data Hygiene:** Removed **188 duplicate assignments**, **35 flicker users (70 rows)** seen in both variants, and **6 whale/bot outlier orders (> ₹25,000)**.

---

## 1. Final Decisions

- **EXP-01 (`FREE-DELIVERY` — ₹799 → ₹499 threshold + streamlined checkout):** **SHIP (Monitor Refunds & AOV)**
- **EXP-02 (`PRICING-BANNER`):** **BLOCK — Do Not Ship** (Failed Sample Ratio Mismatch check)

---

## 2. EXP-01 Primary Metrics (SRM: PASS — 49.9% / 50.1%, p = 0.7377)

| Metric | Control | Treatment | Lift | 95% CI | p-value | Power |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Conversion Rate** | 11.316% | 13.449% | **+2.133 pp (+18.85%)** | `[+1.333, +2.933]` pp | `< 0.0001` | 99.9% |
| **Revenue / User** | ₹156.19 | ₹174.96 | **+₹18.78 (+12.02%)** | `[+₹7.32, +₹30.24]` | `0.0013` | — |
| **Gross Margin / User** | ₹48.03 | ₹52.82 | **+₹4.79 (+9.96%)** | `[+₹1.26, +₹8.31]` | `0.0078` | — |

### Why Ship Despite Lower AOV?
- **Average Order Value fell** from **₹1,380.24 → ₹1,300.94 (-₹79.30)** and per-order margin fell from **₹424.49 → ₹392.75** because smaller baskets unlocked free delivery (avg fee collected dropped from `₹7.21` to `₹2.43`).
- However, **total completed order volume rose 19.7%**, lifting **net Gross Margin per User by +₹4.79 (+9.96%)**.
- **Guardrails stayed healthy:** Checkout latency improved **637.9 ms → 519.9 ms** (-118 ms). Refund rate ticked up modestly (`4.30% → 4.58%`, +0.28 pp) and should be tracked post-launch.

### Novelty Effect Check
- **Week 1 lift:** `+2.789 pp`  
- **Week 4 lift:** `+1.798 pp`  
A partial novelty fade (~1.0 pp) occurred after launch week, confirming why running a full 28-day cycle matters before projecting steady-state revenue impact.

---

## 3. Segment Insights (Bonferroni-Corrected `α_adj = 0.00556`)

Significant winners after correcting for 9 simultaneous segment tests:
- **Mobile:** `+2.587 pp` CVR lift (`p < 0.0001`), **+₹5.60 margin/user**
- **Organic:** `+3.319 pp` CVR lift (`p = 0.000006`), **+₹9.34 margin/user**
- **Paid Search:** `+2.440 pp` CVR lift (`p = 0.0029`), **+₹5.12 margin/user**
- **New Users:** `+2.316 pp` CVR lift (`p = 0.000038`), **+₹6.21 margin/user**
- **Returning Users:** `+2.188 pp` CVR lift (`p = 0.0012`), **+₹3.85 margin/user**

**Not significant after correction:** `desktop` (`p = 0.2068`), `vip` (`p = 0.1951`), `referral` (`p = 0.4069`), and `instagram_ads` (`p = 0.1166`). For a leaner rollout, prioritize **mobile + new/returning users** where incremental margin is highest.

---

## 4. Why EXP-02 Was Blocked (SRM Failure)

`EXP-02-PRICING-BANNER` showed a tempting naive lift (`9.535% → 10.721%`, `p = 0.04997`). **However, the traffic split was 4,730 (47.3%) vs. 5,270 (52.7%)** — a chi-square statistic of **29.16 (`p = 6.66e-08`)**. That violates randomization assumptions (likely caused by bot filtering, client-side redirect latency, or broken bucketing hash). **Action:** Fix assignment logging and re-run before making any pricing decision.
