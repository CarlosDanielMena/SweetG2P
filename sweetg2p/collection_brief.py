"""Generate a portable, read-only collection brief from validated GOLD coverage.

This is a snapshot of collection needs, not an instruction to alter GOLD or
linguistic rules. The only writer is the explicit Generate/Update action.
"""
from __future__ import annotations

from datetime import datetime, timezone
import unicodedata


FILENAME = 'Collection_Brief.md'
MARKER = '<!-- SweetG2P generated collection brief; regenerate from Example Requests. -->'
MAX_EXAMPLES_PER_NEED = 12


def _clean(value: object) -> str:
    """One safe Markdown line without allowing source text to introduce headings."""
    raw = unicodedata.normalize('NFC', str(value or ''))
    raw = ' '.join(raw.split())
    return ''.join(('\\' + ch) if ch in '\\`*_{}[]<>|#' else ch for ch in raw)


def _inventory_matches(records: dict, kind: str, symbol: str) -> list[str]:
    from Corpus_Validator import contains_pattern
    if kind == 'G':
        return sorted(word for word in records if symbol in word)
    if kind == 'F':
        return sorted(word for word, phones in records.items() if symbol in phones)
    if kind == 'P':
        return sorted(word for word in records if contains_pattern(word, symbol, 'ANYWHERE'))
    raise ValueError(f'Unknown inventory type: {kind!r}')


def _examples(lines: list[str], records: dict, words: list[str]) -> None:
    """Markdown entries with real GOLD, never fabricated examples."""
    if not words:
        lines.append('- Existing GOLD examples: none yet.')
        return
    lines.append(f'- Existing GOLD examples ({len(words)} distinct word(s)):')
    for word in words[:MAX_EXAMPLES_PER_NEED]:
        lines.append(f'  - `{_clean(word)}` — `{_clean(" ".join(records[word]))}`')
    if len(words) > MAX_EXAMPLES_PER_NEED:
        lines.append(f'  - ... and {len(words) - MAX_EXAMPLES_PER_NEED} more existing GOLD words.')


def build_collection_brief(*, project_name: str, language: str,
                           inventory_missing: list[dict], tracked_all: list[dict],
                           records: dict[str, tuple[str, ...]],
                           tracked_cases: list[dict],
                           generated_at: datetime | None = None) -> str:
    """Render coverage exactly from stage-001 rows, using GOLD for examples."""
    from Corpus_Validator import case_matches
    instant = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lines = [
        MARKER,
        '# GOLD Example Collection Brief',
        '',
        f'**Project:** {_clean(project_name)}',
        f'**Language:** {_clean(language) or "Unspecified"}',
        f'**Generated (UTC):** {instant.isoformat(timespec="seconds")}',
        f'**GOLD corpus:** {len(records)} distinct words',
        '',
        '## Instructions for the linguist',
        '',
        'Please propose real, distinct words for the language variety described by this project,',
        'accompanied by reviewed GOLD phoneme transcriptions (space-separated phoneme tokens).',
        'Avoid repeating words already in the GOLD corpus; existing examples below show the',
        'intended phoneme notation. Proposed data must be reviewed before being added to GOLD.',
        'A spelling and a phoneme occurring in the same word does not prove an alignment.',
        '',
        '## 1. Pending inventory needs',
        '',
    ]
    if not inventory_missing:
        lines.extend(['No inventory gaps remain at the current targets.', ''])
    for row in inventory_missing:
        kind = row['type']
        symbol = str(row['symbol'])
        label = {'G': 'Grapheme', 'F': 'Phoneme', 'P': 'Orthographic pattern'}.get(kind)
        if label is None:
            raise ValueError(f'Unknown inventory item type {kind!r}')
        words = _inventory_matches(records, kind, symbol)
        count, target, missing = int(row['words']), int(row['target']), int(row['missing'])
        if len(words) != count:
            raise ValueError(f'Coverage and GOLD disagree for {label} {symbol!r}.')
        lines.extend([
            f'### {label}: `{_clean(symbol)}`',
            '',
            f'- Coverage: **{count} / {target}** distinct GOLD words.',
            f'- **Request: {missing} additional distinct GOLD word(s)** meeting this condition.',
        ])
        _examples(lines, records, words)
        lines.append('')

    lines.extend(['## 2. Pending tracked collection goals', ''])
    report_by_name = {row['name']: row for row in tracked_all}
    pending_count = 0
    complete = []
    for case in tracked_cases:
        row = report_by_name.get(case['name'])
        if row is None:
            raise ValueError(f'Missing coverage result for tracked goal {case["name"]!r}.')
        words = sorted(w for w, phones in records.items() if case_matches(w, phones, case))
        count, target, missing = int(row['words']), int(row['target']), int(row['missing'])
        if len(words) != count or target != int(case['min_words']):
            raise ValueError(f'Coverage and GOLD disagree for tracked goal {case["name"]!r}.')
        if missing <= 0:
            complete.append((case, count, target))
            continue
        pending_count += 1
        lines.extend([
            f'### {_clean(case["name"])}',
            '',
            f'- Spelling sequence: `{_clean(case["graphemes"])}`; position: **{_clean(case["grapheme_position"])}**.',
            f'- Phoneme sequence: `{_clean(case["phonemes"])}`; phoneme position: **{_clean(case["phoneme_position"])}**.',
            f'- Coverage: **{count} / {target}** distinct GOLD words.',
            f'- **Request: {missing} additional distinct GOLD word(s)** meeting all the conditions above.',
        ])
        if case.get('request'):
            lines.append(f'- Collection note: {_clean(case["request"])}')
        _examples(lines, records, words)
        ideas = case.get('examples') or []
        if ideas:
            lines.append('- Suggested word ideas (not verified GOLD; do not count toward coverage): '
                         + ', '.join('`' + _clean(item) + '`' for item in ideas) + '.')
        lines.append('')
    if pending_count == 0:
        lines.extend(['No tracked collection goals are currently below their targets.', ''])
    lines.extend(['## 3. Completed tracked goals', ''])
    if complete:
        for case, count, target in complete:
            lines.append(f'- **{_clean(case["name"])}**: {count} / {target} GOLD words (goal met).')
    else:
        lines.append('No tracked goals are complete yet.')
    lines.extend([
        '',
        '---',
        'This document is a generated snapshot. Use **Generate / Update Brief** in',
        'SweetG2P → Example Requests to refresh it after changing GOLD or collection goals.',
        'The brief is read-only in SweetG2P and may be selected, copied, shared and exported.',
        'It never adds candidate words to the GOLD corpus automatically.',
        '',
    ])
    return '\n'.join(lines)
