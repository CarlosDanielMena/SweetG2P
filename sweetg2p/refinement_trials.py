"""066DY: single-line MAP substitutions against a fixed, validated snapshot.

A private trial can only score candidates. Accepted blocks still go through
the full compiler and an independent end-to-end GOLD audit.
"""
from functools import lru_cache
import os
from time import perf_counter
from unicodedata import normalize

from sweetg2p.rule_discovery import _compiled_slot
from sweetg2p.candidate_reuse import rule_can_match


def prepare(engine, source, payload):
    from G2P_Engine import RuleEngine
    if type(engine) is not RuleEngine or os.getenv('SWEETG2P_RRA_REFERENCE') == '1':
        return None
    return Trials(engine, source, payload)


class Trials:
    def __init__(self, engine, source, payload):
        from G2P_Engine import RuleEngine
        self.engine = engine
        self.lines = source.splitlines(keepends=True)
        self.slots = {_compiled_slot(r): r['line'] for r in engine.mapping_rules}
        self.graph = lru_cache(maxsize=10000)(engine.applicable_rules)
        self.entries, baseline, _ = payload[:3]
        self.eligible_only = payload[3]
        self.compile_seconds = 0.0
        self.matches = lru_cache(maxsize=256)(self._matches)
        self.counts = dict(total=len(baseline), correct=0, complete=0, conflicts=0, uncovered=0)
        for pred, (_,gold,_) in zip(baseline,self.entries):
            update(self.counts,pred,gold,1)

        class Trial(RuleEngine):
            def applicable_rules(self, word):
                # Base graph includes every match, even off-trace and supporting
                # rules. Remove only the replaced line and insert in source order.
                graph = self.base_graph(word).copy()
                rule = self.rules[0]
                spelling = rule['input']
                line = rule['line']
                pos = word.find(spelling)
                while pos >= 0:
                    end = pos + len(spelling)
                    group = [r for r in graph[pos] if r['line'] != line]
                    if self._matches(word,pos,end,rule) and not any(
                            self._matches(word,pos,end,f) for f in self.bans):
                        group.append(rule)
                        group.sort(key=lambda r:r['line'])
                    graph[pos] = group
                    pos = word.find(spelling,pos+1)
                return graph

            def more_specific(self, a, b):
                if a['line'] != self.rules[0]['line'] and b['line'] != self.rules[0]['line']:
                    return self.original.more_specific(a,b)
                return super().more_specific(a,b)

            def overlap_warnings(self, word):
                # Scoring reads status, phonemes and trace only.
                return []
        self.trial_class = Trial

    def _matches(self, line):
        rule = self.engine._rules_by_line[line]
        return tuple(j for j,(w,_,_) in enumerate(self.entries)
                     if rule['input'] in w and w not in self.engine.lexicon
                     and rule_can_match(self.engine,normalize('NFC',w),rule))

    def replace(self, line, replacement, original):
        from Rule_Parser import RLSValidator
        start = perf_counter()
        try:
            e = self.engine
            v = RLSValidator(replacement,e.alphabet,e.phonemes,e.compiled['empty_symbol'])
            v.categories = e.categories.copy()
            if not v.validate() or len(v.rules)!=1:
                return None
            r = v.rules[0]
            if (r['kind']!='MAP' or r['input']!=original['input']
                    or self.slots.get(_compiled_slot(r),line)!=line):
                return None
            r['line'] = line
            t = self.trial_class(dict(e.compiled,rules=[r]),e.lexicon,e.lexicon_lines)
            t.original = e
            t.base_graph = self.graph
            t.bans = e._forbid_by_mapping.get((r['input'],tuple(r['output'])),())
            return t
        finally:
            self.compile_seconds += perf_counter()-start


def update(counts,p,gold,sign):
    status = p['status']
    counts['complete'] += sign*(status=='OK')
    counts['correct'] += sign*(status=='OK' and p['phonemes']==gold)
    counts['conflicts'] += sign*(status=='CONFLICT')
    counts['uncovered'] += sign*(status=='UNCOVERED')
