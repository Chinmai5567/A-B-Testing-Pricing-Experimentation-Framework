# Learning & Interview Guide: A/B Testing & Pricing Experimentation

Master these concepts and formulas to defend your experimentation rigor in Data Analyst internship interviews.

## 1. What We Built
1. **Pure-Python Statistical Engine (`run_pipeline.py`)** — Zero external libraries: implemented two-proportion z-test, Welch's t-test, chi-square SRM test, 95% CIs, statistical power, MDE sample-size curve, and Bonferroni correction directly from `math.erf`.
2. **Experiment Hygiene Pipeline (`data/clean/`)** — Removed **188 duplicate assignments**, **35 flicker users (70 rows)** exposed to both variants, and **6 whale/bot orders (> ₹25,000)** before testing.
3. **SQLite Warehouse + 5 Modular SQL Scripts (`sql/`)** — Summary KPIs, SRM split counts, 28-day daily novelty trend, `UNION ALL` segment slicing, and guardrail health checks.
4. **Two Contrasting Case Studies:** `EXP-01` (healthy SRM, real AOV vs. volume trade-off) and `EXP-02` (classic SRM trap where a naive `p = 0.04997` "win" must be blocked).
5. **Interactive Light Sky-Blue Dashboard + Executive Memo (`outputs/dashboard.html`, `INSIGHTS.md`).**

## 2. Core Statistics Concepts to Master

### A. Sample Ratio Mismatch (SRM) — Always Check FIRST
- **What:** A chi-square goodness-of-fit test comparing observed traffic split (`n_A`, `n_B`) against the expected split (50/50).
- **Why:** If SRM fails (`p < 0.001`), randomization is broken—e.g. treatment crashes for some browsers or loads slower—making **every p-value invalid**.
- **In this project:** `EXP-02` hit `47.3% / 52.7%` (`χ² = 29.16`, `p < 0.0001`), so we **blocked** it despite `p = 0.04997` on CVR.

### B. Two-Proportion Z-Test vs. Welch's T-Test
- **Two-proportion z-test:** Used for **binary** metrics (`converted = 0/1`, e.g., CVR). Uses pooled variance under H₀ for the z-statistic and **unpooled variance** for the 95% confidence interval.
- **Welch's t-test:** Used for **continuous, skewed** metrics (`Revenue/User`, `Gross Margin/User`) without assuming equal variance between control and treatment.

### C. Confidence Intervals, p-values & Statistical Power
- **p-value:** Probability of seeing a lift at least this extreme *if the true lift were zero*. It does **not** tell you the size of the business win!
- **95% CI:** Range of plausible true lifts. `EXP-01` CVR lift is `+2.133 pp`, CI `[+1.333, +2.933]` pp — doesn't cross zero, and the lower bound is still meaningfully positive.
- **Statistical Power (usually 80%–90%):** Probability of detecting a real effect of size **MDE** (Minimum Detectable Effect) when it exists.

### D. Multiple-Testing Problem (Bonferroni Correction)
- **Trap:** If you test 9 segments at `α = 0.05`, the probability of at least one false positive jumps to `1 - (0.95)^9 = 37%`!
- **Fix:** Divide `α` by the number of tests: `α_adj = 0.05 / 9 = 0.00556`. Now only genuinely strong segments (`mobile`, `organic`, `paid_search`, `new`, `returning`) pass.

### E. Guardrail Metrics & Unit Economics
- Never optimize CVR blindly! `EXP-01` lowered **AOV (-₹79.30)** and **per-order margin (-₹31.74)**—which sounds scary—but **Gross Margin per User still grew +₹4.79 (+9.96%)** because higher conversion more than offset the waived ₹49 delivery fee.

### F. Novelty Effect
- Users often react enthusiastically to a new UI/offer in Week 1 before settling into real habits. In `EXP-01`, lift cooled from **+2.789 pp (Week 1)** to **+1.798 pp (Week 4)**.

## 3. 60-Second Interview Pitch
> "I built a zero-dependency A/B testing and pricing experimentation framework in Python and SQLite. It cleans raw assignment logs—excluding duplicate rows, flicker users exposed to both variants, and outlier whale orders—then runs SRM checks, two-proportion z-tests, Welch's t-tests on skewed revenue/margin per user, novelty trend analysis, and Bonferroni-corrected segment tests. On EXP-01 (lowering free delivery from ₹799 to ₹499), CVR jumped +18.85% and even though AOV dipped ₹79, net gross margin per user still rose +9.96% (+₹4.79). I also included EXP-02 to show how I catch and block a false 'winner' (`p = 0.04997`) when Sample Ratio Mismatch (`47.3%/52.7%`) breaks randomization."

## 4. Likely Follow-Up Interview Questions
1. **Why test `Revenue per User` instead of `AOV`?** — AOV is conditioned on *buying*, which creates selection bias when treatment changes who converts. Testing RPU/Margin per *assigned user* preserves randomization.
2. **What causes SRM in real apps?** — Broken bucketing hash, client-side flicker/redirects, bot traffic filtered unevenly, or tracking SDK firing after a page crash.
3. **Why did you drop whale orders (> ₹25k)?** — One huge corporate order inflates variance and drags the mean in a t-test; always document outlier rules *before* peeking. (Mention **CUPED** as a more advanced variance-reduction upgrade!)
4. **How do you decide how long to run a test?** — Use baseline CVR, desired MDE, `α = 0.05`, and `power = 80%` to compute required sample per arm (as shown in `sample_size_curve.csv`), **and** run at least 2–4 full weekly cycles to capture weekend & novelty effects.
5. **What's the trade-off of Bonferroni correction?** — Very conservative (controls false positives strictly, but lowers power / increases false negatives). Mention **Benjamini-Hochberg (FDR)** as a balanced alternative.

## 5. Resume Bullet Points You Can Copy
- *Built a zero-dependency **A/B Testing & Pricing Experimentation Framework** (Python, SQLite, SQL) evaluating 36,000+ randomized users with custom two-proportion z-tests, Welch's t-tests, chi-square SRM checks, and Bonferroni correction.*
- *Engineered automated experiment hygiene removing 188 duplicate assignments, 35 cross-variant flicker users, and outlier bot orders prior to computing unit-economics guardrails.*
- *Delivered executive **Ship / No-Ship decisions** via an interactive HTML dashboard: validated **+18.85% CVR lift** and **+9.96% margin/user** on EXP-01 while blocking a false winner (`p = 0.04997`) in EXP-02 due to SRM failure (`47.3% / 52.7%`).*
