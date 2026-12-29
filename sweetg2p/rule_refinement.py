"""Read-only refinement of existing MAP instructions (066CC).

Only rules actually used by an incorrect complete prediction are targeted.
Each proposed replacement is compiled and its impact is measured independently.
"""
from collections import defaultdict
from sweetg2p.rule_discovery import phoneme_distance, _partial_gap_candidates, _extended_variants


def score_correction(task, engine, source, payload, compile_source, cancelled=None, trials=None):
    line,new,kind,rule,support=task
    entries,baseline,old_dist=payload[:3]
    from sweetg2p.refinement_trials import update
    lines=trials.lines if trials else source.splitlines(keepends=True)
    def exact(p,gold):
        return p['status']=='OK' and p['phonemes']==gold
    def counts(preds):
        return {'total':len(entries),'correct':sum(exact(p,g) for p,(_,g,_) in zip(preds,entries)),
                'complete':sum(p['status']=='OK' for p in preds),
                'conflicts':sum(p['status']=='CONFLICT' for p in preds),
                'uncovered':sum(p['status']=='UNCOVERED' for p in preds)}
    raw=lines[line-1]; content=raw.rstrip('\r\n'); ending=raw[len(content):]
    comment=content.partition('#'); replacement=new+('  #'+comment[2] if comment[1] else '')
    if trials:
        trial=trials.replace(line,replacement,rule)
        after=trials.counts.copy()
    else:
        modified=''.join(lines[:line-1]+[replacement+ending]+lines[line:])
        trial=compile_source(modified)
    if trial is None:return False, None
    if kind=='context':
        updated=next((r for r in trial.mapping_rules if r['line']==line),None)
        if updated is None or not trial.more_specific(updated,{**rule,'line':-1}):return False, None
    # Same grapheme input, so words lacking it cannot change. All remaining
    # entries are accounted for in metrics, including correct words.
    preds=None if trials else list(baseline); examples=[]; gain=regressions=lost=new_incorrect=reduced=worsened=improved=0
    spelling=rule['input']
    # Output changes preserve context. A strict specialization can only
    # remove old matches. Both can alter competition at retained matches.
    for j in (trials.matches(line) if trials else range(len(entries))):
        word,gold,_=entries[j]
        old,d0=baseline[j],old_dist[j]
        if cancelled and cancelled():raise InterruptedError("Analysis cancelled.")
        if spelling not in word or word in engine.lexicon:continue
        p=trial.transcribe(word)
        if trials:
            update(after,old,gold,-1)
            update(after,p,gold,1)
        else:
            preds[j]=p
        a,b=exact(old,gold),exact(p,gold)
        gain+=int(b and not a);regressions+=int(a and not b)
        lost+=int(old['status']=='OK' and p['status']!='OK')
        new_incorrect+=int(old['status']!='OK' and p['status']=='OK' and not b)
        d1=phoneme_distance(p['phonemes'],gold) if p['status']=='OK' else None
        delta=d0-d1 if d0 is not None and d1 is not None else 0
        reduced+=delta;worsened+=int(delta<0);improved+=int(delta>0)
        if trials and trials.eligible_only and (regressions or lost or new_incorrect or worsened):
            # A per-word violation cannot be offset by later improvements.
            # The compatible-only consumer counts, but never displays, this row.
            return True, {'safe':False}
        if old['status']!=p['status'] or old['phonemes']!=p['phonemes']:
            examples.append({'word':word,'gold':' '.join(gold),
                'before':' '.join(old['phonemes']) if d0 is not None else old['status'],
                'after':' '.join(p['phonemes']) if d1 is not None else p['status'],
                'errors_before':d0,'errors_after':d1})
    if not trials: after=counts(preds)
    if not examples:return True, None
    safe=not(regressions or lost or new_incorrect or worsened) and (gain>0 or reduced>0)
    candidate={'line':line,'kind':kind,'original':content,'replacement':replacement,
                       'gain':gain,'regressions':regressions,'lost_covered':lost,'new_incorrect':new_incorrect,
                       'phoneme_errors_reduced':reduced,'phoneme_worsened_words':worsened,
                       'phoneme_improved_words':improved,'safe':safe,'after':after,
                       'support_words':support,'examples':examples}
    return True, candidate


def refine(engine, entries, source, compile_source, *, max_candidates=500,
           max_context=2, mode="standard", objective="exact", strategy="correction", on_progress=None, cancelled=None, on_performance=None, eligible_only=False):
    if strategy=="generalization":
        from sweetg2p.context_generalization import generalize
        return generalize(engine, entries, source, compile_source, max_candidates=max_candidates,
                          mode=mode, objective=objective, on_progress=on_progress, cancelled=cancelled, on_performance=on_performance, eligible_only=eligible_only)
    def progress(phase, done=0, total=0):
        if cancelled and cancelled():
            raise InterruptedError('Analysis cancelled.')
        if on_progress:
            on_progress(phase, done, total)
    def exact(p, gold):
        return p['status']=='OK' and p['phonemes']==gold
    def counts(preds):
        return {'total':len(entries),'correct':sum(exact(p,g) for p,(_,g,_) in zip(preds,entries)),
                'complete':sum(p['status']=='OK' for p in preds),
                'conflicts':sum(p['status']=='CONFLICT' for p in preds),
                'uncovered':sum(p['status']=='UNCOVERED' for p in preds)}
    progress('preparing')
    lines=source.splitlines(keepends=True)
    baseline=[]
    for word,_,_ in entries:
        if cancelled and cancelled(): raise InterruptedError('Analysis cancelled.')
        baseline.append(engine.transcribe(word))
    base=counts(baseline)
    rules={r['line']:r for r in engine.mapping_rules}
    used_good=defaultdict(set); used_bad=defaultdict(set)
    options=defaultdict(set)
    empty=engine.compiled['empty_symbol']
    def instruction(line):
        return lines[line-1].split('#',1)[0].strip()
    for index, ((word,gold,_), pred) in enumerate(zip(entries,baseline)):
        progress('output_reformulation',index,len(entries))
        if pred['status']!='OK' or pred.get('source')=='lexicon':continue
        trace=pred['trace']
        if exact(pred,gold):
            for t in trace:used_good[t['line']].add((word,t['position']))
            continue
        for t in trace:used_bad[t['line']].add((word,t['position']))
        if not trace:continue
        gaps=_partial_gap_candidates(engine,word,gold, min(12,max(len(t['input']) for t in trace)),
                                     min(12,max(len(t['output']) for t in trace)+2),
                                     phoneme_distance(pred['phonemes'],gold))
        by_pos={(t['position'],t['input']):t for t in trace}
        for (spelling,out),pos in gaps:
            t=by_pos.get((pos,spelling))
            if t is None or list(out)==t['output']:continue
            line=t['line']; old=instruction(line)
            context=old.split('/',1)[1].strip() if '/' in old else ''
            new=f'{spelling} -> {" ".join(out) if out else empty}'
            if context:new+=' / '+context
            options[(line,new,'output')].add(word)
    # Narrow an existing rule to contexts attested by its correct uses. The
    # real engine must prove that the replacement is strictly more specific.
    progress('output_reformulation',len(entries),len(entries))
    for index,(line,bad) in enumerate(used_bad.items()):
        progress('context_specialization',index,len(used_bad))
        r=rules[line]; good=used_good[line]
        if not good:continue
        for new, support in _extended_variants(r['input'],r['output'],good,empty,max_context,True).items():
            if ' / ' not in new or new==instruction(line):continue
            options[(line,new,'context')].update(w for w,_ in support)
    progress('context_specialization',len(used_bad),len(used_bad))
    ordered=sorted(options,key=lambda k:(-len(options[k]),k[2]!='output',len(k[1]),k[0],k[1]))
    # Alternate output/context hypotheses so many contextual variants cannot
    # starve output refinements under a small budget.
    groups=[[k for k in ordered if k[2]==kind] for kind in ('output','context')]
    chosen=[]
    for i in range(max(map(len,groups),default=0)):
        for group in groups:
            if i<len(group):chosen.append(group[i])
            if max_candidates is not None and len(chosen)>=max_candidates:break
        if max_candidates is not None and len(chosen)>=max_candidates:break
    old_dist=[phoneme_distance(p['phonemes'],g) if p['status']=='OK' else None for p,(_,g,_) in zip(baseline,entries)]
    candidates=[]; validated=0; tested=0; found=False; other_measured=0
    tasks=[(line,new,kind,rules[line],len(options[(line,new,kind)])) for line,new,kind in chosen]
    from sweetg2p.refinement_parallel import candidate_scores
    with candidate_scores('correction',engine,source,(entries,baseline,old_dist),tasks,
                          compile_source,score_correction,mode,progress,cancelled,on_performance,eligible_only) as rows:
        for i,(valid,candidate) in enumerate(rows):
            tested=i+1
            validated+=int(valid)
            if candidate is None:continue
            safe=candidate['safe']
            if not safe:
                other_measured+=1
                if eligible_only:continue
            gain=candidate['gain'];reduced=candidate['phoneme_errors_reduced']
            if mode=='quick':
                qualifies=safe and (objective=='either' or (objective=='exact' and gain>0) or (objective=='phoneme' and reduced>0))
                if qualifies:
                    candidates.append(candidate); found=True; break
            else:
                candidates.append(candidate)
    candidates.sort(key=lambda c:(not c['safe'],-c['gain'],c['regressions'],c['lost_covered'],c['new_incorrect'],c['phoneme_worsened_words'],-c['phoneme_errors_reduced'],c['line'],c['replacement']))
    progress('completed',tested,tested)
    return {'refinement_version':1,'baseline':base,'baseline_errors':sum(d for d in old_dist if d is not None),
            'map_rules':len(engine.mapping_rules),'targeted_rules':len(used_bad),'generated':len(options),'tested':tested,'validated':validated,
            'mode':mode,'objective':objective,'search_budget':max_candidates,'scheduled_candidates':len(chosen),
            'stop_reason':('first_safe_improvement' if found else 'budget_exhausted' if len(ordered)>len(chosen) else 'search_exhausted'),
            'candidates':candidates,**({'other_measured_proposals':other_measured} if eligible_only else {}),'note':'Independent replacement hypotheses, not additive. Only rules used by incorrect complete predictions are targeted. Replace the original line; do not append.'}
