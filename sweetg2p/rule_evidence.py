"""Read-only, linguist-facing evidence for validated Rulipop instructions.

Separate *orthographic context candidates* from *actual rule applications*.
The latter are shown only with a fresh full evaluation snapshot: this helper
never runs the G2P transcriber or changes language resources.
"""
from __future__ import annotations

from collections import Counter, defaultdict


def _actual_rule_uses(rows, corpus_words: set[str]):
    """Return counts only for a complete trace-bearing evaluation over this GOLD."""
    if not isinstance(rows, list) or len(rows) != len(corpus_words):
        return None
    if {row.get('word') for row in rows if isinstance(row, dict)} != corpus_words:
        return None
    if not all(isinstance(row, dict) and isinstance(row.get('trace'), list) for row in rows):
        return None
    counts = Counter()
    samples = defaultdict(list)
    words = Counter()
    for row in rows:
        seen = set()
        for hit in row['trace']:
            if not isinstance(hit, dict) or type(hit.get('line')) is not int:
                return None
            line = hit['line']
            counts[line] += 1
            if line not in seen:
                seen.add(line)
                words[line] += 1
                if len(samples[line]) < 6:
                    samples[line].append(row['word'])
    return counts, words, samples


def _support_at_site(engine, word, pos, chosen, matching):
    """Remove one non-selected MAP locally, at this trace position only.

    Every contender consumes exactly the chosen spelling, so all have the
    same viable suffix. A different output can become maximal only when
    its sole stricter competitor is removed. The selected MAP stays maximal.
    """
    if len(matching) < 3:
        return
    selected = engine._rules_by_line.get(chosen)
    if selected is None:
        return
    # A potential supporter must agree with the selected output and be
    # incomparable with it (or have equivalent context). Most sites fail here.
    for other in matching:
        if (other is not selected and other['output'] == selected['output']
                and not engine.more_specific(selected, other)):
            break
    else:
        return
    active = []
    for rule in matching:
        end = pos + len(rule['input'])
        if not engine._matches(word, pos, end, rule):
            continue
        bans = engine._forbid_by_mapping.get((rule['input'], tuple(rule['output'])), ())
        if not any(engine._matches(word, pos, end, ban) for ban in bans):
            active.append(rule)
    winner = next((r for r in active if r['line'] == chosen), None)
    if not winner or len(active) < 3:
        return
    rivals = defaultdict(list)
    for rival in active:
        if rival['output'] == winner['output']:
            continue
        stricter = (r for r in active if r is not rival and engine.more_specific(r, rival))
        only = next(stricter, None)
        if (only is not None and only is not winner and only['output'] == winner['output']
                and next(stricter, None) is None):
            rivals[only['line']].append(rival['line'])
    for line, blocked in rivals.items():
        yield dict(line=line, position=pos + 1, selected=chosen, rivals=blocked)


def describe_rule_evidence(engine, corpus: dict, evaluation: dict | None = None,
                           sample_limit: int = 6, source_lines: list[str] | None = None) -> dict:
    """Scan exact Rulipop spelling contexts; never infer a grapheme-phoneme link.

    A context candidate means the INPUT and its complete left/right context
    match some position in a GOLD word. It does NOT mean that the rule won the
    engine's global path decision. FORBID is explicitly a constraint, not a
    mapping expected to appear in rule-use traces.
    """
    if len(corpus) > 50000:
        return {'available': False, 'reason': 'Corpus exceeds the 50,000-word limit for interactive rule evidence.'}
    evaluation = evaluation or {}
    payload = evaluation.get('payload') if isinstance(evaluation, dict) else None
    observed = None
    if (evaluation.get('fresh') and isinstance(payload, dict)
            and payload.get('valid') is True and payload.get('stage') == 'evaluation'):
        observed = _actual_rule_uses(payload.get('rows'), set(corpus))
    if observed is not None:
        # 066BB: historical traces use Rulipop SOURCE LINE numbers. Comment
        # insertion shifts those numbers without changing the rules or their
        # applications. Re-key counts by instruction ordinal, never by a shifted
        # line number (which could silently misattribute observed applications).
        remap = {}
        old_lines=payload.get('rule_lines')
        if (isinstance(old_lines,list) and len(old_lines)==len(engine.rules)
                and all(type(n) is int for n in old_lines)
                and len(set(old_lines))==len(old_lines)):
            old_counts,old_words,old_samples=observed
            counts=Counter();observed_words=Counter();observed_samples={}
            for previous,current in zip(old_lines, (r['line'] for r in engine.rules)):
                remap[previous] = current
                counts[current]=old_counts[previous]
                observed_words[current]=old_words[previous]
                observed_samples[current]=old_samples.get(previous, [])
            observed=(counts,observed_words,observed_samples)
        elif not evaluation.get('allow_legacy_lines'):
            observed=None  # Never guess old line-to-rule identities.
    counts, observed_words, observed_samples = observed if observed is not None else (None, None, None)

    sites = defaultdict(dict)
    support = defaultdict(list)
    by_word = defaultdict(list)
    if observed is not None:
        for row in payload['rows']:
            if row.get('source') == 'lexicon':
                continue
            for hit in row['trace']:
                if isinstance(hit.get('input'), str) and type(hit.get('position')) is int:
                    sites[hit['input']].setdefault(row['word'], []).append(
                        (hit['position'], remap.get(hit['line'], hit['line'])))

    # A short n-gram inverted index makes long spellings and literal
    # contexts cheap even when thousands of rules share the same input.
    # Lists are in lexical order; entries occur at most once per gram.
    # Indexing only up to 3 characters keeps space linear in corpus size.
    by_gram = defaultdict(list)
    for word in sorted(corpus):
        for n in (1, 2, 3):
            for gram in {word[i:i+n] for i in range(len(word)-n+1)}:
                by_gram[gram].append(word)

    def possible(pattern):
        n = min(3, len(pattern))
        if not n:
            return ()
        # Every matching word must contain every gram of the pattern. The
        # shortest posting list is only a prefilter; always test the full
        # pattern afterwards, including anchors.
        return min((by_gram.get(pattern[i:i+n], ())
                    for i in range(len(pattern)-n+1)), key=len)

    # Group rules sharing a spelling. Scan occurrences once per spelling, not
    # once per context rule. Keep only one group's positions in memory, and
    # restore original instruction order for output.
    groups = defaultdict(list)
    for rule in engine.rules:
        groups[rule['input']].append(rule)
    by_line = {}
    for seq, rules in groups.items():
        input_matches = [word for word in possible(seq) if seq in word]
        input_words = len(input_matches)
        occurrences = None  # positions needed only for nonliteral contexts
        # Equivalent resolved contexts (even different output phonemes or
        # category names) share spelling evidence. Cache counts and examples
        # only for this spelling group, not entire candidate-word lists.
        context_results = {}
        # Reuse the existing context scan, restricting checks to selected
        # spelling spans with at least two possible outputs.
        traced = sites.get(seq) if len({tuple(r['output']) for r in rules if r['kind']=='MAP'}) > 1 else None
        contenders = defaultdict(list)
        maps = defaultdict(list)
        if traced:
            for r in rules:
                if r['kind'] == 'MAP':
                    maps[engine._contexts(r)].append(r)
        for rule in rules:
            context = engine._contexts(rule)
            cached = context_results.get(context)
            if cached is None:
                (left_anchor, left), (right_anchor, right) = context
                if all(len(piece)==1 for piece in left+right):
                    pattern = ''.join(piece[0] for piece in left)+seq+''.join(piece[0] for piece in right)
                    # Fully literal left+input+right has exactly the same
                    # occurrence/anchor semantics as context_matches.
                    if left_anchor and right_anchor:
                        matching = (pattern,) if pattern in corpus else ()
                    elif left_anchor:
                        matching = (word for word in possible(pattern) if word.startswith(pattern))
                    elif right_anchor:
                        matching = (word for word in possible(pattern) if word.endswith(pattern))
                    else:
                        matching = input_matches if pattern == seq else (word for word in possible(pattern) if pattern in word)
                else:
                    if occurrences is None:
                        occurrences = []
                        for word in input_matches:
                            positions = []
                            pos = word.find(seq)
                            while pos != -1:
                                positions.append(pos)
                                pos = word.find(seq, pos+1)
                            occurrences.append((word, positions))
                    matching = (word for word, positions in occurrences
                                if any(engine._matches(word, pos, pos + len(seq), rule)
                                       for pos in positions))
                candidate_count = 0
                examples = []
                for word in matching:
                    if traced and word in traced:
                        contenders[word].extend(maps[context])
                    candidate_count += 1
                    if len(examples) < sample_limit:
                        examples.append({'word':word, 'gold':' '.join(corpus[word])})
                cached = context_results[context] = candidate_count, examples
            candidate_count, examples = cached
            line = rule['line']
            kind = rule['kind']
            if kind == 'FORBID':
                status = 'constraint'
            elif not candidate_count:
                status = 'no-context' if input_words else 'no-input'
            elif counts is None:
                status = 'not-evaluated'
            elif counts[line]:
                status = 'observed'
            else:
                status = 'not-applied'
            data = {'line': line, 'kind': kind, 'input': seq,
                    'output': list(rule['output']),
                    'instruction': source_lines[line - 1].strip() if source_lines and 0 < line <= len(source_lines) else seq,
                    'has_context': bool(rule['left'] or rule['right']),
                    'input_words': input_words, 'candidate_words': candidate_count,
                    'candidate_examples': examples,
                    'status': status,
                    'applications': counts[line] if counts is not None and kind == 'MAP' else None,
                    'applied_words': observed_words[line] if counts is not None and kind == 'MAP' else None,
                    'applied_examples': observed_samples.get(line, []) if counts is not None and kind == 'MAP' else [],
                    }
            by_line[line] = data
        for word, matching in contenders.items():
            if len(matching) < 3:
                continue
            for pos, chosen in traced[word]:
                for event in _support_at_site(engine, word, pos, chosen, matching):
                    support[event['line']].append((word, event))
                    by_word[word].append(event)
    for line, item in by_line.items():
        if item['kind'] != 'MAP':
            continue
        events = support.get(line, [])
        item['supporting_applications'] = len(events) if observed is not None else None
        item['supported_words'] = len({w for w, _ in events}) if observed is not None else None
        item['supporting_examples'] = [dict(event, word=w) for w, event in events[:sample_limit]]
        if events and item['status'] == 'not-applied':
            item['status'] = 'supporting'
    items = [by_line[r['line']] for r in engine.rules]
    totals = Counter(item['status'] for item in items)
    return {'available': True, 'observed_available': counts is not None,
            'observed_note': ('Applications come from the latest current Evaluate Rules snapshot.'
                              if counts is not None else
                              'Run Evaluate Rules to inspect actual rule applications. No evaluation was run automatically.'),
            'total_rules': sum(1 for r in engine.rules if r['kind'] == 'MAP'),
            'total_constraints': sum(1 for r in engine.rules if r['kind'] == 'FORBID'),
            'counts': dict(totals), 'rules': items,
            'support_by_word': dict(by_word),
            'mixed_rules': sum(bool(item.get('supporting_applications')) and item['status']=='observed' for item in items),
            'note': 'Spelling-context matches are candidates, not proof that a mapping is used or phonemically correct.'}


# The legacy full report remains available to API callers. The interactive
# UI requests only one page, with exact global totals and filtering.
EVIDENCE_PAGE_SIZE = 50


def evidence_page(report: dict, page: int, status: str = 'all', search: str = '') -> dict:
    if not report.get('available'):
        return report
    needle = search.strip().lower()
    start = (page-1)*EVIDENCE_PAGE_SIZE
    matched = 0
    # Keep at most one page and a rolling last page. This also supports a
    # page number beyond the new filtered result without a second scan.
    selected = []
    last = []
    for rule in report['rules']:
        if status == 'with-support':
            if not rule.get('supporting_applications'):
                continue
        elif status != 'all' and rule['status'] != status:
            continue
        if needle and needle not in f"{rule['line']} {rule['instruction']} {rule['input']}".lower():
            continue
        if matched % EVIDENCE_PAGE_SIZE == 0:
            last = []
        last.append(rule)
        if start <= matched < start+EVIDENCE_PAGE_SIZE:
            selected.append(rule)
        matched += 1
    pages = max(1, (matched+EVIDENCE_PAGE_SIZE-1)//EVIDENCE_PAGE_SIZE)
    if page > pages:
        page, selected = pages, last
    return {**{k:v for k,v in report.items() if k != 'rules'},
            'rules': selected,
            'paging': {'page': page, 'page_size': EVIDENCE_PAGE_SIZE, 'pages': pages,
                       'matched': matched, 'status': status, 'search': search}}
