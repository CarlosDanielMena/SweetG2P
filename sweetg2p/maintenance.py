"""Read-only RSMA. Workers screen independent edits. The parent certifies the exact source."""
from functools import lru_cache
from sweetg2p.candidate_reuse import rule_can_match
from collections import defaultdict, Counter
from G2P_Engine import RuleEngine
from sweetg2p.rda_parallel import compile_snapshot, RDAProcesses, worker_count
from sweetg2p.rule_discovery import adverse_flags, phoneme_distance
from sweetg2p.conflict_resolution import details, hypotheses


def signature(row):
    return row['status'], tuple(row['phonemes'])


def deactivate(source, numbers, reason, append=()):
    lines = source.splitlines(keepends=True)
    for n in numbers:
        line = lines[n-1].rstrip('\r\n')
        lines[n-1] = '# '+line+' # RSMA: '+reason+lines[n-1][len(line):]
    text = ''.join(lines)
    if append:
        text += ('' if text.endswith('\n') else '\n')+'\n'+'\n'.join(append)+'\n'
    return text


def without(engine, line):
    compiled = dict(engine.compiled, rules=[r for r in engine.rules if r['line'] != line])
    return RuleEngine(compiled, engine.lexicon, engine.lexicon_lines)


def merge_groups(engine):
    """Union one context slot only. Never invent a Cartesian product of two slots."""
    groups = defaultdict(dict)
    for r in engine.mapping_rules:
        left, right = (tuple((a['type'], a['value']) for a in r[s]) for s in ('left','right'))
        atoms = left + (('separator','_'),) + right
        for i,(kind,value) in enumerate(atoms):
            if kind not in ('literal','category'):
                continue
            members = (value,) if kind=='literal' else tuple(engine.categories[value]['elements'])
            if members:
                key = r['input'], tuple(r['output']), atoms[:i], atoms[i+1:]
                groups[key][r['line']] = members
    for key, slots in sorted(groups.items(), key=lambda item:(-len(item[1]),item[0])):
        if len(slots)>1:
            yield key, slots


def merged_block(engine, key, slots, originals):
    spelling, out, left, right = key
    elements = sorted({v for members in slots.values() for v in members})
    name = next((k for k,v in engine.categories.items() if sorted(v['elements'])==elements),None)
    lines = ['# '+originals[n-1]+' # RSMA: Merged rule' for n in slots]+['']
    if not name:
        i = 1
        while f'RSMA_CLUSTER_{i:03d}' in engine.categories:
            i += 1
        name = f'RSMA_CLUSTER_{i:03d}'
        lines.append(name+' = {'+','.join(elements)+'}')
    def token(atom):
        k,v = atom
        if k=='category':return '{'+v+'}'
        if k=='boundary':return '[' if v=='START' else ']'
        return v
    ctx = ' '.join(map(token, left+(('category',name),)+right))
    lines.append(spelling+' -> '+(' '.join(out) or engine.compiled['empty_symbol'])+' / '+ctx)
    return lines


def counts(engine, rows, entries):
    full = [(phoneme_distance(p['phonemes'],g),len(g))
            for p,(_,g,_) in zip(rows,entries) if p['status']=='OK']
    ok = len(full)
    exact = sum(d==0 for d,_ in full)
    return dict(total=len(entries),correct=exact,incorrect=ok-exact,complete=ok,
                uncovered=sum(p['status']=='UNCOVERED' for p in rows),
                conflicts=sum(p['status']=='CONFLICT' for p in rows),maps=len(engine.mapping_rules),
                phoneme_errors=sum(d for d,_ in full),gold_phonemes=sum(n for _,n in full))


def assess(entries, before, after):
    """Count each distinct GOLD row once even when several risk categories overlap."""
    changes, risks = [],Counter()
    resolved = exact = new_correct = adverse = increase = 0
    for (word,gold,n),a,b in zip(entries,before,after):
        if signature(a)==signature(b):continue
        old, new = a['status'], b['status']
        if (new=='CONFLICT' and old!='CONFLICT') or (old=='CONFLICT' and new!='OK'):
            return None
        d0 = phoneme_distance(a['phonemes'],gold) if old=='OK' else None
        d1 = phoneme_distance(b['phonemes'],gold) if new=='OK' else None
        flags = adverse_flags(old,d0==0,d0,new,d1==0,d1)
        if old=='CONFLICT':
            resolved += 1
            exact += int(d1==0)
            flags = []  # A complete non-exact resolution is valid in RSMA only.
        if d0 is not None and d1 is not None:
            increase += max(0,d1-d0)
        new_correct += int(d1==0 and d0!=0)
        adverse += int(bool(flags))
        risks.update(flags)
        changes.append(dict(entry=n,word=word,gold=' '.join(gold),risks=flags,
                            before=' '.join(a['phonemes']) if old=='OK' else old,
                            after=' '.join(b['phonemes']) if new=='OK' else new,
                            errors_before=d0,errors_after=d1))
    return dict(resolved=resolved,to_correct=exact,to_incorrect=resolved-exact,
                new_correct=new_correct,adverse=adverse,risks=dict(risks),
                increase=increase,changes=changes)


def edit_source(source, task):
    rule, kind, spelling, line = task
    return deactivate(source,[line] if line else [],'Conflicting rule',[rule] if rule else [])


class _DeletionView:
    """Read-only graph after removing MAPs. Never remove a FORBID this way."""
    transcribe = RuleEngine.transcribe

    def __init__(self, engine, omitted, graph):
        self.alphabet_set = engine.alphabet_set
        self.lexicon = engine.lexicon
        self.lexicon_lines = engine.lexicon_lines
        self.more_specific = engine.more_specific
        self.omitted = omitted
        self.graph = graph

    def applicable_rules(self, word):
        return [[r for r in group if r['line'] not in self.omitted]
                for group in self.graph(word)]

    def overlap_warnings(self, word):
        # The independent screen compares only status and output.
        return []


def _edit_engine(engine, removed, block, text):
    """Validate one generated suffix against all surviving instructions.

    The edit comments out MAP lines in place. Existing categories and line
    numbers stay valid. The normal validator checks duplicate slots across
    both parts, including conflicting outputs and the FORBID policy.
    """
    from Rule_Parser import RLSValidator
    c = engine.compiled
    fragment = '\n'.join(block)
    if (not block or any(len(s.splitlines())>1 for s in block)
            or any(engine._rules_by_line[n]['kind']!='MAP' for n in removed)):
        return compile_snapshot(engine,text)
    parser = RLSValidator(fragment, c['grapheme_inventory'],c['phoneme_inventory'],c['empty_symbol'])
    parser.categories = engine.categories.copy()
    parser.rules = [r for r in engine.rules if r['line'] not in removed]
    start = len(parser.rules)
    if not parser.validate():
        return None
    offset = len(text.splitlines())-len(block)
    for r in parser.rules[start:]:
        r['line'] += offset
    for name in parser.categories.keys()-engine.categories.keys():
        parser.categories[name]['line'] += offset
    return RuleEngine(dict(c,rules=parser.rules,categories=parser.categories),
                      engine.lexicon,engine.lexicon_lines)


def screen(kind, engine, source, payload, task, check=lambda:None):
    if kind=='maintenance_delete':
        entries, signatures = payload
        line, indices = task
        if not indices:return True
        # Worker engine lifetime is one immutable scoring phase.
        if not hasattr(engine, '_rsma_graph'):
            engine._rsma_graph = lru_cache(maxsize=4096)(engine.applicable_rules)
        trial = _DeletionView(engine, {line}, engine._rsma_graph)
        for i in indices:
            check()
            if signature(trial.transcribe(entries[i][0]))!=signatures[i]:return False
        return True
    entries, rows = payload
    rule, op, spelling, line = task
    trial = (_edit_engine(engine,{line} if line else set(),[rule],edit_source(source,task))
             if rule else without(engine,line))
    if trial is None:return None
    added = trial.rules[-1] if rule else None
    if line and rule:
        old = next(r for r in engine.mapping_rules if r['line']==line)
        if not trial.more_specific(added,dict(old,line=-1)):return None
    # Preserve entry order. Unchanged rows add nothing to assess().
    affected, before, after = [], [], []
    old = engine._rules_by_line[line] if line else None
    for j,entry in enumerate(entries):
        check()
        w=entry[0]
        if spelling not in w or w in engine.lexicon:continue
        if not ((old and rule_can_match(engine,w,old)) or
                (added and rule_can_match(trial,w,added))):continue
        affected.append(entry)
        before.append(rows[j])
        after.append(trial.transcribe(w))
    impact=assess(affected,before,after)
    return impact if impact and impact['resolved'] else None


class Maintenance:
    def __init__(self,engine,entries,source,progress,cancelled,pool):
        self.initial = self.engine = engine
        self.source = source
        self.entries = entries
        self.progress = progress or (lambda *args:None)
        self.cancelled = cancelled
        self.pool = pool
        self._sites = None
        self.tested = 0
        self.steps = []
        self.rows = self.original = self.predict(engine,'prepare')
        self.baseline = counts(engine,self.rows,entries)

    def check(self):
        if self.cancelled and self.cancelled():raise InterruptedError('Analysis cancelled.')

    def predict(self,engine,phase=None):
        result = []
        for i,(word,_,_) in enumerate(self.entries):
            self.check()
            if phase and i%25==0:self.progress(phase,i,len(self.entries))
            result.append(engine.transcribe(word))
        if phase:self.progress(phase,len(result),len(result))
        return result

    def score(self,kind,payload,tasks):
        if self.pool and len(tasks)>1:
            if kind=='maintenance_conflict':
                payload=(payload[0],[dict(status=r['status'],phonemes=r['phonemes']) for r in payload[1]])
            yield from self.pool.run(kind,self.engine,self.source,payload,tasks,
                                     batch_size=128 if kind=='maintenance_delete' else 12,
                                     cancelled=self.cancelled)
        else:
            for task in tasks:
                self.check()
                yield screen(kind,self.engine,self.source,payload,task,self.check)

    def remove(self,unused,cycle):
        phase = 'unused' if unused else 'redundancy'
        self.progress(phase,0,0)
        # Include applicable rules outside the winning trace (viability, ties, conflicts).
        support = Counter(t['line'] for row in self.rows for t in row['trace'])
        # Deleting MAPs leaves the applicability of all surviving lines
        # intact. Merges append fresh lines and invalidate this index.
        graph = lru_cache(maxsize=10000)(self.engine.applicable_rules)
        if self._sites is None:
            sites = defaultdict(list)
            for i,row in enumerate(self.rows):
                self.check()
                if row.get('source')=='lexicon':continue
                for line in {r['line'] for rs in graph(row['word']) for r in rs}:
                    sites[line].append(i)
            self._sites = sites
        sites = self._sites
        tasks = sorted(((r['line'],sites[r['line']]) for r in self.engine.mapping_rules
                        if (r['line'] not in support)==unused),key=lambda x:(support[x[0]],x[0]))
        originals = self.source.splitlines()
        signatures = [signature(p) for p in self.rows]
        accepted = []
        omitted = set()
        self.progress(phase,0,len(tasks))
        # Screen independently, then retest on the evolving block. Candidates rejected
        # on an earlier snapshot can be reconsidered on the next cycle.
        for i,neutral in enumerate(self.score('maintenance_delete',(self.entries,signatures),tasks)):
            self.check()
            line, indices = tasks[i]
            self.tested += 1
            if neutral:
                omitted.add(line)
                trial = _DeletionView(self.engine,omitted,graph)
                for j in indices:
                    self.check()
                    if signature(trial.transcribe(self.entries[j][0]))!=signatures[j]:
                        omitted.remove(line)
                        break
                else:
                    accepted.append(line)
            self.progress(phase,i+1,len(tasks))
        if accepted:
            reason='Unused rule' if unused else 'Redundant rule'
            self.source = deactivate(self.source,accepted,reason)
            self.engine = compile_snapshot(self.initial,self.source)
            if self.engine is None:raise ValueError('Invalid deactivation block.')
            self.rows = self.predict(self.engine)
            if [signature(r) for r in self.rows]!=signatures:
                raise ValueError('Deactivation changed a GOLD prediction.')
            self.steps.extend(dict(kind=phase,cycle=cycle,lines=[n],originals=[originals[n-1]],
                                   support=support[n]) for n in accepted)

    def merge(self,cycle):
        self.progress('merging',0,0)
        groups=list(merge_groups(self.engine))
        active={r['line'] for r in self.engine.mapping_rules}
        originals=self.source.splitlines()
        for i,(key,slots) in enumerate(groups):
            self.check()
            self.progress('merging',i,len(groups))
            slots={n:v for n,v in slots.items() if n in active}
            if len(slots)<2:continue
            block=merged_block(self.engine,key,slots,originals)
            text=deactivate(self.source,slots,'Merged rule',block)
            self.tested+=1
            trial=_edit_engine(self.engine,slots,block,text)
            if trial is None:continue
            # The merged context is the union of the original alternatives.
            updated=self.rows.copy()
            # All old contexts are included in the generated union. Check
            # old and new positions explicitly, irrespective of the trace.
            previous=[self.engine._rules_by_line[n] for n in slots]
            merged=trial.mapping_rules[-1]
            for j,(word,_,_) in enumerate(self.entries):
                self.check()
                if key[0] not in word:continue
                if not (rule_can_match(trial,word,merged) or
                        any(rule_can_match(self.engine,word,r) for r in previous)):continue
                updated[j]=trial.transcribe(word)
                if signature(updated[j])!=signature(self.rows[j]):break
            else:
                active.difference_update(slots)
                self._sites = None
                self.source,self.engine,self.rows=text,trial,updated
                self.steps.append(dict(kind='merge',cycle=cycle,lines=list(slots),
                                       originals=[originals[n-1] for n in slots],rule='\n'.join(block[len(slots)+1:])))
        self.progress('merging',len(groups),len(groups))

    def simplify(self,max_cycles):
        stop='cycle_limit'
        cycle=0
        while max_cycles is None or cycle<max_cycles:
            self.check()
            cycle+=1
            self.progress('cycle',cycle,max_cycles or 0)
            start=len(self.steps)
            maps_before=len(self.engine.mapping_rules)
            self.remove(True,cycle)
            self.remove(False,cycle)
            self.merge(cycle)
            if start==len(self.steps):
                stop='stable'
                break
            # Each accepted removal or merge reduces the active MAP count.
            # An uncapped cycle search therefore terminates at a fixed point.
            if len(self.engine.mapping_rules)>=maps_before:
                raise ValueError('Simplification failed its strict rule-count invariant.')
        final=compile_snapshot(self.initial,self.source)
        if final is None:raise ValueError('Could not compile the final rule set.')
        rows=self.predict(final,'final')
        if any(signature(a)!=signature(b) for a,b in zip(self.original,rows)):
            raise ValueError('The proposed source failed final equivalence verification.')
        return dict(steps=self.steps,after=counts(final,rows,self.entries),cycles=cycle,
                    proposed_source=self.source if self.steps else None,stop_reason=stop)

    def candidates(self):
        self.progress('generating',0,0)
        raw=hypotheses(self.engine,self.rows,self.source,self.entries,3,
                       lambda *_:self.check())
        tasks={}
        for row,(word,gold,_) in zip(self.rows,self.entries):
            self.check()
            if row['status']=='CONFLICT':
                _,spelling,rs,_=details(self.engine,row,word,gold)
                for r in rs:tasks[('', 'deactivation', spelling, r['line'])]=None
        for _,rule,kind,spelling,line in raw:
            tasks[rule,kind,spelling,line]=None
        return list(tasks)

    def verify(self,source,old,phase=None):
        trial=compile_snapshot(self.initial,source)
        if trial is None:raise ValueError('Could not compile the conflict proposal.')
        rows=self.predict(trial,phase)
        impact=assess(self.entries,old,rows)
        if not impact or not impact['resolved']:
            raise ValueError('Conflict proposal failed final GOLD verification.')
        return trial,rows,impact

    def resolve(self,explore,max_candidates,max_risk_words):
        alternatives=[]
        conflicts=[]
        lines=self.source.splitlines()
        for (word,gold,n),p in zip(self.entries,self.rows):
            self.check()
            if p['status']=='CONFLICT':
                pos,_,rules,_=details(self.engine,p,word,gold)
                conflicts.append(dict(word=word,entry=n,position=pos+1,
                    rules=[dict(line=r['line'],text=lines[r['line']-1]) for r in rules]))
        stop='no_conflicts'
        limited=False
        # Each safe step strictly decreases the number of conflicting entries.
        while any(p['status']=='CONFLICT' for p in self.rows):
            self.check()
            self.progress('round',len(self.steps)+1,self.baseline['conflicts'])
            tasks=self.candidates()
            remaining=None if max_candidates is None else max_candidates-self.tested
            limited=remaining is not None and len(tasks)>remaining
            if limited:tasks=tasks[:remaining]
            # Only the best safe candidate (or three exploratory candidates)
            # can be selected. Do not retain thousands of full GOLD impact lists.
            ranked=[]
            safe_found=False
            self.progress('resolving',0,len(tasks))
            for i,impact in enumerate(self.score('maintenance_conflict',(self.entries,self.rows),tasks)):
                self.tested+=1
                self.progress('resolving',i+1,len(tasks))
                if not impact or impact['adverse']>max_risk_words:continue
                rule,kind,spelling,line=tasks[i]
                priority=(-impact['resolved'],impact['adverse'],-impact['new_correct'],
                          impact['increase'],int(bool(rule))+int(bool(line)),len(rule),i)
                if not impact['adverse']:safe_found=True
                if explore or not impact['adverse']:
                    ranked.append((priority,tasks[i],impact))
                    ranked.sort(key=lambda item:item[0])
                    del ranked[3 if explore else 1:]
            if explore and safe_found:
                raise ValueError('Safe resolutions are available. Run the safe analysis first.')
            if not safe_found and not explore:
                stop='candidate_limit' if limited else 'no_safe_solution'
                break
            chosen=ranked
            for _,task,estimate in chosen:
                rule,kind,spelling,line=task
                text=edit_source(self.source,task)
                trial,rows,impact=self.verify(text,self.rows,'final' if explore else 'checking')
                if impact!=estimate or impact['adverse']>(max_risk_words if explore else 0):
                    raise ValueError('Conflict screening disagrees with the full audit.')
                step=dict(kind=kind,lines=[line] if line else [],rule=rule,
                          originals=[self.source.splitlines()[line-1]] if line else [])
                if explore:
                    alternatives.append(dict(steps=[step],impact=impact,proposed_source=text,
                                             after=counts(trial,rows,self.entries)))
                else:
                    self.engine,self.source,self.rows=trial,text,rows
                    self.steps.append(step)
            if explore:
                stop='candidate_limit' if limited else 'alternatives'
                break
            if max_candidates is not None and self.tested>=max_candidates and any(p['status']=='CONFLICT' for p in self.rows):
                stop='candidate_limit'
                break
        if self.steps:
            engine,rows,impact=self.verify(self.source,self.original,'final')
            if impact['adverse'] or any(signature(a)!=signature(b) for a,b in zip(rows,self.rows)):
                raise ValueError('Unsafe combined resolution.')
        else:
            engine,rows=self.initial,self.original
            impact=assess(self.entries,rows,rows)
        return dict(steps=self.steps,impact=impact,conflicts=conflicts,after=counts(engine,rows,self.entries),
                    proposed_source=self.source if self.steps else None,alternatives=alternatives,
                    can_explore=bool(not explore and not self.steps and self.baseline['conflicts']),
                    stop_reason=stop)


def analyze(engine,entries,source,*,strategy='simplify',explore=False,max_cycles=10,
            max_candidates=500,max_risk_words=5,on_progress=None,cancelled=None):
    workers=worker_count(len(entries))
    with RDAProcesses(workers) as pool:
        run=Maintenance(engine,entries,source,on_progress,cancelled,pool)
        if strategy=='simplify':
            if explore:raise ValueError('Exploration requires Conflict Resolution.')
            result=run.simplify(max_cycles)
        else:
            result=run.resolve(explore,max_candidates,max_risk_words)
        run.check()
        for item in [result]+result.get('alternatives',[]):
            text=item.get('proposed_source') or ''
            if len(text)>2_000_000 or len(text.encode('utf-8'))>2_500_000:
                raise ValueError('Proposed Rulipop exceeds the editor file size limit. Reduce the search budget.')
        return dict(result,maintenance_version=1,strategy=strategy,explore=explore,
                    baseline=run.baseline,tested=run.tested,workers=workers)
