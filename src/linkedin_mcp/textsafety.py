"""Find and reveal characters that can disguise what text really says."""

import unicodedata

# Line breaks, tabs and the joiners that ordinary emoji and several scripts need.
ORDINARY = frozenset({"\n", "\t", "\u200c", "\u200d"})
# Control, format, surrogate and Unicode line or paragraph separator characters.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


def _is_hidden(character: str, allowed: frozenset[str]) -> bool:
    return character not in allowed and unicodedata.category(character) in _HIDDEN_CATEGORIES


def hidden_characters(text: str, allowed: frozenset[str] = ORDINARY) -> list[str]:
    """List the distinct hidden code points in `text` as `U+XXXX`."""
    return sorted({f"U+{ord(c):04X}" for c in text if _is_hidden(c, allowed)})


def visible(text: str) -> str:
    """Render hidden characters as `<U+XXXX>` so a terminal cannot act on them."""
    return "".join(
        f"<U+{ord(c):04X}>" if _is_hidden(c, ORDINARY) else c
        for c in text.replace("\r\n", "\n")
    )
