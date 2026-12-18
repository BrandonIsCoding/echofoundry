"""SEC filing HTML -> plain text and section extraction (Parser v2).

Parser v2 replaces BeautifulSoup's ``get_text(separator="\\n")`` (which split
inline ``<a>`` links onto standalone lines and created fake headings) with a
fast single-pass, block-aware ``lxml.html`` walker, and extracts Risk Factors
and MD&A using:

1. Tier 1 (``anchored``): ``Item <code><sep><title>`` headings supporting
   periods, em/en-dashes, colons, hyphens, whitespace, and two-line wraps,
   terminated strictly by monotonic anchored ``Item`` / ``Part`` boundaries
   (including ``Item 1C`` Cybersecurity, and distinguishing 10-Q Part I vs
   Part II).
2. Tier 2 (``standalone``): fallback for filings that place the full section
   under a standalone heading without an ``Item`` prefix (e.g. C, JPM, INTC,
   CVX) while leaving an internal cross-reference stub under the Item heading.
3. Explicit status classification when a section is not extracted:
   ``incorporated_by_reference``, ``no_material_changes``, ``below_min_chars``,
   or ``missing_heading`` — plus an ``is_oversize`` flag for extracted sections
   at or above ``OVERSIZE_SECTION_CHARS``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from lxml import html as lxml_html

PARSER_VERSION = "v2"

MIN_SECTION_CHARS = 500
STUB_CLASSIFY_MAX_CHARS = 1500
OVERSIZE_SECTION_CHARS = 400_000

VALID_SECTION_STATUSES = frozenset({
    "extracted",
    "incorporated_by_reference",
    "no_material_changes",
    "missing_heading",
    "below_min_chars",
})

VALID_MATCH_TIERS = frozenset({"anchored", "standalone"})

# Block-level HTML tags that trigger line breaks before/after.
_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3",
    "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre",
    "section", "table", "tbody", "tfoot", "thead", "tr", "ul",
})
_CELL_TAGS = frozenset({"td", "th"})
_SKIP_TAGS = frozenset({
    "script", "style", "head", "title", "meta", "link", "noscript",
})

_HORIZONTAL_WS_RE = re.compile(r"[ \t\r\f\v\u00a0\u200b]+")
# Legacy EDGAR HTML often encodes CP1252 punctuation as numeric entities
# (&#146;, &#150;, &#151;, etc.), which lxml decodes as C1 control chars.
_CP1252_CHAR_FIX = str.maketrans({
    "\x85": "...",
    "\x91": "\u2018",
    "\x92": "\u2019",
    "\x93": "\u201c",
    "\x94": "\u201d",
    "\x95": "\u2022",
    "\x96": "\u2013",
    "\x97": "\u2014",
})
_APOS = r"['\u2019\u2018\u02bc]"

# Canonical Item sequences for monotonic boundary checking.
_ORDER_10K: tuple[str, ...] = (
    "1", "1A", "1B", "1C", "2", "3", "4",
    "5", "6", "7", "7A", "8", "9", "9A", "9B", "9C",
    "10", "11", "12", "13", "14", "15", "16",
)
_RANK_10K: dict[str, int] = {code: idx for idx, code in enumerate(_ORDER_10K)}

# For 10-Q, Item numbers reset between Part I and Part II.
_ORDER_10Q: tuple[str, ...] = (
    "I:1", "I:2", "I:3", "I:4",
    "II:1", "II:1A", "II:2", "II:3", "II:4", "II:5", "II:6",
)
_RANK_10Q: dict[str, int] = {code: idx for idx, code in enumerate(_ORDER_10Q)}

_ROMAN_TO_PART = {"I": 1, "II": 2, "III": 3, "IV": 4}

# Part header line (e.g. "PART II", "Part II - Other Information").
_PART_HEADER_RE = re.compile(
    r"^part\s+(iv|iii|ii|i)(?:[.\u2014\u2013:\-\s]|$)",
    re.IGNORECASE,
)

# Anchored "Item <code>" line start; captures code and remainder after sep.
_ANCHORED_ITEM_RE = re.compile(
    r"^item\s+(\d{1,2}[a-c]?)(?:\s*[.\u2014\u2013:\-]\s*|\s+|$)(.*)$",
    re.IGNORECASE,
)

# Words that indicate an anchored "Item X ..." line is prose / cross-reference
# rather than a section heading (e.g. "Item 1A of our Form 10-K...").
_PROSE_FOLLOW_RE = re.compile(
    r"^(?:of|in|to|for|from|under|above|below|is|are|was|were|has|have|"
    r"had|requires?|contains?|provides?|describes?|discusses?|discloses?|"
    r"set\s+forth|as|and|or|which|that|will|may|should|on|at|by|with|"
    r"see|refer|appears?|included|incorporated|pursuant)\b",
    re.IGNORECASE,
)

# Known titles for section matching.
_RF_TITLE_RE = re.compile(r"^risk\s+factors\b", re.IGNORECASE)
_MDA_TITLE_RE = re.compile(
    rf"^management{_APOS}?s\s+discussion\s+and\s+analysis\b",
    re.IGNORECASE,
)
_MDA_PARTIAL_RE = re.compile(
    rf"^management{_APOS}?s\s+discussion\s+and\s+analysis(?:\s+of(?:\s+financial\s+condition)?)?$",
    re.IGNORECASE,
)
_MDA_CONT_RE = re.compile(
    r"^(?:financial\s+condition\s+and\s+results\s+of\s+operations|and\s+results\s+of\s+operations)\b",
    re.IGNORECASE,
)
_RF_PARTIAL_RE = re.compile(r"^risk$", re.IGNORECASE)
_RF_CONT_RE = re.compile(r"^factors\b", re.IGNORECASE)

# Standalone heading patterns (Tier 2).
_STANDALONE_RF_RE = re.compile(
    r"^risk\s+factors(?:\s*[.\u2014\u2013:\-]\s*|\s*$)",
    re.IGNORECASE,
)
_STANDALONE_MDA_RE = re.compile(
    rf"^(?:combined\s+)?management{_APOS}?s\s+discussion\s+and\s+analysis"
    r"(?:\s+of\s+financial\s+condition(?:\s+and\s+results\s+of\s+operations)?)?"
    r"(?:\s*\([^)]{0,120}\))?"
    r"(?:\s*[-–—]\s*results\s+of\s+operations)?"
    r"\s*[.:\u2014\u2013\-]?\s*$",
    re.IGNORECASE,
)
_CONTINUED_RE = re.compile(r"\(\s*continued\s*\)", re.IGNORECASE)

# Standalone section-terminating headings for Tier 2 extraction.
_STANDALONE_END_PATTERNS: dict[tuple[str, str], tuple[re.Pattern[str], ...]] = {
    ("10-K", "mda"): (
        re.compile(r"^quantitative\s+and\s+qualitative\s+disclosures?\s+about\s+market\s+risk\b", re.IGNORECASE),
        re.compile(r"^financial\s+statements?\s+and\s+supplementary\s+data\b", re.IGNORECASE),
        re.compile(r"^report\s+of\s+independent\s+registered\s+public\s+accounting\s+firm\b", re.IGNORECASE),
        re.compile(r"^consolidated\s+statements?\s+of\s+(?:income|operations|earnings|comprehensive\s+income)\b", re.IGNORECASE),
        re.compile(r"^controls\s+and\s+procedures\b", re.IGNORECASE),
        re.compile(r"^form\s+10-?k\s+cross[\s\-]reference\s+index\b", re.IGNORECASE),
        re.compile(r"^risk\s+factors\s*$", re.IGNORECASE),
        re.compile(r"^unresolved\s+staff\s+comments\b", re.IGNORECASE),
    ),
    ("10-K", "risk_factors"): (
        re.compile(r"^unresolved\s+staff\s+comments\b", re.IGNORECASE),
        re.compile(r"^cybersecurity\s*$", re.IGNORECASE),
        re.compile(r"^properties\s*$", re.IGNORECASE),
        re.compile(r"^legal\s+proceedings\b", re.IGNORECASE),
        re.compile(r"^mine\s+safety\s+disclosures?\b", re.IGNORECASE),
        re.compile(r"^quantitative\s+and\s+qualitative\s+disclosures?\s+about\s+market\s+risk\b", re.IGNORECASE),
        re.compile(r"^financial\s+statements?\s+and\s+supplementary\s+data\b", re.IGNORECASE),
        re.compile(r"^report\s+of\s+independent\s+registered\s+public\s+accounting\s+firm\b", re.IGNORECASE),
        re.compile(r"^controls\s+and\s+procedures\b", re.IGNORECASE),
        re.compile(r"^form\s+10-?k\s+cross[\s\-]reference\s+index\b", re.IGNORECASE),
        re.compile(r"^signatures\s*$", re.IGNORECASE),
    ),
    ("10-Q", "mda"): (
        re.compile(r"^quantitative\s+and\s+qualitative\s+disclosures?\s+about\s+market\s+risk\b", re.IGNORECASE),
        re.compile(r"^controls\s+and\s+procedures\b", re.IGNORECASE),
        re.compile(r"^legal\s+proceedings\b", re.IGNORECASE),
        re.compile(r"^signatures\s*$", re.IGNORECASE),
    ),
    ("10-Q", "risk_factors"): (
        re.compile(r"^unregistered\s+sales\s+of\s+equity\s+securities\b", re.IGNORECASE),
        re.compile(r"^defaults\s+upon\s+senior\s+securities\b", re.IGNORECASE),
        re.compile(r"^other\s+information\s*$", re.IGNORECASE),
        re.compile(r"^exhibits?\s*$", re.IGNORECASE),
        re.compile(r"^signatures\s*$", re.IGNORECASE),
    ),
}

# Known body-section titles for validating standalone boundaries on 10-K/10-Q
# when the heading has no "Item" prefix.
_TOC_MARKER_RE = re.compile(r"^(?:financial\s+)?table\s+of\s+contents\s*$", re.IGNORECASE)
_PAGE_NUMBER_RE = re.compile(r"^(?:(?:[IVX]+-)?\d{1,4}(?:\s*[-–—]\s*(?:[IVX]+-)?\d{1,4})?|[*†‡]+)$")
_PAGES_RANGE_RE = re.compile(r"^(?:[A-Za-z][A-Za-z &(),'\u2019\-]{0,55}\s+)?pages?\s+\d{1,4}\s*[-–—]\s*\d{1,4}\s*$", re.IGNORECASE)
_DOT_LEADER_RE = re.compile(r"(?:\.{3,}|…{2,})\s*\.?\s*\d{1,4}\s*$")
_SIGNATURES_RE = re.compile(r"^signatures\s*$", re.IGNORECASE)

# Status classification patterns (checked on short stubs and boilerplate-length spans).
_NO_MATERIAL_CHANGES_RE = re.compile(
    r"(?:\bno\s+material\s+changes?\b|"
    r"^\s*not\s+applicable\.?\s*$|"
    r"\bnothing\s+to\s+report\b|"
    r"\bunchanged\s+from\b|"
    r"^\s*none\.?\s*$|"
    r"^\s*n/?a\.?\s*$|"
    r"^\s*\[?\s*reserved\s*\]?\.?\s*$)",
    re.IGNORECASE,
)
_RISK_UPDATE_QUALIFIER_RE = re.compile(
    r"\b(?:except\s+as|following\s+(?:additional\s+)?risk|additional\s+risk|"
    r"new\s+risk|supplement(?:s|ing)?|update(?:s|d)?\s+to|in\s+addition\s+to\s+the\s+risk)\b",
    re.IGNORECASE,
)

_INCORPORATED_BY_REF_RE = re.compile(
    r"(?:\bincorporated\s+(?:herein\s+|by\s+reference\s+)?(?:in(?:to)?\s+this\s+report\s+)?by\s+reference\b|"
    r"\bannual\s+report\s+to\s+(?:stockholders|shareholders|shareowners)\b|"
    r"\bexhibit\s+13\b|"
    r"\bproxy\s+statement\b|"
    r"\bdef\s*14a\b|"
    r"\brefer\s+to\b[^.]{0,120}\bform\s+10-?k\b)",
    re.IGNORECASE,
)

# Section specifications per form type: (section_type, item_code, part_number_or_None).
_SECTION_SPECS: dict[str, tuple[tuple[str, str, int | None], ...]] = {
    "10-K": (
        ("risk_factors", "1A", 1),
        ("mda", "7", 2),
    ),
    "10-Q": (
        ("mda", "2", 1),
        ("risk_factors", "1A", 2),
    ),
}


@dataclass(frozen=True, slots=True)
class ExtractedSection:
    """One parsed section outcome, ready to become a FilingSection row."""

    section_type: str
    item_code: str
    heading: str | None
    text: str
    content_hash: str
    parser_version: str = PARSER_VERSION
    status: str = "extracted"
    match_tier: str | None = "anchored"
    char_count: int = 0
    is_oversize: bool = False


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_section(
    *,
    section_type: str,
    item_code: str,
    heading: str | None,
    text: str,
    status: str,
    match_tier: str | None,
) -> ExtractedSection:
    clean_heading = " ".join(heading.split())[:256] if heading else None
    char_count = len(text)
    is_oversize = status == "extracted" and char_count >= OVERSIZE_SECTION_CHARS
    return ExtractedSection(
        section_type=section_type,
        item_code=item_code,
        heading=clean_heading,
        text=text,
        content_hash=_sha256_text(text),
        parser_version=PARSER_VERSION,
        status=status,
        match_tier=match_tier,
        char_count=char_count,
        is_oversize=is_oversize,
    )


def _local_tag(el: object) -> str:
    tag = getattr(el, "tag", None)
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        tag = tag.split("}", 1)[1]
    elif ":" in tag:
        tag = tag.split(":", 1)[1]
    return tag.lower()


def _is_hidden_style(style: str | None) -> bool:
    if not style:
        return False
    compact = style.lower().replace(" ", "")
    return "display:none" in compact or "visibility:hidden" in compact


def _is_ix_header(el: object) -> bool:
    tag = getattr(el, "tag", None)
    if not isinstance(tag, str):
        return False
    low = tag.lower()
    return low.endswith("}header") or low == "ix:header"


def html_to_text(raw_html: str) -> str:
    """Convert SEC filing HTML to block-aware plain text.

    Inline elements (``<a>``, ``<span>``, ``<b>``, ``<ix:nonNumeric>``, etc.)
    stay on the same line as surrounding text, eliminating the fake standalone
    headings that ``BeautifulSoup.get_text(separator="\\n")`` created. Table
    cells get a trailing space so headings split across ``<td>`` cells merge
    cleanly onto a single line.
    """
    parser = lxml_html.HTMLParser(encoding="utf-8", recover=True, huge_tree=True)
    doc = lxml_html.fromstring(
        raw_html.encode("utf-8", errors="replace"),
        parser=parser,
    )

    chunks: list[str] = []

    def emit_newline() -> None:
        if chunks and chunks[-1] != "\n":
            chunks.append("\n")

    # Iterative DFS prevents RecursionError on deeply nested EDGAR HTML.
    stack: list[tuple[object, int]] = [(doc, 0)]
    while stack:
        el, state = stack.pop()
        if state == 1:
            local = _local_tag(el)
            if local in _CELL_TAGS:
                chunks.append(" ")
            elif local in _BLOCK_TAGS:
                emit_newline()
            tail = getattr(el, "tail", None)
            if tail:
                chunks.append(tail)
            continue

        if not isinstance(getattr(el, "tag", None), str):
            tail = getattr(el, "tail", None)
            if tail:
                chunks.append(tail)
            continue

        local = _local_tag(el)
        if local in _SKIP_TAGS or _is_ix_header(el) or _is_hidden_style(el.get("style")):
            tail = getattr(el, "tail", None)
            if tail:
                chunks.append(tail)
            continue

        if local == "br":
            emit_newline()
            tail = getattr(el, "tail", None)
            if tail:
                chunks.append(tail)
            continue

        if local in _BLOCK_TAGS:
            emit_newline()

        stack.append((el, 1))
        for child in reversed(list(el)):
            stack.append((child, 0))
        text = getattr(el, "text", None)
        if text:
            chunks.append(text)

    joined = "".join(chunks).translate(_CP1252_CHAR_FIX)
    lines: list[str] = []
    for raw_line in joined.splitlines():
        line = _HORIZONTAL_WS_RE.sub(" ", raw_line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _normalize_form(form_type: str) -> str:
    return form_type.upper().strip()


def _matches_section_title(section_type: str, text: str) -> bool:
    if section_type == "risk_factors":
        return bool(_RF_TITLE_RE.match(text))
    if section_type == "mda":
        return bool(_MDA_TITLE_RE.match(text))
    return False


def _line_part_number(line: str) -> int | None:
    """Return Roman part number (1-4) if ``line`` looks like a Part header."""
    if len(line) > 120:
        return None
    m = _PART_HEADER_RE.match(line)
    if not m:
        return None
    rest = line[m.end():].strip()
    if not rest:
        return _ROMAN_TO_PART[m.group(1).upper()]
    if rest.lower().startswith((
        "financial", "other", "of", "item", "—", "–", "-", ":", ".",
    )) and len(rest) <= 60:
        # Reject inline references like "Part II – Items 5, 7..."
        if re.match(r"^(?:items?|of\b)", rest, re.IGNORECASE):
            return None
        return _ROMAN_TO_PART[m.group(1).upper()]
    if _ROMAN_TO_PART[m.group(1).upper()] in (3, 4) and len(rest) <= 40:
        if re.match(r"^(?:items?|of\b)", rest, re.IGNORECASE):
            return None
        return _ROMAN_TO_PART[m.group(1).upper()]
    return None


def _build_part_map(lines: list[str]) -> list[int | None]:
    """Track the most recent ``Part I..IV`` header for every line."""
    current: int | None = None
    result: list[int | None] = []
    for line in lines:
        part = _line_part_number(line)
        if part is not None:
            current = part
        result.append(current)
    return result


def _is_valid_boundary_line(
    line: str,
    *,
    form: str,
    current_code: str,
    current_part: int | None,
    line_part: int | None,
) -> bool:
    """Return True if ``line`` is a monotonic anchored Item/Part boundary."""
    if _SIGNATURES_RE.match(line):
        return True

    # Part header strictly after current part terminates the section.
    part = _line_part_number(line)
    if part is not None and current_part is not None and part > current_part:
        return True

    # Ignore very long lines — real Item heading lines rarely exceed ~200 chars,
    # though a parenthetical like "(amounts in millions...)" can reach ~220.
    if len(line) > 260:
        return False

    m = _ANCHORED_ITEM_RE.match(line)
    if not m:
        return False

    item_code = m.group(1).upper()
    rest = m.group(2).strip()

    # Reject inline prose cross-references ("Item 1A of the Form 10-K...").
    if rest and _PROSE_FOLLOW_RE.match(rest):
        return False

    # Reject bare item lines with a trailing page reference in prose/TOC.
    if form == "10-K":
        current_rank = _RANK_10K.get(current_code)
        cand_rank = _RANK_10K.get(item_code)
        if current_rank is None or cand_rank is None:
            return False
        if cand_rank <= current_rank:
            return False
        # Require a short heading or empty remainder for non-adjacent jumps?
        # Wait: standard headings are <= 160 chars; prose sentences with periods
        # in the middle shouldn't trigger a boundary.
        if rest and len(rest) > 160 and ". " in rest:
            return False
        return True

    if form == "10-Q":
        current_key = f"{'I' if current_part == 1 else 'II'}:{current_code}"
        current_rank = _RANK_10Q.get(current_key)
        if current_rank is None:
            return False

        # Determine candidate's part; if unknown, infer from line_part or title.
        cand_part = line_part
        if cand_part is None:
            cand_part = current_part
        cand_key = f"{'I' if cand_part == 1 else 'II'}:{item_code}"
        cand_rank = _RANK_10Q.get(cand_key)
        if cand_rank is None:
            # Handle case where Part II header was missed before Item 1A/5/6.
            if current_part == 1 and item_code in ("1A", "5", "6"):
                cand_rank = _RANK_10Q.get(f"II:{item_code}")
            if cand_rank is None:
                return False
        if cand_rank <= current_rank:
            return False
        if rest and len(rest) > 160 and ". " in rest:
            return False
        return True

    return False


def _is_standalone_boundary_line(
    lines: list[str],
    idx: int,
    *,
    form: str,
    section_type: str,
    current_code: str,
    current_part: int | None,
    line_part: int | None,
) -> bool:
    """Return True if ``lines[idx]`` ends a Tier 2 standalone section."""
    line = lines[idx]
    if _is_valid_boundary_line(
        line,
        form=form,
        current_code=current_code,
        current_part=current_part,
        line_part=line_part,
    ):
        return True

    if len(line) > 140 or _CONTINUED_RE.search(line):
        return False

    for pat in _STANDALONE_END_PATTERNS.get((form, section_type), ()):
        if pat.match(line):
            # Guard against short standalone TOC-like labels inside body
            # (e.g. a lone "Cybersecurity" subsection bullet inside MD&A? No,
            # Cybersecurity is only an end marker for Risk Factors).
            return True

    return False


def _looks_like_toc_context(lines: list[str], idx: int) -> bool:
    """Return True if ``lines[idx]`` appears to sit inside a Table of Contents."""
    # Check if the heading line itself ends with a dot-leader + page number.
    line = lines[idx]
    if re.search(r"\.{3,}\s*\d{1,4}\s*$", line):
        return True

    # Look back a few lines for explicit "Table of Contents" / "Financial Table of Contents".
    window_back = lines[max(0, idx - 12):idx]
    has_toc_header = any(_TOC_MARKER_RE.match(l) for l in window_back)

    # Look ahead up to 10 lines for alternating short labels and page numbers.
    ahead = lines[idx + 1: idx + 11]
    if not ahead:
        return True

    page_num_count = sum(1 for l in ahead if _PAGE_NUMBER_RE.match(l))
    short_count = sum(1 for l in ahead if len(l) <= 80)
    if page_num_count >= 2 and short_count >= 5:
        return True
    if _PAGE_NUMBER_RE.match(ahead[0]) and short_count >= 3 and page_num_count >= 1:
        # e.g. "MD&A" \n "46" \n "Executive Overview" \n "47"
        return True
    if has_toc_header and page_num_count >= 2:
        return True
    return False


def _join_wrapped_mda(
    lines: list[str],
    title_idx: int,
    heading: str,
) -> tuple[str, int]:
    """If ``lines[title_idx]`` ends mid-MD&A title, merge the continuation line."""
    if (
        title_idx + 1 < len(lines)
        and _MDA_CONT_RE.match(lines[title_idx + 1])
    ):
        return f"{heading} {lines[title_idx + 1]}", title_idx + 2
    return heading, title_idx + 1


def _find_anchored_candidates(
    lines: list[str],
    *,
    section_type: str,
    target_code: str,
) -> list[tuple[int, int, str]]:
    """Return ``(start_line, body_start_line, heading)`` for Tier 1 matches."""
    candidates: list[tuple[int, int, str]] = []
    n = len(lines)

    for i, line in enumerate(lines):
        if len(line) > 320:
            continue
        m = _ANCHORED_ITEM_RE.match(line)
        if not m or m.group(1).upper() != target_code:
            continue

        rest = m.group(2).strip()
        if rest and _PROSE_FOLLOW_RE.match(rest):
            continue

        # Note: for 10-Q, do NOT reject on part_map alone because some filings
        # omit or wrap the body "PART I" / "PART II" header after the TOC. The
        # explicit section title ("Management's Discussion" vs "Unregistered
        # Sales" for Item 2, and "Risk Factors" which only exists in Part II
        # for Item 1A) disambiguates unambiguously.

        # Case 1: full heading on line i (e.g. "Item 1A. Risk Factors", "Item 7—MD&A...").
        if rest and _matches_section_title(section_type, rest):
            if section_type == "mda" and _MDA_PARTIAL_RE.match(rest):
                heading, body_start = _join_wrapped_mda(lines, i, line)
            else:
                heading, body_start = line, i + 1
            candidates.append((i, body_start, heading))
            continue

        # Case 1b: wrapped "Item 1A. Risk" / "Factors" (e.g. ORCL).
        if (
            section_type == "risk_factors"
            and rest
            and _RF_PARTIAL_RE.match(rest)
            and i + 1 < n
            and _RF_CONT_RE.match(lines[i + 1])
        ):
            candidates.append((i, i + 2, f"{line} {lines[i + 1]}"))
            continue

        # Case 2: "Item <code>." followed by title on line i+1 (SO, JPM 10-Q, ABT).
        if not rest and i + 1 < n and _matches_section_title(section_type, lines[i + 1]):
            heading = f"{line} {lines[i + 1]}"
            if section_type == "mda" and _MDA_PARTIAL_RE.match(lines[i + 1]):
                heading, body_start = _join_wrapped_mda(lines, i + 1, heading)
            else:
                body_start = i + 2
            candidates.append((i, body_start, heading))
            continue

        # Case 3: "Item 7. <Company Name>" followed by MD&A title on line i+1 (BAC).
        if (
            rest
            and len(rest) <= 120
            and not re.search(r"[.!?]\s+[A-Z]", rest)
            and i + 1 < n
            and _matches_section_title(section_type, lines[i + 1])
        ):
            heading = f"{line} {lines[i + 1]}"
            if section_type == "mda" and _MDA_PARTIAL_RE.match(lines[i + 1]):
                heading, body_start = _join_wrapped_mda(lines, i + 1, heading)
            else:
                body_start = i + 2
            candidates.append((i, body_start, heading))
            continue

    return candidates


def _find_standalone_candidates(
    lines: list[str],
    *,
    section_type: str,
) -> list[tuple[int, int, str]]:
    """Return ``(start_line, body_start_line, heading)`` for Tier 2 matches."""
    candidates: list[tuple[int, int, str]] = []

    for i, line in enumerate(lines):
        if len(line) > 160 or _CONTINUED_RE.search(line):
            continue
        if _ANCHORED_ITEM_RE.match(line):
            continue

        if section_type == "risk_factors":
            if _STANDALONE_RF_RE.match(line):
                candidates.append((i, i + 1, line))
        elif section_type == "mda":
            if _STANDALONE_MDA_RE.match(line) or _MDA_PARTIAL_RE.match(line):
                if _MDA_PARTIAL_RE.match(line):
                    heading, body_start = _join_wrapped_mda(lines, i, line)
                    if body_start > i + 1:
                        candidates.append((i, body_start, heading))
                        continue
                if _STANDALONE_MDA_RE.match(line):
                    candidates.append((i, i + 1, line))

    return candidates


def _find_end_line(
    lines: list[str],
    part_map: list[int | None],
    body_start: int,
    *,
    form: str,
    section_type: str,
    target_code: str,
    target_part: int | None,
    standalone: bool,
) -> int:
    """Find the exclusive end line index for a candidate section."""
    n = len(lines)
    for j in range(body_start, n):
        if standalone:
            if _is_standalone_boundary_line(
                lines,
                j,
                form=form,
                section_type=section_type,
                current_code=target_code,
                current_part=target_part,
                line_part=part_map[j],
            ):
                return j
        else:
            if _is_valid_boundary_line(
                lines[j],
                form=form,
                current_code=target_code,
                current_part=target_part,
                line_part=part_map[j],
            ):
                return j
    return n


def _is_toc_span(body_lines: list[str]) -> bool:
    """Return True if a candidate span is just a Table of Contents / index entry."""
    if not body_lines:
        return True
    if len(body_lines) == 1 and _PAGE_NUMBER_RE.match(body_lines[0]):
        return True
    if all(_PAGE_NUMBER_RE.match(l) for l in body_lines):
        return True
    total_chars = sum(len(l) for l in body_lines)
    if total_chars < 3000:
        # Cross-reference index tables (e.g. INTC "Pages 28 - 36", "Pages 36 - 38")
        # and dot-leader TOCs (e.g. COP "Results of Operations ... 32").
        if sum(1 for l in body_lines if _PAGES_RANGE_RE.match(l)) >= 2:
            return True
        if all(_DOT_LEADER_RE.search(l) or _PAGE_NUMBER_RE.match(l) for l in body_lines):
            return True
        # Detect mini-TOCs under Item headings (e.g. JPM 10-Q Item 2 and SO 10-K
        # Item 7 using "II-3", "II-12" multi-registrant page labels).
        if len(body_lines) >= 6:
            page_num_lines = sum(1 for l in body_lines if _PAGE_NUMBER_RE.match(l))
            if page_num_lines / len(body_lines) >= 0.35:
                return True
    return False


def _classify_stub(text: str) -> str:
    """Classify a non-empty section span shorter than ``MIN_SECTION_CHARS``."""
    # Check "no material changes" BEFORE "incorporated by reference", because
    # 10-Q Item 1A commonly says "no material changes from the risk factors
    # disclosed in our Form 10-K".
    if _NO_MATERIAL_CHANGES_RE.search(text):
        return "no_material_changes"
    if _INCORPORATED_BY_REF_RE.search(text):
        return "incorporated_by_reference"
    return "below_min_chars"


def _reclassify_boilerplate_extraction(text: str) -> str | None:
    """Catch 500–1500 char boilerplate stubs that exceed ``MIN_SECTION_CHARS``.

    Some 10-Q Item 1A sections include legal disclaimers alongside a plain
    "no material changes" statement, pushing them just past 500 chars. Real
    risk updates (containing "except as", "additional risk", etc.) stay
    ``extracted``.
    """
    if len(text) >= STUB_CLASSIFY_MAX_CHARS:
        return None
    if _NO_MATERIAL_CHANGES_RE.search(text) and not _RISK_UPDATE_QUALIFIER_RE.search(text):
        return "no_material_changes"
    if len(text) < 800 and _INCORPORATED_BY_REF_RE.search(text) and not _RISK_UPDATE_QUALIFIER_RE.search(text):
        return "incorporated_by_reference"
    return None


def _extract_one_section(
    lines: list[str],
    part_map: list[int | None],
    *,
    form: str,
    section_type: str,
    target_code: str,
    target_part: int | None,
) -> tuple[int, ExtractedSection]:
    """Extract one section using Tier 1 (anchored) then Tier 2 (standalone)."""
    # --- Tier 1: anchored "Item <code>" heading ---
    anchored_candidates = _find_anchored_candidates(
        lines,
        section_type=section_type,
        target_code=target_code,
    )

    best_anchored: tuple[int, int, str, str] | None = None  # (len, start, heading, body)
    anchored_stubs: list[tuple[int, str, str]] = []  # (start, heading, body)

    for start, body_start, heading in anchored_candidates:
        end = _find_end_line(
            lines,
            part_map,
            body_start,
            form=form,
            section_type=section_type,
            target_code=target_code,
            target_part=target_part,
            standalone=False,
        )
        body_lines = lines[body_start:end]
        if _is_toc_span(body_lines):
            continue
        body = "\n".join(body_lines).strip()
        if not body:
            continue
        if len(body) >= MIN_SECTION_CHARS:
            if best_anchored is None or len(body) > best_anchored[0]:
                best_anchored = (len(body), start, heading, body)
        else:
            anchored_stubs.append((start, heading, body))

    if best_anchored is not None:
        _, start, heading, body = best_anchored
        override = _reclassify_boilerplate_extraction(body)
        return start, _make_section(
            section_type=section_type,
            item_code=target_code,
            heading=heading,
            text=body,
            status=override or "extracted",
            match_tier="anchored",
        )

    # An explicit "no material changes" anchored stub (common in 10-Q Item 1A)
    # is definitive: do NOT fall back to Tier 2 standalone headings, which can
    # match a "Risk Factors" subsection inside MD&A (e.g. CAT 10-Q).
    for start, heading, body in anchored_stubs:
        if _classify_stub(body) == "no_material_changes":
            return start, _make_section(
                section_type=section_type,
                item_code=target_code,
                heading=heading,
                text=body,
                status="no_material_changes",
                match_tier="anchored",
            )

    # --- Tier 2: standalone heading fallback ---
    # Also try Tier 2 when Tier 1 found only a short stub (e.g. JPM/CVX/INTC
    # internal cross-references, or filings that embed the Annual Report in
    # the primary document after an IBR stub).
    standalone_candidates = _find_standalone_candidates(
        lines,
        section_type=section_type,
    )

    best_standalone: tuple[int, int, str, str] | None = None
    standalone_stubs: list[tuple[int, str, str]] = []

    for start, body_start, heading in standalone_candidates:
        if _looks_like_toc_context(lines, start):
            continue
        end = _find_end_line(
            lines,
            part_map,
            body_start,
            form=form,
            section_type=section_type,
            target_code=target_code,
            target_part=target_part,
            standalone=True,
        )
        body_lines = lines[body_start:end]
        if _is_toc_span(body_lines):
            continue
        body = "\n".join(body_lines).strip()
        if not body:
            continue
        if len(body) >= MIN_SECTION_CHARS:
            # Prefer the FIRST valid non-TOC standalone match (unless it's
            # clearly shorter than a later real section? Wait: running page
            # headers repeat inside the body, so the earliest real start wins
            # cleanly and captures the entire section).
            if best_standalone is None or len(body) > best_standalone[0]:
                best_standalone = (len(body), start, heading, body)
        else:
            standalone_stubs.append((start, heading, body))

    if best_standalone is not None:
        _, start, heading, body = best_standalone
        override = _reclassify_boilerplate_extraction(body)
        return start, _make_section(
            section_type=section_type,
            item_code=target_code,
            heading=heading,
            text=body,
            status=override or "extracted",
            match_tier="standalone",
        )

    # --- Neither tier extracted >= MIN_SECTION_CHARS: classify outcome ---
    if anchored_stubs:
        # Prefer any stub explicitly matching no_material_changes or IBR.
        for start, heading, body in anchored_stubs:
            status = _classify_stub(body)
            if status in ("no_material_changes", "incorporated_by_reference"):
                return start, _make_section(
                    section_type=section_type,
                    item_code=target_code,
                    heading=heading,
                    text=body,
                    status=status,
                    match_tier="anchored",
                )
        start, heading, body = max(anchored_stubs, key=lambda item: len(item[2]))
        return start, _make_section(
            section_type=section_type,
            item_code=target_code,
            heading=heading,
            text=body,
            status="below_min_chars",
            match_tier="anchored",
        )

    if standalone_stubs:
        start, heading, body = max(standalone_stubs, key=lambda item: len(item[2]))
        return start, _make_section(
            section_type=section_type,
            item_code=target_code,
            heading=heading,
            text=body,
            status=_classify_stub(body),
            match_tier="standalone",
        )

    return len(lines), _make_section(
        section_type=section_type,
        item_code=target_code,
        heading=None,
        text="",
        status="missing_heading",
        match_tier=None,
    )


def extract_section_results(
    raw_html: str,
    form_type: str,
) -> list[ExtractedSection]:
    """Extract and classify every expected section for ``form_type``.

    Returns one ``ExtractedSection`` per expected section (Risk Factors and
    MD&A for 10-K/10-Q), ordered by document position (missing sections last).
    Returns an empty list for unrecognized form types.
    """
    form = _normalize_form(form_type)
    specs = _SECTION_SPECS.get(form)
    if not specs:
        return []

    text = html_to_text(raw_html)
    lines = text.splitlines()
    part_map = _build_part_map(lines)

    found: list[tuple[int, ExtractedSection]] = []
    for section_type, item_code, target_part in specs:
        found.append(
            _extract_one_section(
                lines,
                part_map,
                form=form,
                section_type=section_type,
                target_code=item_code,
                target_part=target_part,
            )
        )

    found.sort(key=lambda pair: pair[0])
    return [section for _, section in found]


def extract_sections(
    raw_html: str,
    form_type: str,
    *,
    include_all_statuses: bool = False,
) -> list[ExtractedSection]:
    """Extract Risk Factors and MD&A from one filing's raw HTML.

    By default returns only ``status == "extracted"`` sections (preserving v1
    semantics for callers that only want full section text). Pass
    ``include_all_statuses=True`` (or call ``extract_section_results``) to also
    receive classified non-extracted outcomes.
    """
    results = extract_section_results(raw_html, form_type)
    if include_all_statuses:
        return results
    return [section for section in results if section.status == "extracted"]
