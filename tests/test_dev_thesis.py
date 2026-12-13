"""Invariants of the development sample chapter (decision P-06).

`samples/dev-thesis/README.md` promises three things that later edits could break
silently, and that the tools in W1-12 and the evaluator rely on. These tests hold
them: every `\\cite` key resolves, every bibliography entry is used, and a claim
never shares a line with another claim.
"""

import re
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "dev-thesis"
CHAPTER = SAMPLE / "chapter.tex"
BIBLIOGRAPHY = SAMPLE / "references.bib"

CITE = re.compile(r"\\cite\{([^}]*)\}")
BIB_ENTRY = re.compile(r"@\w+\{([^,]+),")
# A second sentence on the same line: a full stop, whitespace, then a capital.
# `et al.\ report` and `6.3\%` do not match, which is why the chapter writes
# abbreviations with the LaTeX `.\ ` form.
SECOND_SENTENCE = re.compile(r"\.\s+[A-Z]")


def _chapter_text() -> str:
    return CHAPTER.read_text(encoding="utf-8")


def _cited_keys(text: str) -> set[str]:
    keys: set[str] = set()
    for group in CITE.findall(text):
        keys |= {key.strip() for key in group.split(",")}
    return keys


def test_every_cite_key_resolves() -> None:
    cited = _cited_keys(_chapter_text())
    defined = set(BIB_ENTRY.findall(BIBLIOGRAPHY.read_text(encoding="utf-8")))
    assert cited, "the chapter cites nothing, which cannot be right"
    assert cited <= defined, f"cited but missing from the bibliography: {sorted(cited - defined)}"


def test_every_bibliography_entry_is_cited() -> None:
    cited = _cited_keys(_chapter_text())
    defined = set(BIB_ENTRY.findall(BIBLIOGRAPHY.read_text(encoding="utf-8")))
    assert defined <= cited, f"in the bibliography but never cited: {sorted(defined - cited)}"


def test_one_claim_per_line() -> None:
    """Line numbers are the join key to the labels, so two claims cannot share a line."""
    offenders = [
        (number, line)
        for number, line in enumerate(_chapter_text().splitlines(), start=1)
        if not line.lstrip().startswith("%") and SECOND_SENTENCE.search(line)
    ]
    assert not offenders, f"lines holding more than one sentence: {offenders}"


def test_the_readme_table_lists_exactly_the_bibliography_keys() -> None:
    readme = (SAMPLE / "README.md").read_text(encoding="utf-8")
    tabled = set(re.findall(r"^\| `([a-z0-9]+)` \|", readme, re.MULTILINE))
    defined = set(BIB_ENTRY.findall(BIBLIOGRAPHY.read_text(encoding="utf-8")))
    assert tabled == defined, f"README table and bibliography disagree: {tabled ^ defined}"
