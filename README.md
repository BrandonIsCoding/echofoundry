# EchoFoundry

EchoFoundry is a Python and PostgreSQL research pipeline for turning public SEC filings (Form 10-K and 10-Q) into versioned text datasets, point-in-time market labels, and reproducible event studies.

I started this as a learning project focused on three areas relevant to quantitative finance, data engineering, and software engineering:

- Building clean, auditable data pipelines where timestamps, hashes, and schema constraints prevent silent data bugs.
- Treating agentic AI coding tools as part of a real engineering workflow: writing specs, reviewing diffs, debugging failures against raw data, adding regression tests, and verifying every claim before merging.
- Keeping unfinished parts clearly separated from working code rather than hiding gaps behind rough prototypes.

## Why This Project Exists

Most student finance projects jump straight to fitting a model on scraped text or unadjusted prices. The harder engineering problems usually happen earlier:

- Knowing exactly when a filing became public and the earliest session it could actually be traded (no look-ahead bias).
- Preserving raw source documents by SHA-256 hash so parsing changes never overwrite original evidence.
- Tracking *why* a section is missing (genuine incorporation by reference, "no material changes" boilerplate, or a parser miss) instead of quietly dropping rows.
- Separating price snapshots, corporate reorganizations, and parser versions so historical results stay reproducible.

## Current Status

The ingestion, storage, tradeable-time, label-computation, and Parser v2 milestones are merged on `main` (`6c10743`). Feature engineering, modeling, backtesting, and the API layer are planned next and currently exist as empty package stubs.

### What Works Today

- **SEC EDGAR ingestion** (`ingest/sec_http.py`, `ingest/sec_client.py`, `ingest/sec_filings.py`, `ingest/filing_batch.py`)
  - Rate-limited HTTP client with retries, backoff, and `Retry-After` handling.
  - Paginated submissions parsing across both `recent` and archived submission files.
  - Resumable, failure-tolerant batch ingestion (`ingest/run_filings.py`) with JSONL failure logging (`ingest/failure_log.py`).
  - Atomic, SHA-256 verified local archiving of primary HTML documents (`ingest/raw_storage.py`). Full raw HTML is kept on disk (`raw_storage_path`) rather than duplicated in Postgres (`filings.raw_text` is nullable).
- **Versioned research universes** (`config/universe_v1.csv`, `config/universe_v2.csv`, `ingest/universe.py`, `ingest/universe_persistence.py`)
  - 50 large-cap equities across 11 sectors, mapped to 10-digit SEC CIKs.
  - Support for predecessor CIKs (`extra_ciks`) to preserve filing history across corporate reorganizations (such as ExxonMobil's predecessor CIK in `universe_v2.csv`).
- **Filing section Parser v2** (`ingest/filing_sections.py`, `scripts/parse_sections.py`, `scripts/coverage_report.py`)
  - Single-pass, block-aware `lxml.html` text extraction that keeps inline `<a>` links on the same line, merges table-row headings, strips `script`/`style`/`ix:header`/hidden elements, and normalizes legacy CP1252 HTML entities.
  - Two-tier heading extraction: anchored `Item` headings (with monotonic Item/Part boundaries including `Item 1C`) and a standalone-heading fallback for filings whose `Item` entry is only an internal cross-reference stub.
  - Explicit per-section status tracking stored under `(filing_id, section_type, parser_version)`: `extracted`, `incorporated_by_reference`, `no_material_changes`, `below_min_chars`, and `missing_heading`, plus an `is_oversize` flag at `400,000` characters.
  - Previous `v1` rows remain intact in Postgres alongside `v2`.
- **Snapshot-based market prices** (`ingest/prices.py`, `ingest/price_persistence.py`, `app/price_adjust.py`, `app/price_series.py`)
  - Immutable price snapshots with SHA-256 content hashes, bad-row rejection logging (`price_rejects`), and split/dividend adjustment utilities.
- **Look-ahead-safe timing and labels** (`app/market_time.py`, `app/labels.py`, `app/label_builder.py`)
  - Maps `available_at + delay` to the first NYSE regular-session open strictly after `ready_at` (`open > ready_at`).
  - Read-only label builder producing forward excess-return labels with snapshot provenance and explicit unavailability reasons when required bars are missing.
- **Schema migrations** (`alembic/versions/`)
  - Linear Alembic migration history managing filings, versioned sections, universe members (including `extra_ciks`), and price snapshots.

### Parser v2 Benchmarks

Run across all **2,398 archived filings** (`600` Form 10-K, `1,798` Form 10-Q, `universe_v2` with 50 tickers including ExxonMobil's predecessor CIK, 2015 to 2026) with `0` parse errors:

| Metric | Extracted | Total | Rate | Target | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| 10-K Risk Factors + MD&A (excl. genuine IBR) | 545 | 547 | 99.63% | >= 95% | Pass |
| 10-Q MD&A | 1,690 | 1,798 | 93.99% | >= 90% | Pass |
| 10-K Risk Factors + MD&A (all, incl. external IBR) | 545 | 600 | 90.83% | - | 53 of 55 non-extracted are external annual-report IBR |

Key quality numbers from [notes/parser_v2_coverage_report.md](notes/parser_v2_coverage_report.md):

- `10-K:risk_factors`: 588 / 600 extracted (98.00%), remaining 12 incorporated by reference, 0 missing.
- `10-K:mda`: 545 / 600 extracted (90.83%), 53 incorporated by reference, 2 missing, minimum extracted size 14,768 chars.
- `10-Q:mda`: 1,690 / 1,798 extracted (93.99%), 5 below minimum chars, 103 missing (mostly JPM and WFC filings that omit a standalone MD&A heading in the primary body, plus 13 older XOM 10-Qs).
- `10-Q:risk_factors`: 584 extracted, 635 `no_material_changes`, 346 missing, 153 below minimum chars, 80 incorporated by reference.
- Oversize sections (`>= 400,000` chars) are flagged rather than dropped so multi-registrant filings (such as Southern Company) and bank layouts can be inspected downstream.

## Working With Agentic AI

A deliberate goal of this repository is practicing disciplined engineering with AI coding agents. In practice that means:

- Investigating real failure cases in raw HTML and Postgres before writing code (for example, catching inline-link line splits, legacy `&#146;` CP1252 apostrophes, Roman-prefixed `II-3` mini-TOCs, cross-reference index tables misclassified as `no_material_changes`, and a missing Alembic migration for `extra_ciks`).
- Requiring golden fixtures taken from real filings, not only synthetic HTML snippets.
- Running full data-quality audits on the database after bulk runs (checking duplicate keys, `char_count` parity, short extracted outliers, and oversize section tails) before committing or merging.
- Keeping commits scoped, schema changes reversible, and `main` green with unit and integration tests.

## Repository Layout

```text
app/            SQLAlchemy models, DB session, market timing, price adjustment, label builder
alembic/        Database schema migrations
config/         Versioned universe CSVs and example settings
ingest/         SEC HTTP/client, raw archiving, Parser v2, price/universe persistence, batch runners
scripts/        CLI utilities for single-filing parsing, parallel v2 reparsing, and coverage reporting
tests/          Unit tests, SQLite persistence tests, and 20 real-filing golden fixture specs
notes/          Architecture notes and Parser v2 coverage report
features/       Planned: text features (sentiment, novelty, topic surprise)
models/         Planned: predictive models and evaluation
backtests/      Planned: event windows and backtest engine
quant/          Options pricing prototype
```

Raw filings (`data/raw/`), logs (`data/logs/`), processed outputs (`data/processed/`), and `.env` are gitignored so the repository stays lightweight and reproducible.

## Quick Start

### Prerequisites

- Python 3.12
- Docker (for PostgreSQL 16)
- An SEC EDGAR User-Agent string (name and contact email, per SEC guidelines)

### Setup

```bash
python -m venv .venv312
# Windows PowerShell:
.venv312\Scripts\Activate.ps1
# macOS / Linux:
# source .venv312/bin/activate

pip install -r requirements.txt
cp .env.example .env
# Edit .env to set DATABASE_URL and SEC_USER_AGENT

docker compose up -d
alembic upgrade head
```

### Common Commands

```bash
# Run the test suite (155 tests; real-filing golden tests skip cleanly if data/raw/sec is absent)
python -m unittest discover -s tests -v

# Load a universe version into Postgres
python -m ingest.run_universe --version v2 --csv config/universe_v2.csv

# Plan or ingest SEC filings (resumable; skips already-stored accession numbers)
python -m ingest.run_filings --universe-version v2 --start 2015-01-01 --dry-run
python -m ingest.run_filings --universe-version v2 --start 2015-01-01

# Parse or re-parse stored filings with Parser v2 from raw_storage_path
python -m scripts.parse_sections --workers 6

# Generate the coverage and exclusion report
python -m scripts.coverage_report --parser-version v2 --universe-version v2 \
  --out-md notes/parser_v2_coverage_report.md

# Fetch snapshot-based price history plus benchmark (SPY by default)
python -m ingest.run_prices --universe-version v2 --start 2015-01-01
```

## Roadmap

- Materialize point-in-time return labels (`filing_labels`) across multiple execution delays (for example 0, 15, and 60 minutes) and horizons, backed by refreshed price snapshots.
- Spot-check documented `10-Q` exclusions (including the 13 missed older XOM 10-Q MD&As) and oversize bank/utility filings to lock down dataset filtering rules.
- Build text-change and sentiment features (`features/`), baseline predictive models (`models/`), and an event-window backtest (`backtests/`).

## Note on Data and Scope

This repository is for educational and research engineering practice only. It is not financial advice and does not place live trades.
