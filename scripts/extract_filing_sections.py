import argparse

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Filing
from ingest.filing_persistence import persist_filing_sections
from ingest.filing_sections import extract_section_results
from ingest.raw_storage import load_raw_filing_html


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Parse Risk Factors / MD&A from a stored filing."
    )
    parser.add_argument(
        "--accession",
        help="Accession number; defaults to the most recently stored filing.",
    )
    args = parser.parse_args()

    with SessionLocal() as session:
        if args.accession:
            filing = session.scalar(
                select(Filing).where(Filing.accession_number == args.accession)
            )
        else:
            filing = session.scalar(
                select(Filing).order_by(Filing.id.desc()).limit(1)
            )

        if filing is None:
            print("No matching filing found.")
            return

        raw_html = load_raw_filing_html(filing.raw_storage_path)
        sections = extract_section_results(raw_html, filing.form_type)

        if not sections:
            print(
                f"Form type {filing.form_type!r} is not supported for "
                f"{filing.accession_number}."
            )
            return

        results = persist_filing_sections(
            session, filing_id=filing.id, sections=sections
        )
        session.commit()

        for section, result in zip(sections, results):
            preview = " ".join(section.text.split())[:200]
            oversize_tag = " OVERSIZE" if section.is_oversize else ""
            print(
                f"{section.section_type} (Item {section.item_code}) | "
                f"v={section.parser_version} status={section.status} "
                f"tier={section.match_tier}{oversize_tag} | "
                f"{section.char_count} chars | "
                f"already_existed={result.already_existed} | "
                f"id={result.filing_section_id}"
            )
            if preview:
                print(f"  preview: {preview}...")


if __name__ == "__main__":
    main()
