#!/usr/bin/env python3
"""
Homoglyph & invisible-character checker for Markdown content.

Scans `src/content/**/*.md` for:
  1. Mixed-script tokens — a single letter-run where Latin and Cyrillic/Greek
     letters coexist **in the same case** (e.g. "ЅRΕ" upper-mix, "alеrt"
     lower-mix). Cross-case mixes like "SLOва" (upper-Latin + lower-Cyrillic)
     are intentional wordplay and are NOT flagged.
  2. Upper-case non-Latin tokens that look like a Latin abbreviation after
     visual transliteration (e.g. "АІ" → "AI", "ΑΙ" → "AI", "ЅЕV" → "SEV").
  3. Truly invisible Unicode: zero-width spaces/joins (U+200B–200F), bidi
     overrides (U+202A–202E), word-joiner group (U+2060–206F), BOM (U+FEFF),
     soft hyphen (U+00AD), tag block (U+E0000–U+E007F).
     Visible typography — em dash (—), en dash (–), ellipsis (…) — is allowed.
  4. Control characters other than \\n and \\t (e.g. NUL, BEL, DEL).

Exit 1 if any issue found, 0 otherwise. No dependencies beyond stdlib.

Why no pre-commit hook: the sandbox's `.git/hooks/` is ephemeral and hooks
don't cover web-edits. CI is the single source of truth; this script also
runs locally via `npm run check:homoglyphs`.
"""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

# --- Visual transliteration: non-Latin uppercase → Latin uppercase ---------
TRANSLIT = {
    # Cyrillic uppercase lookalikes
    'А': 'A', 'В': 'B', 'Е': 'E', 'К': 'K', 'М': 'M', 'Н': 'H',
    'О': 'O', 'Р': 'P', 'С': 'C', 'Т': 'T', 'У': 'Y', 'Х': 'X',
    'І': 'I', 'Ѕ': 'S', 'Ґ': 'G', 'Є': 'E', 'Ї': 'I',
    # Greek uppercase lookalikes
    'Α': 'A', 'Β': 'B', 'Ε': 'E', 'Ζ': 'Z', 'Η': 'H', 'Ι': 'I',
    'Κ': 'K', 'Μ': 'M', 'Ν': 'N', 'Ο': 'O', 'Ρ': 'P', 'Τ': 'T',
    'Υ': 'Y', 'Χ': 'X',
}

# Cyrillic + Greek ranges (for "is this letter non-Latin?" checks)
NON_LATIN_RANGES = (
    (0x0400, 0x04FF),  # Cyrillic
    (0x0500, 0x052F),  # Cyrillic Supplement
    (0x0370, 0x03FF),  # Greek and Coptic
    (0x1F00, 0x1FFF),  # Greek Extended
)

# Truly invisible / format Unicode (NOT visible typography).
# Excludes U+2013 (en dash), U+2014 (em dash), U+2018-2019 quotes, U+201C-201D
# quotes, U+2026 ellipsis — all are legitimate visible characters.
INVISIBLE_RANGES = (
    (0x200B, 0x200F),  # ZWSP, ZWNJ, ZWJ, LRM, RLM
    (0x202A, 0x202E),  # Bidi overrides (LRE, RLE, PDF, LRO, RLO)
    (0x2060, 0x206F),  # Word joiner, invisible operators, deprecated format
    (0xFEFF, 0xFEFF),  # BOM / Zero-width no-break space
    (0x00AD, 0x00AD),  # Soft hyphen
    (0xE0000, 0xE007F),  # Tag block
)


def is_latin_letter(c: str) -> bool:
    return ('A' <= c <= 'Z') or ('a' <= c <= 'z')


def is_non_latin_letter(c: str) -> bool:
    if not c:
        return False
    cp = ord(c)
    return any(lo <= cp <= hi for lo, hi in NON_LATIN_RANGES)


def is_letter(c: str) -> bool:
    return is_latin_letter(c) or is_non_latin_letter(c)


def is_invisible(c: str) -> bool:
    cp = ord(c)
    return any(lo <= cp <= hi for lo, hi in INVISIBLE_RANGES)


def is_control(c: str) -> bool:
    cp = ord(c)
    # Allow newline and tab; flag other C0 controls and DEL.
    if c in ('\n', '\t'):
        return False
    return cp < 32 or cp == 127


def find_token_issues(token: str) -> list[str]:
    """Return list of issue descriptions for a single letter-run token."""
    issues: list[str] = []

    has_upper_latin = any(c.isupper() and is_latin_letter(c) for c in token)
    has_upper_non_latin = any(c.isupper() and is_non_latin_letter(c) for c in token)
    has_lower_latin = any(c.islower() and is_latin_letter(c) for c in token)
    has_lower_non_latin = any(c.islower() and is_non_latin_letter(c) for c in token)

    # Rule A: mixed-script token — Latin and non-Latin coexist in the SAME case.
    # "ЅRΕ" (upper mix) and "alеrt" (lower mix) are flagged.
    # "SLOва" (upper-Latin + lower-Cyrillic) is intentional wordplay — not flagged.
    same_case_mix = (
        (has_upper_latin and has_upper_non_latin)
        or (has_lower_latin and has_lower_non_latin)
    )
    if same_case_mix:
        suspects = []
        for c in token:
            if is_non_latin_letter(c):
                latin = TRANSLIT.get(c.upper(), '?')
                suspects.append(
                    f"{c!r} (U+{ord(c):04X} {unicodedata.name(c, '?')}, looks like '{latin}')"
                )
        issues.append(
            f"mixed-script token '{token}': " + ', '.join(suspects)
        )
        return issues  # mixed-script already flagged; skip Rule B for same token

    # Rule B: upper-case non-Latin token that looks like a Latin abbreviation.
    # Only check tokens that are all uppercase, 2+ chars, contain non-Latin,
    # and transliterate to a fully-Latin string.
    has_latin = has_upper_latin or has_lower_latin
    has_non_latin = has_upper_non_latin or has_lower_non_latin
    if (
        len(token) >= 2
        and token.isupper()
        and has_non_latin
        and not has_latin
    ):
        transliterated = ''.join(TRANSLIT.get(c, c) for c in token)
        if all(is_latin_letter(c) for c in transliterated):
            suspects = [
                f"{c!r} (U+{ord(c):04X} {unicodedata.name(c, '?')}, looks like '{TRANSLIT.get(c, '?')}')"
                for c in token
                if is_non_latin_letter(c)
            ]
            issues.append(
                f"non-Latin uppercase token '{token}' → looks like '{transliterated}': "
                + ', '.join(suspects)
            )

    return issues


def scan_file(path: Path) -> list[str]:
    """Return list of formatted issue lines for a file."""
    text = path.read_text(encoding='utf-8')
    issues: list[str] = []

    lines = text.split('\n')
    for line_no, line in enumerate(lines, start=1):
        # Rule C & D: invisible / control characters (whole line scan).
        for col, c in enumerate(line, start=1):
            if is_invisible(c):
                issues.append(
                    f"{path}:{line_no}:{col}: invisible char {c!r} "
                    f"(U+{ord(c):04X} {unicodedata.name(c, '?')})"
                )
            if is_control(c):
                issues.append(
                    f"{path}:{line_no}:{col}: control char {c!r} "
                    f"(U+{ord(c):04X})"
                )

        # Rules A & B: split into letter-runs, check each.
        # A "letter-run" = maximal sequence of Latin/Cyrillic/Greek letters.
        # Digits, punctuation, hyphens, spaces act as separators, so
        # "SLO-трюки" becomes two clean runs ("SLO", "трюки") — not flagged.
        current_token: list[str] = []
        col = 0
        for c in line:
            col += 1
            if is_letter(c):
                current_token.append(c)
            else:
                if current_token:
                    token = ''.join(current_token)
                    for issue in find_token_issues(token):
                        issues.append(f"{path}:{line_no}:{col - len(token)}: {issue}")
                    current_token = []
        # Flush token at end of line.
        if current_token:
            token = ''.join(current_token)
            for issue in find_token_issues(token):
                issues.append(f"{path}:{line_no}:{col - len(token) + 1}: {issue}")

    return issues


def main() -> int:
    content_dir = Path('src/content')
    if not content_dir.is_dir():
        print(f"error: {content_dir} not found (run from repo root)", file=sys.stderr)
        return 2

    md_files = sorted(content_dir.rglob('*.md'))
    if not md_files:
        print(f"error: no .md files under {content_dir}", file=sys.stderr)
        return 2

    all_issues: list[str] = []
    for md in md_files:
        all_issues.extend(scan_file(md))

    if not all_issues:
        print(f"homoglyph check: OK ({len(md_files)} files scanned)")
        return 0

    print(f"homoglyph check: FAILED — {len(all_issues)} issue(s) in {len(md_files)} files\n")
    for issue in all_issues:
        print(f"  {issue}")
    print("\nThese characters are copy-paste artefacts (Telegram/WhatsApp often")
    print("inject them). Fix by retyping the word in a clean alphabet.")
    return 1


if __name__ == '__main__':
    sys.exit(main())
