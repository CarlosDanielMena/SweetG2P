"""Bounded RDA reuse on validated snapshots, never a persistent prediction store.

An appended MAP can affect only positions matching its input and full context.
Keep candidate predictions at unaffected positions; rebuild all report metrics.
Any other compiled change resets the repository. Ranking, evidence aggregation,
slot filtering and final verification always run on the current snapshot.
"""
from collections import OrderedDict
from contextlib import closing
from copy import deepcopy
import json
import unicodedata

_MISSING = object()


def rule_can_match(engine, word, rule, *, synthetic=False):
    """Potential applicability on immutable original spelling, not chosen path.

    Ignore FORBID and path viability here: false positives are safe, false
    negatives are not. Uses the exact compiled engine context matcher.
    """
    if synthetic:
        from G2P_Engine import context_matches
        matches = lambda w, a, b, r: context_matches(w, a, b, r, engine.categories)
    else:
        matches = engine._matches
    spelling = rule['input']
    start = word.find(spelling)
    while start >= 0:
        if matches(word, start, start+len(spelling), rule):
            return True
        start = word.find(spelling, start+1)
    return False


class CandidateReuse:
    MAX_GAP_UNITS = 60000
    MAX_SCORES = 1024
    MAX_WORD_SCORES = 150000
    MAX_WORD_CANDIDATES = 1024

    def __init__(self):
        self.snapshot = None
        self.words = ()
        self.baseline = {}
        self.gaps = OrderedDict()
        self.gap_units = 0
        self.scores = OrderedDict()
        self.word_scores = OrderedDict()
        self.word_score_count = 0
        self.start()

    def start(self):
        self.stats = dict(baseline_hits=0, baseline_computed=0, gap_hits=0,
                          gap_computed=0, candidate_hits=0, candidate_computed=0,
                          invalidated_words=0, invalidated_candidates=0, resets=0,
                          context_filtered_words=0, candidate_word_hits=0,
                          candidate_word_computed=0, candidate_word_invalidated=0,
                          candidate_context_skips=0)

    def _clear(self):
        self.baseline.clear()
        self.gaps.clear()
        self.gap_units = 0
        self.scores.clear()
        self.word_scores.clear()
        self.word_score_count = 0

    def sync(self, engine, entries):
        # Deep copies prevent accidental mutations of an earlier snapshot from
        # turning an actual change into an apparent cache hit.
        meta = {k:v for k,v in engine.compiled.items() if k != 'rules'}
        signature = (meta, engine.lexicon, engine.lexicon_lines,
                     tuple((w, tuple(g) if g is not None else None, line) for w,g,line in entries))
        rules = engine.compiled['rules']
        if self.snapshot is not None:
            old_sig, old_rules = self.snapshot
            if signature == old_sig and rules == old_rules:
                return
            if (signature == old_sig and len(rules) > len(old_rules)
                    and rules[:len(old_rules)] == old_rules
                    and all(r['kind'] == 'MAP' and r['input'] for r in rules[len(old_rules):])):
                added = rules[len(old_rules):]
                # Gaps use the raw spelling; transcribe normalizes NFC. Check
                # both, even though production corpus validation normalizes.
                broad = {i for i,w in enumerate(self.words) if any(
                    r['input'] in w or r['input'] in entries[i][0] for r in added)}
                affected = {i for i in broad if any(
                    rule_can_match(engine, w, r) for r in added
                    for w in (self.words[i], entries[i][0]))}
                self.stats['context_filtered_words'] += len(broad)-len(affected)
                for key, rows in list(self.word_scores.items()):
                    # Copy on invalidation: pending/returned cache snapshots
                    # never share a mutable dict across evaluations.
                    remaining = {i:v for i,v in rows.items() if i not in affected}
                    removed = len(rows)-len(remaining)
                    self.word_score_count -= removed
                    self.stats['candidate_word_invalidated'] += removed
                    if remaining: self.word_scores[key] = remaining
                    else: del self.word_scores[key]
                self.stats['invalidated_words'] += len(affected)
                for i in affected:
                    self.baseline.pop(i, None)
                for key in list(self.gaps):
                    if key[-1] in affected:
                        self.gap_units -= 1 + len(self.gaps.pop(key)[1])
                affected_words = {w for i in affected for w in (self.words[i], entries[i][0])}
                for key, (spellings, _, _, slot) in list(self.scores.items()):
                    if slot is None:
                        overlaps = any(s in w for w in affected_words for s in spellings)
                    else:
                        spelling, left, right = slot
                        candidate = dict(input=spelling,
                                         left=[dict(type=t,value=v) for t,v in left],
                                         right=[dict(type=t,value=v) for t,v in right])
                        overlaps = any(rule_can_match(engine,w,candidate,synthetic=True)
                                       for w in affected_words if spelling in w)
                    if overlaps:
                        del self.scores[key]
                        self.stats['invalidated_candidates'] += 1
            else:
                self._clear()
                self.stats['resets'] += 1
        self.snapshot = deepcopy((signature, rules))
        self.words = tuple(unicodedata.normalize('NFC', w) for w,_,_ in entries)

    def prediction(self, index, engine, word):
        if index in self.baseline:
            self.stats['baseline_hits'] += 1
        else:
            r = engine.transcribe(word)
            self.baseline[index] = dict(status=r['status'], phonemes=r['phonemes'])
            self.stats['baseline_computed'] += 1
        return self.baseline[index]

    @staticmethod
    def _ordered(tasks, keys, cache, run, hit, save, check):
        # Consume in the original order, including Quick's first-safe stop.
        # Only cache completed results actually consumed by the caller.
        plan = [(key, task, cache.get(key, _MISSING)) for key, task in zip(keys, tasks)]
        misses = [task for _, task, value in plan if value is _MISSING]
        with closing(run(misses)) as results:
            for key, task, value in plan:
                check()
                if value is _MISSING:
                    yield save(key, task, next(results))
                else:
                    yield hit(key, task, value)

    def gap_results(self, kind, settings, tasks, run, check):
        config = json.dumps(settings, sort_keys=True, ensure_ascii=False)
        keys = [(kind, config, i) for i in range(len(tasks))]
        def hit(key, task, value):
            self.stats['gap_hits'] += 1
            if key in self.gaps: self.gaps.move_to_end(key)
            return value
        def save(key, task, value):
            self.stats['gap_computed'] += 1
            weight = 1 + len(value[1])
            if weight <= self.MAX_GAP_UNITS:
                while self.gaps and self.gap_units + weight > self.MAX_GAP_UNITS:
                    _, evicted = self.gaps.popitem(last=False)
                    self.gap_units -= 1 + len(evicted[1])
                self.gaps[key] = value
                self.gap_units += weight
            return value
        return self._ordered(tasks, keys, self.gaps, run, hit, save, check)

    def _store_word_scores(self, key, rows):
        old = self.word_scores.pop(key, {})
        self.word_score_count -= len(old)
        merged = dict(old)
        merged.update(rows)
        if not merged or len(merged) > self.MAX_WORD_SCORES:
            return
        while self.word_scores and (self.word_score_count + len(merged) > self.MAX_WORD_SCORES
                                    or len(self.word_scores) >= self.MAX_WORD_CANDIDATES):
            _, evicted = self.word_scores.popitem(last=False)
            self.word_score_count -= len(evicted)
        self.word_scores[key] = merged
        self.word_score_count += len(merged)

    def candidate_results(self, kind, tasks, run, check, totals=None, partial=False):
        single = kind == 'single'
        keys = [('single', task[0], partial) if single else ('pair', task[0], task[1]) for task in tasks]
        def run_pending(pending):
            if not single:
                return run(pending)
            return run([(*task, self.word_scores.get(('single', task[0], partial), {}))
                        for task in pending])
        def hit(key, task, value):
            self.stats['candidate_hits'] += 1
            if key in self.scores: self.scores.move_to_end(key)
            _, old_totals, result, _ = value
            result = deepcopy(result)
            if single and result is not None:
                # The effects on candidate words are unchanged; the global
                # paired denominators may have changed on OTHER words.
                delta = [new-old for new,old in zip(totals,old_totals)]
                for field, amount in zip(('paired_errors_before','paired_gold_tokens','paired_words'),delta):
                    result[field] += amount
                result['paired_errors_after'] += delta[0]
                evidence = {word for word,_ in task[2]}
                result['support_words'] = len(evidence)
                result['evidence_words'] = sorted(evidence)[:8]
            elif not single and result[1] is not None:
                result[1]['support_words'] = task[4]
            return result
        def save(key, task, result):
            self.stats['candidate_computed'] += 1
            if single:
                result, rows, hits, computed, skipped = result
                self.stats['candidate_word_hits'] += hits
                self.stats['candidate_word_computed'] += computed
                self.stats['candidate_context_skips'] += skipped
                self._store_word_scores(key, rows)
            # Pair reports contain unbounded example lists. Keep only modest
            # ones; an uncached result is always still returned to discovery.
            if single or result[1] is None or len(result[1]['examples']) <= 128:
                if len(self.scores) >= self.MAX_SCORES:
                    self.scores.popitem(last=False)
                spellings = (task[1],) if single else (task[2],task[3])
                self.scores[key] = spellings, totals, deepcopy(result), task[3] if single else None
            return result
        return self._ordered(tasks, keys, self.scores, run_pending, hit, save, check)
