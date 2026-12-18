"""Unit and real-filing golden fixture tests for Parser v2."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from ingest.filing_sections import (
    MIN_SECTION_CHARS,
    OVERSIZE_SECTION_CHARS,
    PARSER_VERSION,
    extract_section_results,
    extract_sections,
    html_to_text,
)
from ingest.raw_storage import load_raw_filing_html

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "parser_v2_golden.json"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _prose(sentence: str, repeat: int = 20) -> str:
    return " ".join([sentence] * repeat)


def _by_type(sections):
    return {section.section_type: section for section in sections}


class TestHtmlToText(unittest.TestCase):
    def test_inline_links_stay_on_same_line(self):
        html = (
            "<html><body>"
            '<p>See <a href="#rf">Item 1A.</a> Risk Factors and '
            '<a href="#mda">MD&amp;A</a> for details.</p>'
            "</body></html>"
        )
        self.assertEqual(
            html_to_text(html),
            "See Item 1A. Risk Factors and MD&A for details.",
        )

    def test_table_cells_in_same_row_merge_onto_one_line(self):
        html = (
            "<html><body><table><tr>"
            "<td>Item 1A.</td><td>Risk Factors</td>"
            "</tr></table></body></html>"
        )
        self.assertEqual(html_to_text(html), "Item 1A. Risk Factors")

    def test_br_and_block_elements_split_lines(self):
        html = "<html><body><div>Line one<br/>Line two</div><p>Line three</p></body></html>"
        self.assertEqual(html_to_text(html), "Line one\nLine two\nLine three")

    def test_strips_scripts_styles_ix_header_and_hidden_elements(self):
        html = (
            "<html><head><title>Filing</title><style>.x{}</style></head><body>"
            "<ix:header><ix:hidden>hidden xbrl</ix:hidden></ix:header>"
            '<div style="display: none">ghost text</div>'
            "<script>var x = 1;</script>"
            "<p>Visible content.</p>"
            "</body></html>"
        )
        self.assertEqual(html_to_text(html), "Visible content.")

    def test_normalizes_cp1252_control_entities(self):
        html = (
            "<html><body>"
            "<p>MANAGEMENT&#146;S DISCUSSION &#151; RESULTS &#150; 2015&#133;</p>"
            "</body></html>"
        )
        self.assertEqual(
            html_to_text(html),
            "MANAGEMENT\u2019S DISCUSSION \u2014 RESULTS \u2013 2015...",
        )


class TestHeadingsAndBoundaries(unittest.TestCase):
    def test_supports_period_emdash_endash_colon_and_hyphen_separators(self):
        rf = _prose("Competition and regulatory risk factors apply to our business.")
        mda = _prose("Management discusses revenue growth and liquidity position.")
        for sep in (". ", "\u2014", "\u2013", ": ", " - ", " "):
            with self.subTest(sep=sep):
                html = (
                    f"<html><body>"
                    f"<p>Item 1A{sep}Risk Factors</p><p>{rf}</p>"
                    f"<p>Item 1B{sep}Unresolved Staff Comments</p><p>None.</p>"
                    f"<p>Item 7{sep}Management's Discussion and Analysis of Financial Condition and Results of Operations</p>"
                    f"<p>{mda}</p>"
                    f"<p>Item 7A{sep}Quantitative and Qualitative Disclosures About Market Risk</p>"
                    f"</body></html>"
                )
                got = _by_type(extract_sections(html, "10-K"))
                self.assertEqual(got["risk_factors"].status, "extracted")
                self.assertEqual(got["risk_factors"].match_tier, "anchored")
                self.assertEqual(got["mda"].status, "extracted")
                self.assertEqual(got["mda"].match_tier, "anchored")

    def test_multiline_company_name_and_wrapped_titles(self):
        rf = _prose("Risk factors describe operational, legal, and macroeconomic risks.")
        mda = _prose("Results of operations improved across core segments during the year.")
        html = (
            "<html><body>"
            "<p>Item 1A. Risk</p><p>Factors</p>"
            f"<p>{rf}</p>"
            "<p>Item 1C. Cybersecurity</p><p>Cyber governance details.</p>"
            "<p>Item 7. Example Corporation and Subsidiaries</p>"
            "<p>Management's Discussion and Analysis of</p>"
            "<p>Financial Condition and Results of Operations</p>"
            f"<p>{mda}</p>"
            "<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "</body></html>"
        )
        got = _by_type(extract_sections(html, "10-K"))
        self.assertEqual(got["risk_factors"].status, "extracted")
        self.assertNotIn("Cyber governance", got["risk_factors"].text)
        self.assertEqual(got["mda"].status, "extracted")
        self.assertIn("Example Corporation", got["mda"].heading or "")

    def test_monotonic_boundaries_ignore_inline_and_invalid_item_refs(self):
        rf = _prose("Material risks exist. Item 601 of Regulation S-K governs exhibits. Item 1A of this report notes risks.")
        mda = _prose("Operating income grew. Item 1A discusses risks referenced above. Item 303 describes MD&A rules.")
        html = (
            "<html><body>"
            f"<p>Item 1A. Risk Factors</p><p>{rf}</p>"
            "<p>Item 1C. Cybersecurity</p><p>Cyber risk management.</p>"
            f"<p>Item 7. Management's Discussion and Analysis</p><p>{mda}</p>"
            "<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "</body></html>"
        )
        got = _by_type(extract_sections(html, "10-K"))
        self.assertIn("Item 601", got["risk_factors"].text)
        self.assertNotIn("Cyber risk management", got["risk_factors"].text)
        self.assertIn("Item 303", got["mda"].text)
        self.assertGreater(len(got["mda"].text), MIN_SECTION_CHARS)

    def test_item_1c_terminates_item_1a(self):
        rf = _prose("Macroeconomic conditions could harm revenues and margins significantly.")
        html = (
            "<html><body>"
            f"<p>Item 1A. Risk Factors</p><p>{rf}</p>"
            "<p>Item 1C. Cybersecurity</p><p>Board oversight of cyber risk.</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-K"))
        self.assertEqual(got["risk_factors"].status, "extracted")
        self.assertNotIn("Board oversight", got["risk_factors"].text)

    def test_two_tier_fallback_skips_continued_headers_and_toc(self):
        rf = _prose("Standalone risk factors disclose material uncertainties for investors.")
        mda = _prose("Standalone MD&A reviews earnings, cash flows, and capital resources.")
        html = (
            "<html><body>"
            "<p>Table of Contents</p>"
            "<p>Management's Discussion and Analysis</p><p>10</p>"
            "<p>Risk Factors</p><p>30</p>"
            "<p>Item 7. Management's Discussion and Analysis</p>"
            "<p>Appears on pages 10-29.</p>"
            "<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "<p>MANAGEMENT'S DISCUSSION AND ANALYSIS (continued)</p><p>Should not win.</p>"
            "<p>Management's Discussion and Analysis</p>"
            f"<p>{mda}</p>"
            "<p>Risk Factors</p>"
            f"<p>{rf}</p>"
            "<p>Cybersecurity</p><p>Cyber oversight.</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-K"))
        self.assertEqual(got["mda"].status, "extracted")
        self.assertEqual(got["mda"].match_tier, "standalone")
        self.assertNotIn("Should not win", got["mda"].text)
        self.assertEqual(got["risk_factors"].status, "extracted")
        self.assertEqual(got["risk_factors"].match_tier, "standalone")
        self.assertNotIn("Cyber oversight", got["risk_factors"].text)

    def test_mini_toc_under_item_2_is_skipped_in_favor_of_standalone_body(self):
        mda = _prose("Quarterly net revenue increased driven by volume and pricing gains.")
        mini_toc = "".join(
            f"<p>Section {i} Heading Title With Extra Words</p><p>{i * 3}</p>"
            for i in range(1, 14)
        )
        html = (
            "<html><body>"
            "<p>Part I. Financial Information</p>"
            "<p>Item 2. Management's Discussion and Analysis of Financial Condition and Results of Operations</p>"
            f"{mini_toc}"
            "<p>Item 3. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "<p>Management's Discussion and Analysis</p>"
            f"<p>{mda}</p>"
            "<p>Controls and Procedures</p><p>Effective.</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-Q"))
        self.assertEqual(got["mda"].status, "extracted")
        self.assertEqual(got["mda"].match_tier, "standalone")
        self.assertIn("Quarterly net revenue", got["mda"].text)


class TestStatusClassification(unittest.TestCase):
    def test_incorporated_by_reference_and_missing_heading(self):
        html = (
            "<html><body>"
            "<p>Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations</p>"
            "<p>Refer to pages 10-40 of the 2025 Annual Report to Stockholders, incorporated herein by reference.</p>"
            "<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-K"))
        self.assertEqual(got["mda"].status, "incorporated_by_reference")
        self.assertEqual(got["mda"].match_tier, "anchored")
        self.assertEqual(got["risk_factors"].status, "missing_heading")
        self.assertIsNone(got["risk_factors"].match_tier)
        self.assertEqual(extract_sections(html, "10-K"), [])

    def test_no_material_changes_takes_precedence_and_blocks_standalone_false_match(self):
        mda = _prose("Quarterly operating results reflected higher volumes. Risk Factors are discussed separately.")
        html = (
            "<html><body>"
            "<p>Part I. Financial Information</p>"
            "<p>Item 2. Management's Discussion and Analysis</p>"
            f"<p>{mda}</p>"
            "<p>Risk Factors</p>"
            f"<p>{_prose('Internal subsection discussing forward-looking risk factors inside MD&A.')}</p>"
            "<p>Item 3. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "<p>Part II. Other Information</p>"
            "<p>Item 1A. Risk Factors</p>"
            "<p>There have been no material changes to the risk factors disclosed in our Form 10-K for the year ended December 31, 2025.</p>"
            "<p>Item 2. Unregistered Sales of Equity Securities</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-Q"))
        self.assertEqual(got["mda"].status, "extracted")
        self.assertEqual(got["risk_factors"].status, "no_material_changes")
        self.assertEqual(got["risk_factors"].match_tier, "anchored")

    def test_below_min_chars_and_oversize_flag(self):
        short_rf = "Short placeholder paragraph without any IBR wording."
        huge_mda = "x" * (OVERSIZE_SECTION_CHARS + 50)
        html = (
            "<html><body>"
            f"<p>Item 1A. Risk Factors</p><p>{short_rf}</p>"
            "<p>Item 1B. Unresolved Staff Comments</p>"
            f"<p>Item 7. Management's Discussion and Analysis</p><p>{huge_mda}</p>"
            "<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-K"))
        self.assertEqual(got["risk_factors"].status, "below_min_chars")
        self.assertEqual(got["mda"].status, "extracted")
        self.assertTrue(got["mda"].is_oversize)

    def test_unknown_form_type_returns_empty(self):
        self.assertEqual(extract_section_results("<p>hello</p>", "8-K"), [])

    def test_roman_page_mini_toc_and_cross_ref_index_are_skipped(self):
        mda = _prose("Combined management discussion covers utility operations and liquidity.")
        so_toc = "".join(f"<p>Subsidiary {i} Operations</p><p>II-{i * 5}</p>" for i in range(1, 10))
        html = (
            "<html><body>"
            "<p>Item 7. Management's Discussion and Analysis</p>"
            f"{so_toc}"
            "<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "<p>Combined Management's Discussion and Analysis</p>"
            f"<p>{mda}</p>"
            "<p>Item 8. Financial Statements and Supplementary Data</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-K"))
        self.assertEqual(got["mda"].status, "extracted")
        self.assertEqual(got["mda"].match_tier, "standalone")
        self.assertIn("Combined management discussion", got["mda"].text)

        # Cross-reference index with "Pages 28 - 36" and trailing "Not applicable"
        # must NOT be misclassified as no_material_changes.
        q_html = (
            "<html><body>"
            "<p>Part I. Financial Information</p>"
            "<p>Item 2. Management's Discussion and Analysis</p>"
            "<p>Results of operations</p><p>Pages 28 - 36</p>"
            "<p>Liquidity and capital resources</p><p>Pages 36 - 38</p>"
            "<p>Critical accounting estimates</p><p>Not applicable</p>"
            "<p>Item 3. Quantitative and Qualitative Disclosures About Market Risk</p>"
            "<p>Management's Discussion and Analysis</p>"
            f"<p>{mda}</p>"
            "<p>Controls and Procedures</p>"
            "</body></html>"
        )
        q_got = _by_type(extract_section_results(q_html, "10-Q"))
        self.assertEqual(q_got["mda"].status, "extracted")
        self.assertEqual(q_got["mda"].match_tier, "standalone")

    def test_boilerplate_no_material_changes_over_500_chars_is_reclassified(self):
        filler = _prose("Our business operations remain subject to risks described in our annual report.")[:520]
        nmc_html = (
            "<html><body>"
            "<p>Part II. Other Information</p>"
            "<p>Item 1A. Risk Factors</p>"
            f"<p>{filler} There have been no material changes to the risk factors disclosed in our Form 10-K.</p>"
            "<p>Item 2. Unregistered Sales of Equity Securities</p>"
            "</body></html>"
        )
        self.assertEqual(_by_type(extract_section_results(nmc_html, "10-Q"))["risk_factors"].status, "no_material_changes")

        upd_html = (
            "<html><body>"
            "<p>Part II. Other Information</p>"
            "<p>Item 1A. Risk Factors</p>"
            f"<p>Except as described below, there have been no material changes to the risk factors disclosed in our Form 10-K. {filler}</p>"
            "<p>Item 2. Unregistered Sales of Equity Securities</p>"
            "</body></html>"
        )
        self.assertEqual(_by_type(extract_section_results(upd_html, "10-Q"))["risk_factors"].status, "extracted")

    def test_10q_stale_part_map_still_extracts_item_2_mda(self):
        mda = _prose("Revenue grew year over year due to higher customer demand.")
        html = (
            "<html><body>"
            "<p>PART II</p><p>Item 6. Exhibits</p>"
            "<p>Item 2. Management's Discussion and Analysis of Financial Condition and Results of Operations</p>"
            f"<p>{mda}</p>"
            "<p>Item 4. Controls and Procedures</p><p>Controls were effective.</p>"
            "</body></html>"
        )
        got = _by_type(extract_section_results(html, "10-Q"))
        self.assertEqual(got["mda"].status, "extracted")
        self.assertNotIn("Controls were effective", got["mda"].text)


class TestRawStorageLoader(unittest.TestCase):
    def test_load_raw_filing_html_reads_relative_and_errors_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "data" / "raw" / "sec" / "0000000001" / "abc" / "doc.htm"
            target.parent.mkdir(parents=True)
            target.write_text("<html><p>ok</p></html>", encoding="utf-8")

            loaded = load_raw_filing_html("data/raw/sec/0000000001/abc/doc.htm", root=root)
            self.assertEqual(loaded, "<html><p>ok</p></html>")

            with self.assertRaises(FileNotFoundError):
                load_raw_filing_html("data/raw/sec/0000000001/abc/missing.htm", root=root)


@unittest.skipUnless(HAS_SQLALCHEMY, "sqlalchemy is not installed")
class TestParserVersionPersistence(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, select
        from sqlalchemy.orm import Session

        from app.models import Event, Filing, FilingSection
        from app.models.base import Base
        from ingest.filing_persistence import persist_filing_sections
        from ingest.filing_sections import ExtractedSection, _sha256_text

        self.Event = Event
        self.Filing = Filing
        self.FilingSection = FilingSection
        self.persist_sections = persist_filing_sections
        self.ExtractedSection = ExtractedSection
        self.sha = _sha256_text
        self.select = select

        engine = create_engine("sqlite://")
        Base.metadata.create_all(
            engine,
            tables=[Event.__table__, Filing.__table__, FilingSection.__table__],
        )
        self.session = Session(engine)
        self.addCleanup(self.session.close)

        ev = Event(
            ticker="AAPL",
            event_type="sec_filing",
            event_at=datetime(2025, 11, 1, tzinfo=timezone.utc),
            available_at=datetime(2025, 11, 1, tzinfo=timezone.utc),
            source="sec_edgar",
            external_id="0000320193-25-000001",
        )
        self.session.add(ev)
        self.session.flush()
        filing = Filing(
            event_id=ev.id,
            cik="0000320193",
            accession_number="0000320193-25-000001",
            form_type="10-K",
            period_end=date(2025, 9, 30),
            filed_on=date(2025, 11, 1),
            accepted_at=datetime(2025, 11, 1, tzinfo=timezone.utc),
            retrieved_at=datetime(2025, 11, 1, tzinfo=timezone.utc),
            source_url="https://www.sec.gov/example.htm",
            content_hash="a" * 64,
            raw_text=None,
            raw_storage_path="data/raw/sec/0000320193/000032019325000001/doc.htm",
        )
        self.session.add(filing)
        self.session.flush()
        self.filing_id = filing.id

    def test_v1_and_v2_coexist_and_are_idempotent_per_version(self):
        v1 = [
            self.ExtractedSection(
                section_type="risk_factors",
                item_code="1A",
                heading="Item 1A",
                text="old v1 text",
                content_hash=self.sha("old v1 text"),
                parser_version="v1",
                status="extracted",
                match_tier="anchored",
                char_count=11,
                is_oversize=False,
            )
        ]
        v2 = [
            self.ExtractedSection(
                section_type="risk_factors",
                item_code="1A",
                heading="Item 1A. Risk Factors",
                text="new v2 text",
                content_hash=self.sha("new v2 text"),
                parser_version=PARSER_VERSION,
                status="extracted",
                match_tier="anchored",
                char_count=11,
                is_oversize=False,
            )
        ]

        r1 = self.persist_sections(self.session, filing_id=self.filing_id, sections=v1)
        r2 = self.persist_sections(self.session, filing_id=self.filing_id, sections=v2)
        r2_again = self.persist_sections(self.session, filing_id=self.filing_id, sections=v2)

        self.assertFalse(r1[0].already_existed)
        self.assertFalse(r2[0].already_existed)
        self.assertTrue(r2_again[0].already_existed)

        rows = self.session.scalars(
            self.select(self.FilingSection).order_by(self.FilingSection.sequence_number)
        ).all()
        self.assertEqual([(r.parser_version, r.sequence_number) for r in rows], [("v1", 0), ("v2", 1)])


class TestGoldenFixtures(unittest.TestCase):
    def test_real_filing_golden_fixtures(self):
        self.assertTrue(FIXTURE_PATH.is_file(), f"Missing golden fixture file: {FIXTURE_PATH}")
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(fixtures), 15)

        checked = 0
        for case in fixtures:
            path = PROJECT_ROOT / case["path"]
            if not path.is_file():
                continue
            checked += 1
            raw_html = path.read_bytes().decode("utf-8", errors="replace")
            got = _by_type(extract_section_results(raw_html, case["form_type"]))

            for stype, expected in case["sections"].items():
                with self.subTest(fixture=case["label"], section=stype):
                    self.assertIn(stype, got)
                    actual = got[stype]
                    self.assertEqual(actual.status, expected["status"])
                    self.assertEqual(actual.match_tier, expected["match_tier"])
                    self.assertEqual(actual.is_oversize, expected["is_oversize"])
                    if "min_chars" in expected:
                        self.assertGreaterEqual(actual.char_count, expected["min_chars"])
                    if "max_chars" in expected:
                        self.assertLessEqual(actual.char_count, expected["max_chars"])
                    head_norm = " ".join(actual.text[:400].split()).lower()
                    tail_norm = " ".join(actual.text[-400:].split()).lower()
                    for needle in expected.get("start_contains", []):
                        self.assertIn(needle.lower(), head_norm)
                    for needle in expected.get("end_contains", []):
                        self.assertIn(needle.lower(), tail_norm)

        if checked == 0:
            self.skipTest("No archived SEC filings present under data/raw/sec")


if __name__ == "__main__":
    unittest.main()
