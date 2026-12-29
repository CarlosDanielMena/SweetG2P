"""Conservative, read-only structural suggestions for initial EM configuration.

This is NOT a learned G2P aligner: word lengths and GOLD token counts cannot
identify actual grapheme/phoneme boundaries. All conclusions are advisory.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import math

# Seed weights are relative initializers, not estimated mapping probabilities.
SEEDS = {
    (1, 1): (1.0, 1.0), (2, 1): (0.65, 0.8),
    (1, 2): (0.45, 0.2), (1, 0): (0.35, 0.07),
    (3, 1): (0.25, 0.35), (2, 2): (0.28, 0.2),
    (3, 2): (0.15, 0.12), (2, 0): (0.12, 0.07),
    (4, 1): (0.08, 0.15), (1, 3): (0.10, 0.08),
    (4, 2): (0.09, 0.10),
}
CORE = ((1, 1), (2, 1), (1, 2), (1, 0))
ADDITIONAL = ((3, 1), (2, 2), (3, 2), (2, 0), (4, 1), (1, 3), (4, 2))


def _alignment_path(g: int, p: int, operations):
    return _cached_alignment(g, p, tuple(operations))


@lru_cache(maxsize=8000)
def _cached_alignment(g: int, p: int, operations):
    """Minimum-cost structural segmentation (no lexical mapping assumptions)."""
    if not g or g > 250 or p > 250:
        return None
    scores = {(0, 0): (0.0, ())}
    for i in range(g + 1):
        for j in range(p + 1):
            current = scores.get((i, j))
            if current is None:
                continue
            cost, path = current
            for a, b in operations:
                if i + a > g or j + b > p:
                    continue
                # Explicit complexity penalty: favor short local operations.
                penalty = 1.0 + .58 * (a - 1) + .64 * abs(b - 1) + (.22 if b == 0 else 0)
                candidate = (round(cost + penalty, 8), path + ((a, b),))
                key = (i + a, j + b)
                if key not in scores or candidate < scores[key]:
                    scores[key] = candidate
    result = scores.get((g, p))
    return result[1] if result else None


def analyze(records, current_ops, current_factors, current_weights):
    """Return transparent heuristic suggestions and structural feasibility."""
    lengths = [(len(word), len(phones)) for word, phones in sorted(records.items())]
    total = len(lengths)
    if not total:
        raise ValueError('Add GOLD words with pronunciations before using the EM assistant.')
    # Preserve rare/long examples while bounding cost for large corpora.
    step = max(1, math.ceil(total / 1200))
    sampled = lengths[::step]
    candidates = list(CORE)
    # Length asymmetry is weak evidence, not proof of multi-character mappings.
    severe_short = sum(1 for g, p in lengths if g - p >= 2)
    length_diff = sum(1 for g, p in lengths if g != p)
    expanded = sum(1 for g, p in lengths if p > g)
    threshold = max(4, math.ceil(total * .015))
    if severe_short >= threshold:
        candidates.append((3, 1))
    if length_diff >= threshold:
        candidates.append((2, 2))
    if severe_short >= threshold * 2:
        candidates.append((3, 2))
    if sum(1 for g, p in lengths if g - p >= 3) >= threshold:
        candidates.append((2, 0))
    if sum(1 for g, p in lengths if g - p >= 4) >= threshold:
        candidates.append((4, 1))
    if expanded >= threshold and sum(1 for g, p in lengths if p > 2 * g) >= 1:
        candidates.append((1, 3))
    # Add more complex types only if needed to make the structural lengths feasible.
    rejected = [pair for pair in lengths if _alignment_path(*pair, candidates) is None]
    for op in ADDITIONAL:
        if not rejected:
            break
        if op in candidates:
            continue
        improves = sum(_alignment_path(g, p, (*candidates, op)) is not None for g, p in rejected)
        if improves:
            candidates.append(op)
            rejected = [pair for pair in rejected if _alignment_path(*pair, candidates) is None]
    used = Counter()
    for g, p in sampled:
        path = _alignment_path(g, p, candidates)
        if path:
            used.update(path)
    total_steps = sum(used.values()) or 1
    union = list(dict.fromkeys([*current_ops, *candidates]))
    rows = []
    for op in union:
        factor, seed = SEEDS.get(op, (0.1, 0.1))
        count = used[op]
        share = count / total_steps
        # A small evidence-based adjustment to conservative seed values;
        # no pretence that these are posterior or true mapping probabilities.
        adjustment = max(.85, min(1.15, .9 + 2 * share))
        suggested = round(seed * adjustment, 4)
        if op == (1, 1):
            suggested = 1.0
        rows.append({
            'key': f'{op[0]}->{op[1]}', 'graphemes': op[0], 'phonemes': op[1],
            'current': op in current_ops, 'recommended': op in candidates,
            'current_weight': current_weights.get(op),
            'suggested_weight': suggested,
            'current_factor': current_factors.get(op), 'new_factor': factor,
            'sample_uses': count,
            'reason': ('Fundamental one-to-one anchor' if op == (1, 1) else
                       'Conservative alignment candidate' if op in CORE else
                       'Longer correspondence suggested by length patterns' if op in candidates else
                       'Existing project operation (preserved)'),
        })
    feasible = sum(_alignment_path(g, p, candidates) is not None for g, p in lengths)
    return {
        'word_count': total, 'sample_count': len(sampled),
        'limited_evidence': total < 100,
        'feasible_words': feasible, 'infeasible_words': total - feasible,
        'length_differences': length_diff, 'length_expansions': expanded,
        'operations': rows,
        'disclaimer': ('Heuristic based on spelling lengths, GOLD phoneme-token counts and '
                       'conservative structural alignment. It does not discover true '
                       'grapheme-to-phoneme boundaries or train EM. Feasibility is not accuracy.'),
    }
