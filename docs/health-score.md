# The DiskWise health score

SMART reports dozens of attributes, but only a handful predict failure.
DiskWise condenses them into a 0–100 score so you can scan a wall of
drives at a glance. The score is **advisory** — the drive's own
self-assessment always outranks it.

## Verdicts

| Score | Verdict | Meaning |
|---|---|---|
| 80–100 | **Healthy** | Nothing concerning in the critical attributes |
| 50–79 | **Warning** | Early wear signs or non-zero error counts — keep an eye on it |
| 1–49 | **Failing** | Critical errors present — back up now |
| — | **Failing** (red) | Drive's own self-assessment failed or an attribute is below its vendor threshold — the score is forced low regardless |

## What counts

**ATA/SATA drives** — these attribute IDs, weighted by importance:

| ID | Attribute | Weight |
|---|---|---|
| 5 | Reallocated sector count | 1.0 |
| 187 | Reported uncorrectable errors | 1.0 |
| 197 | Current pending sectors | 1.0 |
| 198 | Offline uncorrectable | 1.0 |
| 10 | Spin retry count | 0.4 |
| 188 | Command timeout | 0.7 |
| 196 | Reallocated event count | 0.7 |
| 170–174 | SSD reserve/wear/fail counts | 0.6–1.0 |
| 231/232/233 | SSD life left / endurance / NAND used | 0.6–0.8 |

Penalties per attribute:

- **Failing now** (value < vendor threshold) → verdict *Failing*,
  score forced to ≤ 15.
- **Deficit** — how far the normalized value (0–100, higher is better)
  has sunk between 100 and its threshold → up to −35 × weight.
- **Raw error counts** on 5/196/197/198/187 → −8 per decade
  (log-scaled, capped at −30).

**NVMe drives** — the controller's health log:

- `critical_warning ≠ 0` → *Failing*, score 5.
- `percentage_used` (wear) → −0.45 per percent (max −45).
- `available_spare` under 2× its threshold → −30.
- `media_errors` → −2 each (max −30).

## What deliberately doesn't count

- **Temperature** — shown separately with your warn/crit thresholds
  (default 45/55 °C) because heat is a *cause* of wear, not a symptom.
- **Power-on hours / cycles** — old ≠ unhealthy; a 6-year-old drive
  with zero errors outscore a new one with pending sectors.
- **Raw read/seek error rates** — vendor-encoded values that aren't
  comparable across brands.

## Reading a card

- **Score ring** — the composite score, colored by verdict.
- **Status pill** — Healthy / Warning / Failing / No data.
- **Chips** — the three most concerning critical attributes (red =
  failing now, amber = near threshold, grey = fine).
- **Sparkline** — temperature history; a climbing line on a Warning
  drive is a classic airflow problem.

Click any card for the full attribute table, NVMe controller stats,
and timestamps.
