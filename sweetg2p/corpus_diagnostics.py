"""Read-only, comprehensive GOLD input preflight shared by GUI operations.

Do not modify the underlying corpus or the numerical EM / Rulipop engines.
The local GUI deliberately rejects repeated words, including exact duplicates,
because the downstream EM trainer requires unique word keys.
"""
from __future__ import annotations

import unicodedata
from pathlib import Path


def _nfc(value: str) -> str:
    return unicodedata.normalize('NFC', value)


def inspect_corpus(path: Path, graphemes: set[str], phonemes: set[str]) -> list[dict]:
    """Return *all* actionable corpus diagnostics in source-line order."""
    path = Path(path)
    diagnostics = []

    def add(code: str, message: str, line: int | None = None,
            source: str = '', advice: str = '') -> None:
        diagnostics.append({
            'severity': 'ERROR', 'code': code, 'file': path.name,
            'line': line, 'source': source,
            'message': message, 'advice': advice,
        })

    try:
        lines = path.read_text(encoding='utf-8-sig').splitlines()
    except (OSError, UnicodeError) as exc:
        add('CORPUS-E006', f'Cannot read {path.name}.', advice='Check the file location and UTF-8 encoding.')
        diagnostics[-1]['technical'] = str(exc)
        return diagnostics

    first_occurrence = {}
    seen_words = 0
    for number, raw in enumerate(lines, 1):
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        fields = raw.split('\t')
        if len(fields) != 2 or not fields[0].strip() or not fields[1].strip():
            add('CORPUS-E001', 'Invalid GOLD row. Expected WORD<TAB>PHONEME PHONEME ...',
                number, raw, 'Use exactly one TAB between the word and its space-separated phonemes.')
            continue
        word = _nfc(fields[0].strip()).lower()
        phones = tuple(_nfc(item) for item in fields[1].split())
        if any(char.isspace() for char in word):
            add('CORPUS-E005', f'Word {word!r} contains whitespace.', number, raw,
                'A GOLD entry must contain exactly one word.')
            continue
        seen_words += 1
        if word in first_occurrence:
            first_line, first_phones = first_occurrence[word]
            conflict = first_phones != phones
            add('CORPUS-E002',
                (f'Conflicting GOLD transcriptions for {word!r}.' if conflict else f'Duplicate GOLD word {word!r}.')
                + f' First occurrence: line {first_line}; repeated: line {number}.',
                number, raw,
                'Keep one entry per word. Resolve transcription differences before training EM.')
        else:
            first_occurrence[word] = (number, phones)

        unknown_g = sorted(set(word) - graphemes)
        unknown_f = sorted(set(phones) - phonemes)
        if unknown_g or unknown_f:
            parts = []
            if unknown_g:
                parts.append(f'unknown grapheme(s) {unknown_g!r} not in Graphemes.grp')
            if unknown_f:
                parts.append(f'unknown GOLD phoneme token(s) {unknown_f!r} not in Phonemes.phn')
            add('CORPUS-E003', f'Word {word!r}: ' + '; '.join(parts) + '.',
                number, raw, 'Add valid symbols to the inventories or correct the GOLD transcription.')
    if not seen_words and not diagnostics:
        add('CORPUS-E004', 'The GOLD corpus has no records.',
            advice='Add at least one WORD<TAB>PHONEME PHONEME ... record.')
    return diagnostics


def validation_message(diagnostics: list[dict]) -> str:
    """Short summary with the first source location, but no absolute paths."""
    if not diagnostics:
        return 'Corpus validated successfully.'
    first = diagnostics[0]
    location = first['file'] + (f":{first['line']}:" if first['line'] else ':')
    count = len(diagnostics)
    return f'{count} corpus error{"s" if count != 1 else ""}. First: {location} {first["message"]}'
