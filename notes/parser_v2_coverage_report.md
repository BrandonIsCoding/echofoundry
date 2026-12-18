# Parser v2 Coverage & Exclusion Report

Oversize threshold: `400,000` chars.

## Acceptance Gates

| Gate | Extracted | Total | Rate | Target | Pass |
|---|---:|---:|---:|---:|:---:|
| `10k_rf_and_mda_all` | 545 | 600 | 90.83% | >=95% | FAIL |
| `10k_rf_and_mda_excl_ibr` | 545 | 547 | 99.63% | >=95% | PASS |
| `10q_mda` | 1690 | 1798 | 93.99% | >=90% | PASS |

## Section Status & Tier Breakdown

| Form:Section | Extracted | Total | Rate | Tiers | Oversize | Statuses |
|---|---:|---:|---:|---|---:|---|
| `10-K:mda` | 545 | 600 | 90.83% | anchored=455, standalone=90 | 13 | extracted=545, incorporated_by_reference=53, missing_heading=2 |
| `10-K:risk_factors` | 588 | 600 | 98.00% | anchored=545, standalone=43 | 0 | extracted=588, incorporated_by_reference=12 |
| `10-Q:mda` | 1690 | 1798 | 93.99% | anchored=1582, standalone=108 | 53 | below_min_chars=5, extracted=1690, missing_heading=103 |
| `10-Q:risk_factors` | 584 | 1798 | 32.48% | anchored=500, standalone=84 | 3 | below_min_chars=153, extracted=584, incorporated_by_reference=80, missing_heading=346, no_material_changes=635 |

## Extracted Size Quantiles (chars)

| Form:Section | Count | Min | P10 | P25 | P50 | P75 | P90 | P95 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `10-K:mda` | 545 | 14,768 | 40,183 | 65,013 | 91,389 | 136,452 | 253,047 | 302,304 | 962,229 |
| `10-K:risk_factors` | 588 | 509 | 24,864 | 35,055 | 53,417 | 78,296 | 100,997 | 133,594 | 380,493 |
| `10-Q:mda` | 1690 | 11,806 | 26,186 | 40,716 | 59,606 | 86,249 | 203,581 | 301,648 | 778,065 |
| `10-Q:risk_factors` | 584 | 544 | 668 | 1,441 | 6,687 | 51,436 | 221,735 | 312,442 | 613,112 |

## 10-K (RF + MD&A) Coverage by Sector

| Sector | Both Extracted | Total | Rate |
|---|---:|---:|---:|
| Communication Services | 25 | 36 | 69.44% |
| Consumer Discretionary | 60 | 60 | 100.00% |
| Consumer Staples | 57 | 60 | 95.00% |
| Energy | 46 | 48 | 95.83% |
| Financials | 71 | 84 | 84.52% |
| Health Care | 65 | 72 | 90.28% |
| Industrials | 59 | 60 | 98.33% |
| Information Technology | 72 | 84 | 85.71% |
| Materials | 30 | 36 | 83.33% |
| Real Estate | 24 | 24 | 100.00% |
| Utilities | 36 | 36 | 100.00% |

## 10-K (RF + MD&A) Coverage by Year

| Year | Both Extracted | Total | Rate |
|---|---:|---:|---:|
| 2015 | 39 | 50 | 78.00% |
| 2016 | 43 | 50 | 86.00% |
| 2017 | 43 | 50 | 86.00% |
| 2018 | 44 | 50 | 88.00% |
| 2019 | 44 | 50 | 88.00% |
| 2020 | 45 | 50 | 90.00% |
| 2021 | 47 | 50 | 94.00% |
| 2022 | 48 | 50 | 96.00% |
| 2023 | 48 | 50 | 96.00% |
| 2024 | 48 | 50 | 96.00% |
| 2025 | 48 | 50 | 96.00% |
| 2026 | 48 | 50 | 96.00% |

## 10-Q (MD&A) Coverage by Sector

| Sector | Extracted | Total | Rate |
|---|---:|---:|---:|
| Communication Services | 106 | 108 | 98.15% |
| Consumer Discretionary | 180 | 180 | 100.00% |
| Consumer Staples | 179 | 179 | 100.00% |
| Energy | 128 | 144 | 88.89% |
| Financials | 180 | 252 | 71.43% |
| Health Care | 213 | 216 | 98.61% |
| Industrials | 180 | 180 | 100.00% |
| Information Technology | 251 | 251 | 100.00% |
| Materials | 93 | 108 | 86.11% |
| Real Estate | 72 | 72 | 100.00% |
| Utilities | 108 | 108 | 100.00% |

## 10-Q (MD&A) Coverage by Year

| Year | Extracted | Total | Rate |
|---|---:|---:|---:|
| 2015 | 138 | 150 | 92.00% |
| 2016 | 137 | 150 | 91.33% |
| 2017 | 138 | 150 | 92.00% |
| 2018 | 137 | 150 | 91.33% |
| 2019 | 140 | 150 | 93.33% |
| 2020 | 143 | 150 | 95.33% |
| 2021 | 139 | 150 | 92.67% |
| 2022 | 144 | 150 | 96.00% |
| 2023 | 144 | 150 | 96.00% |
| 2024 | 144 | 150 | 96.00% |
| 2025 | 145 | 151 | 96.03% |
| 2026 | 141 | 147 | 95.92% |

## Sample Non-Extracted Filings

### `10-K:mda:incorporated_by_reference` (showing 15)
- AXP (Financials, 2015) `0001193125-15-059931` (166 chars)
- CAT (Industrials, 2015) `0000018230-15-000061` (428 chars)
- ECL (Materials, 2015) `0001104659-15-014788` (177 chars)
- IBM (Information Technology, 2015) `0001047469-15-001106` (117 chars)
- IBM (Information Technology, 2016) `0001047469-16-010329` (117 chars)
- IBM (Information Technology, 2017) `0001047469-17-001061` (117 chars)
- IBM (Information Technology, 2018) `0001047469-18-001117` (117 chars)
- IBM (Information Technology, 2019) `0001047469-19-000712` (117 chars)
- IBM (Information Technology, 2020) `0001558370-20-001334` (138 chars)
- IBM (Information Technology, 2021) `0001558370-21-001489` (117 chars)
- IBM (Information Technology, 2022) `0001558370-22-001584` (116 chars)
- IBM (Information Technology, 2023) `0001558370-23-002376` (116 chars)
- IBM (Information Technology, 2024) `0000051143-24-000012` (116 chars)
- IBM (Information Technology, 2025) `0000051143-25-000015` (116 chars)
- IBM (Information Technology, 2026) `0000051143-26-000010` (116 chars)

### `10-K:mda:missing_heading` (showing 2)
- COP (Energy, 2020) `0001193125-20-039954` (0 chars)
- COP (Energy, 2021) `0001562762-21-000027` (0 chars)

### `10-K:risk_factors:incorporated_by_reference` (showing 12)
- WFC (Financials, 2015) `0000072971-15-000449` (229 chars)
- WFC (Financials, 2016) `0000072971-16-001045` (229 chars)
- WFC (Financials, 2017) `0000072971-17-000278` (229 chars)
- WFC (Financials, 2018) `0000072971-18-000272` (229 chars)
- WFC (Financials, 2019) `0000072971-19-000227` (229 chars)
- WFC (Financials, 2020) `0000072971-20-000217` (229 chars)
- WFC (Financials, 2021) `0000072971-21-000197` (229 chars)
- WFC (Financials, 2022) `0000072971-22-000096` (231 chars)
- WFC (Financials, 2023) `0000072971-23-000071` (229 chars)
- WFC (Financials, 2024) `0000072971-24-000064` (229 chars)
- WFC (Financials, 2025) `0000072971-25-000066` (229 chars)
- WFC (Financials, 2026) `0000072971-26-000133` (229 chars)

### `10-Q:mda:below_min_chars` (showing 5)
- COP (Energy, 2020) `0001562762-20-000162` (138 chars)
- COP (Energy, 2021) `0001562762-21-000193` (138 chars)
- COP (Energy, 2021) `0001562762-21-000304` (55 chars)
- XOM (Energy, 2018) `0000034088-18-000048` (38 chars)
- XOM (Energy, 2019) `0000034088-19-000017` (38 chars)

### `10-Q:mda:missing_heading` (showing 15)
- JPM (Financials, 2015) `0000019617-15-000318` (0 chars)
- JPM (Financials, 2015) `0000019617-15-000367` (0 chars)
- JPM (Financials, 2015) `0000019617-15-000464` (0 chars)
- JPM (Financials, 2016) `0000019617-16-000960` (0 chars)
- JPM (Financials, 2016) `0000019617-16-001056` (0 chars)
- JPM (Financials, 2016) `0000019617-16-001150` (0 chars)
- JPM (Financials, 2017) `0000019617-17-000364` (0 chars)
- JPM (Financials, 2017) `0000019617-17-000486` (0 chars)
- JPM (Financials, 2017) `0000019617-17-000552` (0 chars)
- JPM (Financials, 2018) `0000019617-18-000092` (0 chars)
- JPM (Financials, 2018) `0000019617-18-000151` (0 chars)
- JPM (Financials, 2018) `0000019617-18-000206` (0 chars)
- JPM (Financials, 2019) `0000019617-19-000067` (0 chars)
- JPM (Financials, 2019) `0000019617-19-000127` (0 chars)
- JPM (Financials, 2019) `0000019617-19-000232` (0 chars)

### `10-Q:risk_factors:below_min_chars` (showing 15)
- AXP (Financials, 2023) `0000004962-23-000028` (403 chars)
- AXP (Financials, 2023) `0000004962-23-000038` (403 chars)
- AXP (Financials, 2024) `0000004962-24-000031` (403 chars)
- AXP (Financials, 2024) `0000004962-24-000052` (403 chars)
- AXP (Financials, 2024) `0000004962-24-000068` (403 chars)
- AXP (Financials, 2025) `0000004962-25-000045` (496 chars)
- AXP (Financials, 2025) `0000004962-25-000083` (496 chars)
- AXP (Financials, 2025) `0000004962-25-000222` (496 chars)
- AXP (Financials, 2026) `0000004962-26-000192` (496 chars)
- AXP (Financials, 2026) `0000004962-26-000322` (496 chars)
- AXP (Financials, 2026) `0000004962-26-000409` (496 chars)
- CMCSA (Communication Services, 2015) `0001193125-15-169012` (153 chars)
- CMCSA (Communication Services, 2015) `0001193125-15-260886` (153 chars)
- CMCSA (Communication Services, 2015) `0001193125-15-354626` (153 chars)
- CMCSA (Communication Services, 2016) `0001193125-16-558907` (132 chars)

### `10-Q:risk_factors:incorporated_by_reference` (showing 15)
- AXP (Financials, 2022) `0000004962-22-000041` (797 chars)
- AXP (Financials, 2022) `0000004962-22-000054` (797 chars)
- DUK (Utilities, 2026) `0001326160-26-000040` (568 chars)
- DUK (Utilities, 2026) `0001326160-26-000051` (747 chars)
- JPM (Financials, 2022) `0000019617-22-000319` (378 chars)
- JPM (Financials, 2022) `0000019617-22-000422` (378 chars)
- JPM (Financials, 2022) `0000019617-22-000492` (378 chars)
- JPM (Financials, 2024) `0000019617-24-000326` (378 chars)
- JPM (Financials, 2024) `0000019617-24-000453` (378 chars)
- JPM (Financials, 2024) `0000019617-24-000611` (378 chars)
- JPM (Financials, 2025) `0000019617-25-000421` (377 chars)
- JPM (Financials, 2025) `0000019617-25-000615` (377 chars)
- JPM (Financials, 2025) `0001628280-25-048859` (377 chars)
- JPM (Financials, 2026) `0001628280-26-029344` (376 chars)
- JPM (Financials, 2026) `0001628280-26-054343` (376 chars)

### `10-Q:risk_factors:missing_heading` (showing 15)
- ABT (Health Care, 2015) `0001104659-15-034919` (0 chars)
- ABT (Health Care, 2015) `0001104659-15-055905` (0 chars)
- ABT (Health Care, 2015) `0001104659-15-076189` (0 chars)
- ABT (Health Care, 2016) `0001104659-16-117710` (0 chars)
- ABT (Health Care, 2016) `0001104659-16-154583` (0 chars)
- ABT (Health Care, 2017) `0001104659-17-029430` (0 chars)
- ABT (Health Care, 2017) `0001104659-17-048855` (0 chars)
- ABT (Health Care, 2017) `0001104659-17-065654` (0 chars)
- ABT (Health Care, 2018) `0001104659-18-029831` (0 chars)
- ABT (Health Care, 2018) `0001104659-18-048736` (0 chars)
- ABT (Health Care, 2018) `0001104659-18-065076` (0 chars)
- ABT (Health Care, 2019) `0001104659-19-026018` (0 chars)
- ABT (Health Care, 2019) `0001410578-19-000606` (0 chars)
- ABT (Health Care, 2019) `0001104659-19-058323` (0 chars)
- ABT (Health Care, 2020) `0001104659-20-087850` (0 chars)

### `10-Q:risk_factors:no_material_changes` (showing 15)
- AAPL (Information Technology, 2020) `0000320193-20-000010` (781 chars)
- AAPL (Information Technology, 2020) `0000320193-20-000062` (1,091 chars)
- AAPL (Information Technology, 2021) `0000320193-21-000010` (781 chars)
- AAPL (Information Technology, 2021) `0000320193-21-000056` (745 chars)
- AAPL (Information Technology, 2021) `0000320193-21-000065` (745 chars)
- AAPL (Information Technology, 2022) `0000320193-22-000007` (669 chars)
- AAPL (Information Technology, 2022) `0000320193-22-000059` (669 chars)
- AAPL (Information Technology, 2022) `0000320193-22-000070` (633 chars)
- AAPL (Information Technology, 2023) `0000320193-23-000006` (567 chars)
- AAPL (Information Technology, 2023) `0000320193-23-000064` (567 chars)
- AAPL (Information Technology, 2023) `0000320193-23-000077` (603 chars)
- AAPL (Information Technology, 2024) `0000320193-24-000081` (913 chars)
- AAPL (Information Technology, 2025) `0000320193-25-000073` (977 chars)
- AAPL (Information Technology, 2026) `0000320193-26-000006` (388 chars)
- ABT (Health Care, 2020) `0001104659-20-053384` (1,436 chars)
