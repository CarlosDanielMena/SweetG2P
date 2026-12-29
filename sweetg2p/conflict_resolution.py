"""Bounded GOLD-guided conflict analysis; never writes project files."""
from collections import defaultdict
from sweetg2p.rule_discovery import _extended_variants
from G2P_Engine import context_matches


def resolve_conflicts(engine, entries, source, compile_source, *, mode='quick',
                      max_candidates=500, max_context=3, max_steps=10,
                      on_progress=None, cancelled=None):
    def progress(phase, done=0, total=0):
        if cancelled and cancelled(): raise InterruptedError('Analysis cancelled.')
        if on_progress: on_progress(phase,done,total)
    def predict(e):
        rows=[]
        for w,_,_ in entries:
            progress('preparing') if not rows else check()
            rows.append(e.transcribe(w))
        return rows
    def check():
        if cancelled and cancelled(): raise InterruptedError('Analysis cancelled.')
    def sig(p): return p['status'],tuple(p['phonemes'])
    def exact(p,g): return p['status']=='OK' and p['phonemes']==g
    def counts(rows):
        return dict(correct=sum(exact(p,g) for p,(_,g,_) in zip(rows,entries)),
                    conflicts=sum(p['status']=='CONFLICT' for p in rows),
                    incorrect=sum(p['status']=='OK' and not exact(p,g) for p,(_,g,_) in zip(rows,entries)),
                    uncovered=sum(p['status']=='UNCOVERED' for p in rows))
    def describe(e,p,w,g,text):
        pos,spelling,rs,_=details(e,p,w,g); lines=text.splitlines()
        return dict(word=w,gold=' '.join(g),position=pos+1,spelling=spelling,
                    rules=[dict(line=r['line'],original=lines[r['line']-1],output=' '.join(r['output'])) for r in rs])
    baseline=predict(engine); original=baseline; initial=counts(baseline); current=source; steps=[]; tested=0; generated=0
    original_conflicts=[describe(engine,p,w,g,source) for p,(w,g,_) in zip(original,entries) if p['status']=='CONFLICT']
    research={}; per_word=defaultdict(int); stop='search_exhausted'
    empty=engine.compiled['empty_symbol']
    while counts(baseline)['conflicts'] and len(steps)<(1 if mode=='quick' else max_steps) and tested<max_candidates:
        candidates=hypotheses(engine,baseline,current,entries,max_context,progress); generated+=len(candidates); best_candidate=None
        for idx,rule,kind,spelling,line in candidates:
            if tested>=max_candidates:break
            progress('testing',tested,max_candidates); tested+=1; word=entries[idx][0]; per_word[word]+=1
            if line is None:
                if rule in current.splitlines():continue
                modified=current+('' if current.endswith('\n') else '\n')+rule+'\n'
            else:
                parts=current.splitlines(keepends=True); raw=parts[line-1]; comment=raw.rstrip('\r\n').partition('#')
                parts[line-1]=rule+('  #'+comment[2] if comment[1] else '')+raw[len(raw.rstrip('\r\n')):];modified=''.join(parts)
            trial=compile_source(modified)
            if trial is None:continue
            if line is not None:
                old=next(r for r in engine.mapping_rules if r['line']==line)
                updated=next((r for r in trial.mapping_rules if r['line']==line),None)
                if updated is None or not trial.more_specific(updated,{**old,'line':-1}):continue
            changed_rule=trial.rules[-1] if line is None else updated
            def can_affect(w):
                if spelling not in w:return False
                if line is not None:return True
                return any(context_matches(w,pos,pos+len(spelling),changed_rule,trial.categories)
                           for pos in range(len(w)) if w.startswith(spelling,pos))
            target=trial.transcribe(word)
            if target['status']!='OK':continue
            # All affected words checked; unchanged words lack the only input modified.
            changed=[]; resolved=[]; unsafe=[]; next_rows=list(baseline)
            for j,((w,g,_),before) in enumerate(zip(entries,baseline)):
                check()
                if not can_affect(w):continue
                after=target if w==word else trial.transcribe(w);next_rows[j]=after
                if sig(before)==sig(after):continue
                row=dict(word=w,gold=' '.join(g),before=before['status']+' · '+' '.join(before['phonemes']),after=after['status']+' · '+' '.join(after['phonemes']))
                changed.append(row)
                if before['status']=='CONFLICT' and exact(after,g):resolved.append(w)
                else:unsafe.append(row)
            if unsafe or not resolved:
                if not exact(target,entries[idx][1]) and word not in research:
                    research[word]=dict(rule=rule,kind=kind,output=' '.join(target['phonemes']),other_changes=sum(x['word']!=word for x in changed))
                continue
            candidate=dict(rule=rule,kind=kind,line=line,resolved=sorted(set(resolved)),examples=changed,
                           support_words=len(set(resolved)),single_word_support=len(set(resolved))==1,
                           affected_words=len({w for w,_,_ in entries if spelling in w}),after=counts(next_rows))
            rank=(-len(resolved),line is not None,len(rule),rule)
            if best_candidate is None or rank<best_candidate[0]:best_candidate=(rank,candidate,modified,trial,next_rows)
            if mode=='quick':break
        if best_candidate is None:
            stop='budget_exhausted' if tested>=max_candidates else 'search_exhausted';break
        _,candidate,current,engine,baseline=best_candidate;steps.append(candidate)
        research.clear() # Earlier non-exact trials belong to a different rule source.
        stop='first_safe_resolution' if mode=='quick' else 'step_limit'
    if counts(baseline)['conflicts']==0:stop='all_resolved'
    elif tested>=max_candidates and mode!='quick':stop='budget_exhausted'
    # Independently audit full corpus from original to final, not just affected words.
    if steps:
        progress('ranking',0,len(entries)); final=compile_source(current)
        if final is None:raise RuntimeError('Final resolution source did not compile.')
        audited=[]
        for i,((w,g,_),before) in enumerate(zip(entries,original)):
            check();after=final.transcribe(w);audited.append(after)
            if sig(before)!=sig(after) and not(before['status']=='CONFLICT' and exact(after,g)):
                raise RuntimeError('Final conflict resolution changed an unrelated GOLD prediction.')
            if sig(after)!=sig(baseline[i]):raise RuntimeError('Final audit differs from trial results.')
        baseline=audited;engine=final
    unresolved=[]; refs=defaultdict(set)
    for w,g,_ in entries:refs[w].add(tuple(g))
    for p,(w,g,_) in zip(baseline,entries):
        if p['status']!='CONFLICT':continue
        row=describe(engine,p,w,g,current);row['tested']=per_word[w];row['research']=research.get(w)
        row['exception_candidate']=bool(g and len(refs[w])==1 and all(ch in engine.alphabet_set for ch in w) and empty not in g)
        unresolved.append(row)
    progress('completed',tested,tested)
    return dict(conflict_version=1,mode=mode,baseline=initial,after=counts(baseline),steps=steps,
                original_conflicts=original_conflicts,unresolved=unresolved,tested=tested,generated=generated,
                max_candidates=max_candidates,stop_reason=stop,proposed_source=current if steps else None,
                note='Safe means only CONFLICT → exact GOLD changes; all other GOLD outputs and states preserved. No rule found is not proof of impossibility. Single-word support may overfit. Lexical exceptions are review candidates, not applied.')


def details(e,p,w,g):
    d=next(d for d in p['diagnostics'] if d['code']=='G2P-E001'); pos=d['position']
    graph=e.applicable_rules(w); viable=[False]*(len(w)+1); viable[-1]=True
    for i in range(len(w)-1,-1,-1):
        viable[i]=any(viable[i+len(r['input'])] for r in graph[i])
    def best(i):
        rs=[r for r in graph[i] if viable[i+len(r['input'])]]
        if not rs:return []
        length=max(len(r['input']) for r in rs); rs=[r for r in rs if len(r['input'])==length]
        return [r for r in rs if not any(e.more_specific(o,r) for o in rs if o is not r)]
    rs=best(pos); spelling=rs[0]['input']; end=pos+len(spelling)
    prefix=tuple(t for step in p['trace'] for t in step['output'])
    # Enumerate up to 8 distinct suffix outputs along existing maximal paths.
    # Always use contexts in the original word, not an isolated suffix.
    suffixes={len(w):[()]}
    for i in range(len(w)-1,end-1,-1):
        outs=[]
        for r in best(i):
            for tail in suffixes.get(i+len(r['input']),[]):
                v=tuple(r['output'])+tail
                if v not in outs and len(outs)<8:outs.append(v)
        suffixes[i]=outs
    residual=set(); gold=tuple(g)
    if gold[:len(prefix)]==prefix:
        for tail in suffixes.get(end,[]):
            if len(prefix)+len(tail)<=len(gold) and (not tail or gold[-len(tail):]==tail):
                out=gold[len(prefix):len(gold)-len(tail) if tail else len(gold)]
                if len(out)<=8:residual.add(out)
    return pos,spelling,rs,residual

def hypotheses(e,rows,text,entries,max_context,progress):
    """Shared round-robin candidate generation for the CRA and RSMA."""
    empty=e.compiled['empty_symbol']
    def exact(p,g): return p['status']=='OK' and p['phonemes']==g
    groups=[]; seen=set()
    good_by_line=defaultdict(list)
    for idx,(old,(word,gold,_)) in enumerate(zip(rows,entries)):
        if idx%64==0:progress('generating')
        if exact(old,gold):
            for t in old['trace']:good_by_line[t['line']].append((word,t['position']))
    for idx,(p,(w,g,_)) in enumerate(zip(rows,entries)):
        if p['status']!='CONFLICT':continue
        progress('generating'); pos,spelling,rs,residual=details(e,p,w,g)
        existing={tuple(r['output']) for r in rs}; local=[]
        # GOLD residual first, then existing outputs, then targeted FORBID.
        for out in sorted(residual|existing,key=lambda x:(x not in residual,len(x),x)):
            variants=_extended_variants(spelling,out,[(w,pos)],empty,max_context,True)
            for rule in variants:
                if ' / ' not in rule:continue
                context=rule.split(' / ',1)[1]
                if context.startswith('[') and context.endswith(']'):continue # whole-word memorization belongs to LEA
                kind='gold_mapping' if out not in existing else 'context_disambiguation'
                priority=0 if out in residual else 2
                local.append((priority,len(rule),rule,kind,spelling,None))
                if out in existing:local.append((3,len(rule),'FORBID '+rule,'constraint',spelling,None))
        # Narrow an existing rule using contexts actually observed in exact words.
        for r in rs:
            good=good_by_line.get(r['line'],[])
            if not good:continue
            variants=_extended_variants(spelling,r['output'],good,empty,max_context,True)
            for rule,support in sorted(variants.items(),key=lambda item:(-len(item[1]),len(item[0]),item[0]))[:25]:
                if ' / ' not in rule:continue
                context=rule.split(' / ',1)[1]
                if context.startswith('[') and context.endswith(']'):continue
                if any((word==w and at==pos) for word,at in support):continue
                local.append((4,len(rule),rule,'context_refinement',spelling,r['line']))
        # Per conflict queue, round-robin below so one word cannot monopolize budget.
        groups.append([(idx,rule,kind,spelling,line) for _,_,rule,kind,spelling,line in sorted(set(local),key=lambda t:(t[0],t[1],t[2],t[3],t[5] or 0))])
    ordered=[]
    for depth in range(max(map(len,groups),default=0)):
        progress('generating')
        for group in groups:
            if depth>=len(group):continue
            item=group[depth]; key=(item[0],item[1],item[4])
            if key not in seen:seen.add(key);ordered.append(item)
    return ordered
