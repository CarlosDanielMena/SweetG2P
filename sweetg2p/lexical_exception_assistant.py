"""Read-only lexical exception review; no inference that a rule is impossible."""
from collections import Counter, defaultdict


def analyze(engine, entries, make_trial, *, on_progress=None, cancelled=None):
    def tick(phase, done, total):
        if cancelled and cancelled():
            raise InterruptedError('Analysis cancelled.')
        if on_progress:
            on_progress(phase, done, total)

    def state(pred, gold):
        if pred['status'] != 'OK':
            return pred['status']
        if gold is None:
            return 'NO GOLD'
        return 'CORRECT' if pred['phonemes'] == gold else 'INCORRECT'

    groups = defaultdict(list)
    baseline = []
    counts = Counter()
    tick('preparing', 0, len(entries))
    for i, (word, gold, line) in enumerate(entries, 1):
        tick('preparing', i, len(entries))
        pred = engine.transcribe(word)
        status = state(pred, gold)
        counts[status] += 1
        baseline.append((word, gold, line, pred, status))
        groups[word].append(baseline[-1])
    candidates, blocked, additions = [], [], {}
    empty = engine.compiled['empty_symbol']
    for i, (word, rows) in enumerate(groups.items(), 1):
        tick('generating', i, len(groups))
        if all(r[4] == 'CORRECT' for r in rows):
            continue
        _, gold, line, pred, status = rows[0]
        statuses = sorted(set(r[4] for r in rows))
        item = {'word': word, 'line': line, 'lines': [r[2] for r in rows],
                'status': status if len(statuses) == 1 else ' / '.join(statuses),
                'statuses': statuses, 'gold': ' '.join(gold or []),
                'output': ' '.join(pred['phonemes']), 'source': pred['source'],
                'references': sorted(set(' '.join(r[1] or []) for r in rows))}
        if word in engine.lexicon:
            reason = 'Existing lexical exception; review manually, never overwrite.'
        elif len(rows) != 1:
            reason = 'Multiple GOLD rows for this spelling; review references first.'
        elif not gold:
            reason = 'Missing or empty GOLD reference.'
        elif not word or any(c.isspace() for c in word) or word.startswith('#') or set(word)-engine.alphabet_set:
            reason = 'Spelling cannot be represented in the current lexical exception format or grapheme inventory.'
        elif any(p not in engine.phonemes or p == empty for p in gold):
            reason = 'GOLD contains invalid lexical phoneme tokens.'
        elif status not in ('CONFLICT', 'UNCOVERED', 'INCORRECT'):
            reason = 'No eligible problem state.'
        else:
            item['entry'] = word + '\t' + ' '.join(gold)
            candidates.append(item)
            additions[word] = gold
            continue
        item['reason'] = reason
        blocked.append(item)
    # A single real-engine audit of all candidates together. Lexicon lookup is
    # exact-spelling and precedes rule application: each subset is independent.
    tick('testing', 0, len(entries))
    trial = make_trial(additions) if additions else engine
    for i, (word, gold, line, old, status) in enumerate(baseline, 1):
        tick('testing', i, len(entries))
        new = trial.transcribe(word)
        if word in additions:
            if new['status'] != 'OK' or new['phonemes'] != gold or new['source'] != 'lexicon':
                raise ValueError('Lexical exception audit failed for '+word)
        elif (old['status'], old['phonemes'], old['source']) != (new['status'], new['phonemes'], new['source']):
            raise ValueError('Unexpected unrelated prediction change for '+word)
    tick('completed', len(entries), len(entries))
    order = {'CONFLICT': 0, 'UNCOVERED': 1, 'INCORRECT': 2}
    candidates.sort(key=lambda x: (order[x['status']], x['word']))
    blocked.sort(key=lambda x: x['word'])
    return {'lexical_version': 1, 'total': len(entries), 'counts': dict(counts),
            'existing_exceptions': len(engine.lexicon), 'candidates': candidates,
            'blocked': blocked, 'verified_together': True,
            'note': 'Verified on saved GOLD only. Candidates are not evidence that no rule exists. Review individually; lexical exceptions override Rulipop. No files changed.'}
