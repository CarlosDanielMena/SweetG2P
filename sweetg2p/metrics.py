"""Assessment, coverage and phoneme edit statistics."""
from __future__ import annotations


def classify(row):
    if row['status'] != 'OK':
        return row['status']
    if row.get('reference') is not None and row.get('edits') is not None and row['edits'] > 0:
        return 'INCORRECT'
    if any(d.get('severity') == 'WARNING' for d in row.get('diagnostics', [])):
        return 'WARNING'
    if row.get('reference') is None:
        return 'NO_GOLD'
    return 'OK'


def metrics_for(rows):
    n = len(rows)
    complete = sum(r['status'] == 'OK' for r in rows)
    gold = [r for r in rows if r.get('reference') is not None]
    correct = sum(r['status'] == 'OK' and r.get('edits') == 0 for r in gold)
    incorrect = sum(r.get('assessment') == 'INCORRECT' for r in rows)
    ph_total = sum(len(r['reference']) for r in gold if r['status'] == 'OK')
    phoneme_edits = sum(r.get('edits') or 0 for r in gold if r['status'] == 'OK')
    return {
        'total': n, 'complete': complete, 'gold': len(gold), 'correct': correct,
        'uncovered': sum(r['status'] == 'UNCOVERED' for r in rows),
        'conflicts': sum(r['status'] == 'CONFLICT' for r in rows),
        'incorrect': incorrect,
        'warnings': sum(r['assessment'] == 'WARNING' for r in rows),
        'lexicon': sum(r['status'] == 'OK' and r['source'] == 'lexicon' for r in rows),
        'coverage': round(100 * complete / n, 2) if n else 0,
        'accuracy': round(100 * correct / len(gold), 2) if gold else None,
        'per_on_completed': round(100 * phoneme_edits / ph_total, 3) if ph_total else None,
        'per_edit_count': phoneme_edits, 'per_reference_phonemes': ph_total,
        'per_completed_gold': sum(r['status'] == 'OK' for r in gold),
        'per_note': 'PER = phoneme token edit distance / reference phonemes, for complete GOLD pronunciations only. UNCOVERED, CONFLICT and words without GOLD are excluded.',
    }



def evaluation_per_snapshot(payload: dict) -> dict:
    """Enrich historical evaluation in memory, without changing stored views."""
    metrics = payload.get('metrics')
    if not payload.get('valid') or not isinstance(metrics, dict):
        return payload
    fields = ('per_on_completed', 'per_edit_count', 'per_reference_phonemes', 'per_completed_gold', 'conflicts')
    if all(key in metrics for key in fields):
        return payload
    rows = payload.get('rows')
    if not isinstance(rows, list) or len(rows) != metrics.get('total'):
        return payload
    if any(not isinstance(r, dict) or 'status' not in r or 'reference' not in r for r in rows):
        return payload
    gold = [r for r in rows if r['reference'] is not None]
    covered = [r for r in gold if r['status'] == 'OK']
    if len(gold) != metrics.get('gold') or sum(r['status'] == 'OK' for r in rows) != metrics.get('complete'):
        return payload
    if any(not isinstance(r['reference'], list) or type(r.get('edits')) is not int or r['edits'] < 0 for r in covered):
        return payload
    tokens = sum(len(r['reference']) for r in covered)
    edits = sum(r['edits'] for r in covered)
    per = round(100 * edits / tokens, 3) if tokens else None
    if 'per_on_completed' in metrics and metrics['per_on_completed'] != per:
        return payload
    additions = dict(per_on_completed=per, per_edit_count=edits,
                     per_reference_phonemes=tokens, per_completed_gold=len(covered),
                     conflicts=sum(r['status'] == 'CONFLICT' for r in rows))
    return {**payload, 'metrics': {**additions, **metrics}}


def reachable_prefix_length(engine, word: str, completed: bool = False) -> int:
    """Longest orthographic prefix reachable by allowed mappings; not a GOLD accuracy estimate.

    A word may have many incomplete segmentation paths. The largest reached index
    shows partial progress without emitting a fictitious pronunciation.
    """
    if completed or word in engine.lexicon:
        return len(word)
    if not word or any(ch not in engine.alphabet_set for ch in word):
        return 0
    available = engine.applicable_rules(word)
    reachable = {0}
    for pos in range(len(word)):
        if pos in reachable:
            reachable.update(pos + len(rule['input']) for rule in available[pos])
    return min(len(word), max(reachable))



def locally_matched_characters(engine, word: str, completed: bool = False) -> int:
    """Characters touched by an applicable rule anywhere in a word.

    This is merely potential local rule applicability. The segments need not
    belong to a complete or even reachable left-to-right transcription path.
    """
    if completed or word in engine.lexicon:
        return len(word)
    if not word or any(ch not in engine.alphabet_set for ch in word):
        return 0
    positions = set()
    for pos, candidates in enumerate(engine.applicable_rules(word)):
        for rule in candidates:
            positions.update(range(pos, pos + len(rule['input'])))
    return min(len(word), len(positions))


def decorate(rows):
    for i, row in enumerate(rows):
        row['assessment'] = classify(row)
        row['corpus_order'] = i
        row['display_position'] = next((d['position'] + 1 for d in row.get('diagnostics', [])
                                         if isinstance(d.get('position'), int) and d.get('position') >= 0), None)
    return rows
