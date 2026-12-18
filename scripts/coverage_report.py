"""Generate Parser v2 coverage and exclusion report from Postgres.

Reports extraction coverage and exclusion reasons by form/section type, sector,
filing year, size quantiles (with oversize counts), and match tier — and checks
the acceptance gates (>=95% 10-K RF+MD&A, >=90% 10-Q MD&A).

Examples:
    python -m scripts.coverage_report --parser-version v2 --universe-version v2
    python -m scripts.coverage_report --out-md notes/parser_v2_coverage_report.md
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Event, Filing, FilingSection, UniverseMember
from ingest.filing_sections import OVERSIZE_SECTION_CHARS, PARSER_VERSION


GATE_10K_BOTH = 95.0
GATE_10Q_MDA = 90.0


def _quantile(sorted_vals: list[int], q: float) -> int:
    if not sorted_vals:
        return 0
    idx = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def _pct(num: int, den: int) -> float:
    return (100.0 * num / den) if den else 0.0


def _size_summary(lengths: list[int]) -> dict[str, int]:
    if not lengths:
        return {"count": 0, "min": 0, "p10": 0, "p25": 0, "p50": 0, "p75": 0, "p90": 0, "p95": 0, "max": 0}
    s = sorted(lengths)
    return {
        "count": len(s),
        "min": s[0],
        "p10": _quantile(s, 0.10),
        "p25": _quantile(s, 0.25),
        "p50": _quantile(s, 0.50),
        "p75": _quantile(s, 0.75),
        "p90": _quantile(s, 0.90),
        "p95": _quantile(s, 0.95),
        "max": s[-1],
    }


def _load_sector_map(session, universe_version: str | None) -> dict[str, str]:
    stmt = select(UniverseMember.ticker, UniverseMember.sector)
    if universe_version:
        stmt = stmt.where(UniverseMember.universe_version == universe_version)
    else:
        stmt = stmt.order_by(UniverseMember.universe_version.desc())
    sectors: dict[str, str] = {}
    for ticker, sector in session.execute(stmt):
        sectors.setdefault(ticker, sector)
    return sectors


def build_report(parser_version: str, universe_version: str | None) -> dict:
    with SessionLocal() as session:
        sector_by_ticker = _load_sector_map(session, universe_version)
        if not sector_by_ticker and universe_version:
            sector_by_ticker = _load_sector_map(session, None)

        filing_rows = session.execute(
            select(
                Filing.id,
                Filing.accession_number,
                Filing.form_type,
                Filing.filed_on,
                Event.ticker,
            ).join(Event, Filing.event_id == Event.id)
        ).all()

        section_rows = session.execute(
            select(
                FilingSection.filing_id,
                FilingSection.section_type,
                FilingSection.status,
                FilingSection.match_tier,
                FilingSection.char_count,
                FilingSection.is_oversize,
            ).where(FilingSection.parser_version == parser_version)
        ).all()

    sec_by_filing: dict[int, dict[str, dict]] = defaultdict(dict)
    for fid, stype, status, tier, chars, oversize in section_rows:
        sec_by_filing[fid][stype] = {
            "status": status,
            "match_tier": tier,
            "char_count": chars,
            "is_oversize": bool(oversize),
        }

    overall_status: dict[tuple[str, str], Counter] = defaultdict(Counter)
    overall_tier: dict[tuple[str, str], Counter] = defaultdict(Counter)
    overall_oversize: Counter[tuple[str, str]] = Counter()
    overall_lengths: dict[tuple[str, str], list[int]] = defaultdict(list)

    by_sector: dict[tuple[str, str, str], Counter] = defaultdict(Counter)
    by_year: dict[tuple[str, int, str], Counter] = defaultdict(Counter)

    tenk_total = 0
    tenk_both = 0
    tenk_elig_total = 0
    tenk_elig_both = 0
    tenk_by_sector: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [both, total]
    tenk_by_year: dict[int, list[int]] = defaultdict(lambda: [0, 0])

    tenq_mda_total = 0
    tenq_mda_extracted = 0
    tenq_mda_by_sector: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    tenq_mda_by_year: dict[int, list[int]] = defaultdict(lambda: [0, 0])

    non_extracted_samples: dict[str, list[dict]] = defaultdict(list)

    for fid, acc, form_type, filed_on, ticker in filing_rows:
        form = form_type.upper()
        if form not in ("10-K", "10-Q"):
            continue
        sector = sector_by_ticker.get(ticker, "Unknown")
        year = filed_on.year
        smap = sec_by_filing.get(fid, {})

        for stype in ("risk_factors", "mda"):
            info = smap.get(stype, {"status": "missing_row", "match_tier": None, "char_count": 0, "is_oversize": False})
            status = info["status"]
            overall_status[(form, stype)][status] += 1
            by_sector[(form, sector, stype)][status] += 1
            by_year[(form, year, stype)][status] += 1
            if status == "extracted":
                overall_tier[(form, stype)][str(info["match_tier"])] += 1
                overall_lengths[(form, stype)].append(info["char_count"])
                if info["is_oversize"]:
                    overall_oversize[(form, stype)] += 1
            elif len(non_extracted_samples[f"{form}:{stype}:{status}"]) < 15:
                non_extracted_samples[f"{form}:{stype}:{status}"].append(
                    {"ticker": ticker, "sector": sector, "year": year, "accession": acc, "chars": info["char_count"]}
                )

        if form == "10-K":
            rf_status = smap.get("risk_factors", {}).get("status", "missing_row")
            mda_status = smap.get("mda", {}).get("status", "missing_row")
            tenk_total += 1
            tenk_by_sector[sector][1] += 1
            tenk_by_year[year][1] += 1
            both_ok = rf_status == "extracted" and mda_status == "extracted"
            if both_ok:
                tenk_both += 1
                tenk_by_sector[sector][0] += 1
                tenk_by_year[year][0] += 1
            if rf_status != "incorporated_by_reference" and mda_status != "incorporated_by_reference":
                tenk_elig_total += 1
                if both_ok:
                    tenk_elig_both += 1
        elif form == "10-Q":
            mda_status = smap.get("mda", {}).get("status", "missing_row")
            tenq_mda_total += 1
            tenq_mda_by_sector[sector][1] += 1
            tenq_mda_by_year[year][1] += 1
            if mda_status == "extracted":
                tenq_mda_extracted += 1
                tenq_mda_by_sector[sector][0] += 1
                tenq_mda_by_year[year][0] += 1

    # Serialize cleanly
    section_summary = {}
    for (form, stype), counter in sorted(overall_status.items()):
        total = sum(counter.values())
        ext = counter.get("extracted", 0)
        section_summary[f"{form}:{stype}"] = {
            "extracted": ext,
            "total": total,
            "pct": round(_pct(ext, total), 2),
            "statuses": dict(counter),
            "tiers": dict(overall_tier[(form, stype)]),
            "oversize_count": overall_oversize[(form, stype)],
            "size_quantiles": _size_summary(overall_lengths[(form, stype)]),
        }

    gate_10k_all_pct = round(_pct(tenk_both, tenk_total), 2)
    gate_10k_elig_pct = round(_pct(tenk_elig_both, tenk_elig_total), 2)
    gate_10q_pct = round(_pct(tenq_mda_extracted, tenq_mda_total), 2)

    return {
        "parser_version": parser_version,
        "oversize_threshold_chars": OVERSIZE_SECTION_CHARS,
        "gates": {
            "10k_rf_and_mda_all": {
                "numerator": tenk_both,
                "denominator": tenk_total,
                "pct": gate_10k_all_pct,
                "target_pct": GATE_10K_BOTH,
                "pass": gate_10k_all_pct >= GATE_10K_BOTH,
            },
            "10k_rf_and_mda_excl_ibr": {
                "numerator": tenk_elig_both,
                "denominator": tenk_elig_total,
                "pct": gate_10k_elig_pct,
                "target_pct": GATE_10K_BOTH,
                "pass": gate_10k_elig_pct >= GATE_10K_BOTH,
            },
            "10q_mda": {
                "numerator": tenq_mda_extracted,
                "denominator": tenq_mda_total,
                "pct": gate_10q_pct,
                "target_pct": GATE_10Q_MDA,
                "pass": gate_10q_pct >= GATE_10Q_MDA,
            },
        },
        "sections": section_summary,
        "tenk_both_by_sector": {
            sec: {"extracted": v[0], "total": v[1], "pct": round(_pct(v[0], v[1]), 2)}
            for sec, v in sorted(tenk_by_sector.items())
        },
        "tenk_both_by_year": {
            str(yr): {"extracted": v[0], "total": v[1], "pct": round(_pct(v[0], v[1]), 2)}
            for yr, v in sorted(tenk_by_year.items())
        },
        "tenq_mda_by_sector": {
            sec: {"extracted": v[0], "total": v[1], "pct": round(_pct(v[0], v[1]), 2)}
            for sec, v in sorted(tenq_mda_by_sector.items())
        },
        "tenq_mda_by_year": {
            str(yr): {"extracted": v[0], "total": v[1], "pct": round(_pct(v[0], v[1]), 2)}
            for yr, v in sorted(tenq_mda_by_year.items())
        },
        "exclusions_by_sector": {
            f"{form}:{sector}:{stype}": dict(c)
            for (form, sector, stype), c in sorted(by_sector.items())
        },
        "exclusions_by_year": {
            f"{form}:{year}:{stype}": dict(c)
            for (form, year, stype), c in sorted(by_year.items())
        },
        "non_extracted_samples": dict(non_extracted_samples),
    }


def render_markdown(report: dict) -> str:
    lines = [
        f"# Parser {report['parser_version']} Coverage & Exclusion Report",
        "",
        f"Oversize threshold: `{report['oversize_threshold_chars']:,}` chars.",
        "",
        "## Acceptance Gates",
        "",
        "| Gate | Extracted | Total | Rate | Target | Pass |",
        "|---|---:|---:|---:|---:|:---:|",
    ]
    for name, g in report["gates"].items():
        status = "PASS" if g["pass"] else "FAIL"
        lines.append(
            f"| `{name}` | {g['numerator']} | {g['denominator']} | {g['pct']:.2f}% | "
            f">={g['target_pct']:.0f}% | {status} |"
        )

    lines += [
        "",
        "## Section Status & Tier Breakdown",
        "",
        "| Form:Section | Extracted | Total | Rate | Tiers | Oversize | Statuses |",
        "|---|---:|---:|---:|---|---:|---|",
    ]
    for key, info in report["sections"].items():
        tiers = ", ".join(f"{k}={v}" for k, v in sorted(info["tiers"].items()))
        statuses = ", ".join(f"{k}={v}" for k, v in sorted(info["statuses"].items()))
        lines.append(
            f"| `{key}` | {info['extracted']} | {info['total']} | {info['pct']:.2f}% | "
            f"{tiers} | {info['oversize_count']} | {statuses} |"
        )

    lines += [
        "",
        "## Extracted Size Quantiles (chars)",
        "",
        "| Form:Section | Count | Min | P10 | P25 | P50 | P75 | P90 | P95 | Max |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, info in report["sections"].items():
        q = info["size_quantiles"]
        lines.append(
            f"| `{key}` | {q['count']} | {q['min']:,} | {q['p10']:,} | {q['p25']:,} | "
            f"{q['p50']:,} | {q['p75']:,} | {q['p90']:,} | {q['p95']:,} | {q['max']:,} |"
        )

    lines += [
        "",
        "## 10-K (RF + MD&A) Coverage by Sector",
        "",
        "| Sector | Both Extracted | Total | Rate |",
        "|---|---:|---:|---:|",
    ]
    for sec, v in report["tenk_both_by_sector"].items():
        lines.append(f"| {sec} | {v['extracted']} | {v['total']} | {v['pct']:.2f}% |")

    lines += [
        "",
        "## 10-K (RF + MD&A) Coverage by Year",
        "",
        "| Year | Both Extracted | Total | Rate |",
        "|---|---:|---:|---:|",
    ]
    for yr, v in report["tenk_both_by_year"].items():
        lines.append(f"| {yr} | {v['extracted']} | {v['total']} | {v['pct']:.2f}% |")

    lines += [
        "",
        "## 10-Q (MD&A) Coverage by Sector",
        "",
        "| Sector | Extracted | Total | Rate |",
        "|---|---:|---:|---:|",
    ]
    for sec, v in report["tenq_mda_by_sector"].items():
        lines.append(f"| {sec} | {v['extracted']} | {v['total']} | {v['pct']:.2f}% |")

    lines += [
        "",
        "## 10-Q (MD&A) Coverage by Year",
        "",
        "| Year | Extracted | Total | Rate |",
        "|---|---:|---:|---:|",
    ]
    for yr, v in report["tenq_mda_by_year"].items():
        lines.append(f"| {yr} | {v['extracted']} | {v['total']} | {v['pct']:.2f}% |")

    lines += ["", "## Sample Non-Extracted Filings", ""]
    for key, samples in sorted(report["non_extracted_samples"].items()):
        lines.append(f"### `{key}` (showing {len(samples)})")
        for s in samples:
            lines.append(
                f"- {s['ticker']} ({s['sector']}, {s['year']}) `{s['accession']}` "
                f"({s['chars']:,} chars)"
            )
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parser-version", default=PARSER_VERSION)
    parser.add_argument("--universe-version", default="v2")
    parser.add_argument("--out-json", type=Path, default=None)
    parser.add_argument("--out-md", type=Path, default=None)
    args = parser.parse_args(argv)

    report = build_report(args.parser_version, args.universe_version)
    md = render_markdown(report)
    print(md)

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md, encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
