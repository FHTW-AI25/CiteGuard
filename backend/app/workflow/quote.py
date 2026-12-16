"""Shared quote normalization for grounding and benchmark evaluation."""

import re
import unicodedata

_LINE_HYPHEN = re.compile(r"(?<=[^\W\d_])-\s*\n\s*(?=[^\W\d_])")
_SPACE = re.compile(r"\s+")


def normalize_quote(text: str) -> str:
    """Preserve case while normalizing PDF typography and line wrapping."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        char for char in text if unicodedata.category(char) not in {"Cf", "Cc"} or char in "\n\t"
    )
    return _SPACE.sub(" ", _LINE_HYPHEN.sub("", text)).strip()
