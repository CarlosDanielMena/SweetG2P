"""Phoneme symbol rename/merge across SweetG2P linguistic SOURCE files.

Pure text transformations: never use unrestricted substring replacement.  Only
phoneme-token positions are rewritten.  Higher-level code validates staged files
and performs a rollback-safe multi-file commit.
"""
from __future__ import annotations

import ast
import re
import unicodedata
from collections import Counter

SOURCE_KEYS = ('phonemes', 'corpus', 'rules', 'exceptions', 'corpus_cfg', 'em_cfg')


def _token_substitute(text: str, old: str, new: str) -> tuple[str, int]:
    # A phoneme is a whitespace-delimited token, NOT a substring of an IPA token.
    pattern = r'(?<!\S)' + re.escape(old) + r'(?!\S)'
    return re.subn(pattern, lambda m: new, text)


def _line_rewrite(key: str, source: str, old: str, new: str, is_merge: bool):
    changed, counts, examples = [], 0, []
    for number, line in enumerate(source.splitlines(keepends=True), 1):
        before = line
        left = line.rstrip('\r\n')
        newline = line[len(left):]
        if not left.strip() or left.lstrip().startswith('#'):
            changed.append(line)
            continue
        if key == 'phonemes':
            if left.strip() == old:
                counts += 1
                # Merge = remove source symbol, keeping the already-existing target.
                left = '' if is_merge else left.replace(old, new)
                if is_merge:
                    newline = ''  # remove whole line; never leave another inventory entry
        elif key in ('corpus', 'exceptions'):
            if left.count('\t') == 1:
                spelling, pron = left.split('\t', 1)
                transformed, n = _token_substitute(pron, old, new)
                counts += n
                left = spelling + '\t' + transformed
        elif key == 'rules':
            # Never touch input graphemes, cluster definitions, orthographic
            # contexts, or comments; only the OUTPUT part of MAP/FORBID rules.
            original, sep, comment = left.partition('#')
            if '->' in original:
                input_part, arrow, rest = original.partition('->')
                output_context = re.split(r'(\s+/\s+)', rest, maxsplit=1)
                out, n = _token_substitute(output_context[0], old, new)
                counts += n
                left = input_part + arrow + out + ''.join(output_context[1:]) + (sep + comment if sep else '')
        result = left + newline
        changed.append(result)
        if result != before and len(examples) < 8:
            examples.append({'line': number, 'before': before.rstrip('\r\n'), 'after': result.rstrip('\r\n')})
    return ''.join(changed), counts, examples


def _cfg_rewrite(key: str, content: str, old: str, new: str):
    """AST-target only documented phonemic fields; preserve unrelated source.

    EM.cfg FORBIDDEN/VALIDATED_MAPPINGS: only output (tuple item 1).
    Corpus.cfg TARGETED_COVERAGE_CASES: only dict['phonemes'] string.
    Never modify quoted literals elsewhere, comments or orthographic settings.
    """
    tree = ast.parse(content)
    lines = content.splitlines(keepends=True)
    changes = []
    def replacement(node):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            return
        changed, n = _token_substitute(node.value, old, new)
        if n:
            # Column offsets are UTF-8 BYTES in CPython's AST. Convert to codepoint
            # offsets before slicing the source, even when IPA occurs earlier.
            def cp_index(row, byte_col):
                return len(row.encode('utf-8')[:byte_col].decode('utf-8'))
            start = sum(len(x) for x in lines[:node.lineno-1]) + cp_index(lines[node.lineno-1], node.col_offset)
            end = sum(len(x) for x in lines[:node.end_lineno-1]) + cp_index(lines[node.end_lineno-1], node.end_col_offset)
            changes.append((start, end, repr(changed), n, node.lineno))
    for statement in tree.body:
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
            continue
        name = statement.targets[0].id
        value = statement.value
        if key == 'em_cfg' and name in ('FORBIDDEN_MAPPINGS', 'VALIDATED_MAPPINGS') and isinstance(value, (ast.List, ast.Tuple)):
            for pair in value.elts:
                if isinstance(pair, (ast.Tuple, ast.List)) and len(pair.elts) == 2:
                    replacement(pair.elts[1])
        if key == 'corpus_cfg' and name == 'TARGETED_COVERAGE_CASES' and isinstance(value, (ast.List, ast.Tuple)):
            for case in value.elts:
                if isinstance(case, ast.Dict):
                    for k, v in zip(case.keys, case.values):
                        if isinstance(k, ast.Constant) and k.value == 'phonemes':
                            replacement(v)
    result = content
    for start, end, text, n, num in sorted(changes, reverse=True):
        result = result[:start] + text + result[end:]
    samples=[]
    for _, _, _, _, number in changes[:8]:
        # The exact source line can be inspected in the before/after preview.
        before = lines[number-1].rstrip('\r\n')
        after_lines = result.splitlines()
        after = after_lines[number-1] if number-1 < len(after_lines) else ''
        samples.append({'line':number, 'before':before, 'after':after})
    return result, sum(x[3] for x in changes), samples


def propose(texts: dict[str,str], source_symbol: str, target_symbol: str) -> dict:
    old = unicodedata.normalize('NFC', source_symbol.strip())
    new = unicodedata.normalize('NFC', target_symbol.strip())
    if not old or not new or old == new or any(ch.isspace() for ch in old + new):
        raise ValueError('Enter two different single phoneme symbols without spaces.')
    if len(old)>64 or len(new)>64 or old == '∅' or new == '∅':
        raise ValueError('Deletion markers and excessively long symbols are not permitted.')
    inventory = [unicodedata.normalize('NFC', line.strip()) for line in texts['phonemes'].splitlines()
                 if line.strip() and not line.lstrip().startswith('#')]
    if old not in inventory:
        raise ValueError(f'{old!r} is not a declared phoneme in Phonemes.phn.')
    merging = new in inventory
    changed = {}
    impacts = []
    total = 0
    for key in SOURCE_KEYS:
        if key not in texts:continue
        if key in ('corpus_cfg', 'em_cfg'):
            result, count, samples = _cfg_rewrite(key, texts[key], old, new)
        else:
            result, count, samples = _line_rewrite(key, texts[key], old, new, merging)
        if result != texts[key]: changed[key] = result
        impacts.append({'key':key, 'occurrences':count, 'examples':samples, 'changed':result != texts[key]})
        total += count
    return {'source':old, 'target':new, 'merge':merging, 'changed':changed,
            'files':impacts, 'total_occurrences':total}
