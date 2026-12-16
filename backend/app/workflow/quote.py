"""Shared quote normalization for grounding and benchmark evaluation."""

import re
import unicodedata

_LIGATURES = str.maketrans(
    {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
)
_LINE_HYPHEN = re.compile(r"(?<=\w)-\s*\n\s*(?=\w)")
_SPACE = re.compile(r"\s+")


def normalize_quote(text: str) -> str:
    """Preserve case while normalizing PDF typography and line wrapping."""
    text = unicodedata.normalize("NFKC", text).translate(_LIGATURES)
    return _SPACE.sub(" ", _LINE_HYPHEN.sub("", text)).strip()
