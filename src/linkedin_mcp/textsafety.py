"""Find and reveal characters that can disguise what text really says."""

import unicodedata

# Line breaks, tabs and the joiners that ordinary emoji and several scripts need.
ORDINARY = frozenset({"\n", "\t", "\u200c", "\u200d"})
# Control, format, surrogate and Unicode line or paragraph separator characters.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp", "Zs"})
# Characters that render as nothing but belong to other categories. The two
# variation selectors used by ordinary emoji (U+FE0E, U+FE0F) are not listed.
_INVISIBLE_RANGES = (
    (0x034F, 0x034F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
    (0x2800, 0x2800), (0x3164, 0x3164), (0xFE00, 0xFE0D), (0xFFA0, 0xFFA0),
    (0xE0100, 0xE01EF),
)


def _is_hidden(character: str, allowed: frozenset[str]) -> bool:
    if character in allowed or character == " ":
        return False
    if unicodedata.category(character) in _HIDDEN_CATEGORIES:
        return True
    return any(low <= ord(character) <= high for low, high in _INVISIBLE_RANGES)


def hidden_characters(text: str, allowed: frozenset[str] = ORDINARY) -> list[str]:
    """List the distinct hidden code points in `text` as `U+XXXX`."""
    return sorted({f"U+{ord(c):04X}" for c in text if _is_hidden(c, allowed)})


def visible(text: str) -> str:
    """Render hidden characters as `<U+XXXX>` so a terminal cannot act on them."""
    return "".join(
        f"<U+{ord(c):04X}>" if _is_hidden(c, ORDINARY) else c
        for c in text.replace("\r\n", "\n")
    )
