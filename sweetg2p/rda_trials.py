"""066DX: pass-local MAP trials. Never used for accepting or rechecking a block."""
from functools import lru_cache
import os


def trial_factory(engine, source, fallback, scoring=None):
    from G2P_Engine import RuleEngine
    from Rule_Parser import RLSValidator
    from sweetg2p.rule_discovery import _compiled_slot
    if type(engine) is not RuleEngine or os.getenv('SWEETG2P_RDA_REFERENCE') == '1':
        return fallback
    compiled = engine.compiled
    offset = len(source.rstrip().splitlines())
    occupied = {_compiled_slot(r) for r in engine.mapping_rules}
    # The base graph is independent of the proposals. Its lists are read-only.
    graph = lru_cache(maxsize=8192)(engine.applicable_rules)

    if scoring is not None:
        entries, _, _, full, distances, _ = scoring
        totals = (sum(d for d in distances if d is not None),
                  sum(len(g) for (_,g,_),ok in zip(entries,full) if ok), sum(full))

        @lru_cache(maxsize=128)
        def indices(spelling):
            return tuple(i for i,(w,_,_) in enumerate(entries)
                         if spelling in w and w not in engine.lexicon)

    class Trial(RuleEngine):
        def applicable_rules(self, word):
            extra = super().applicable_rules(word)
            return [a+b if b else a for a,b in zip(self._base_graph(word), extra, strict=True)]

        def more_specific(self, a, b):
            if a['line'] <= offset and b['line'] <= offset:
                return self._base_engine.more_specific(a, b)
            return super().more_specific(a, b)

        def overlap_warnings(self, word):
            # Diagnostics are not consumed by candidate scoring. The full
            # engine still produces them for audits and user-facing results.
            return []

    def build(instruction):
        # RDA emits one or two literal MAPs. Do not incrementally compile
        # declarations, references, FORBID, or arbitrary replacement sources.
        lines = instruction.splitlines()
        if (len(lines) not in (1, 2) or any('->' not in line for line in lines)
                or any(c in instruction for c in '{}#=')):
            return fallback(instruction)
        parser = RLSValidator(instruction, compiled['grapheme_inventory'],
                              compiled['phoneme_inventory'], compiled['empty_symbol'])
        if not parser.validate():
            return None
        if len(parser.rules) != len(lines) or any(r['kind'] != 'MAP' for r in parser.rules):
            return fallback(instruction)
        for rule in parser.rules:
            if _compiled_slot(rule) in occupied:
                return None
            rule['line'] += offset
        trial = Trial(dict(compiled, rules=parser.rules), engine.lexicon, engine.lexicon_lines)
        trial._base_engine = engine
        trial._base_graph = graph
        trial._forbid_by_mapping = engine._forbid_by_mapping
        if scoring is not None:
            trial._rda_subset = totals, indices
        return trial
    return build
