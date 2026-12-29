"""066CI: evidence-backed context relaxation, without adding MAP rules."""
from sweetg2p.rule_discovery import phoneme_distance


def side_variants(atoms, side):
    """Remove outer restrictions only. Literals can be shortened characterwise;
    category tokens are atomic and boundaries can be removed, never moved."""
    pieces=[]
    for atom in atoms:
        if atom['type']=='literal':
            pieces.extend(atom['value'])
        elif atom['type']=='category':
            pieces.append('{'+atom['value']+'}')
        else:
            pieces.append('[' if side=='left' else ']')
    # Adjacent single letters need no spaces, but separated letters are also
    # valid Rulipop atoms; join contiguous literals for readable replacements.
    def render(xs):
        result=[]
        for x in xs:
            if len(x)==1 and x not in '[]' and result and not result[-1].startswith(('{','[',']')):
                result[-1]+=x
            else: result.append(x)
        return ' '.join(result)
    return [(render(pieces[n:] if side=='left' else pieces[:len(pieces)-n]), n)
            for n in range(len(pieces)+1)]


def score_generalization(task, engine, source, payload, compile_source, cancelled=None, trials=None):
    line,new,removed,r,new_matches,old_match_words,affected=task
    entries,baseline,distances=payload[:3]
    from sweetg2p.refinement_trials import update
    lines=trials.lines if trials else source.splitlines(keepends=True)
    def counts(preds):
        return {'total':len(entries),'correct':sum(p['status']=='OK' and p['phonemes']==g for p,(_,g,_) in zip(preds,entries)),
                'complete':sum(p['status']=='OK' for p in preds),'conflicts':sum(p['status']=='CONFLICT' for p in preds),
                'uncovered':sum(p['status']=='UNCOVERED' for p in preds)}
    def occurrences(p,line):
        return {t['position'] for t in p['trace'] if t['line']==line} if p['status']=='OK' else set()
    raw=lines[line-1];content=raw.rstrip('\r\n');ending=raw[len(content):]
    comment=content.partition('#'); replacement=new+('  #'+comment[2] if comment[1] else '')
    if trials:
        trial=trials.replace(line,replacement,r)
        after=trials.counts.copy()
    else:
        modified=''.join(lines[:line-1]+[replacement+ending]+lines[line:])
        trial=compile_source(modified)
    if trial is None:return False, None
    updated=next((rr for rr in trial.mapping_rules if rr['line']==line),None)
    if updated is None or updated['input']!=r['input'] or updated['output']!=r['output'] or (not trials and len(trial.mapping_rules)!=len(engine.mapping_rules)):return False, None
    # The engine proves the original context is a strict logical subset.
    if not trial.more_specific({**r,'line':-1},updated):return False, None
    preds=None if trials else list(baseline);examples=[]; gain=reg=lost=bad=reduced=worse=improved=other=0
    new_exact=set();new_applied=set();before_words=set();after_words=set();evidence=[]
    exact_sites=reassigned_sites=0; new_mapping_words=set()
    if trials:
        # Also retain old sites: a changed specificity can change the winner.
        affected=sorted(set(trials.matches(line)) | {j for j,_ in new_matches})
    for j in affected:
        if cancelled and cancelled():raise InterruptedError('Analysis cancelled.')
        word,gold,_=entries[j];old=baseline[j];d0=distances[j]
        p=trial.transcribe(word)
        if trials:
            update(after,old,gold,-1)
            update(after,p,gold,1)
        else:
            preds[j]=p
        d1=phoneme_distance(p['phonemes'],gold) if p['status']=='OK' else None
        a,b=d0==0,d1==0
        gain+=int(b and not a);reg+=int(a and not b)
        lost+=int(d0 is not None and d1 is None);bad+=int(d0 is None and d1 is not None and not b)
        delta=d0-d1 if d0 is not None and d1 is not None else 0
        reduced+=delta;worse+=int(delta<0);improved+=int(delta>0)
        changed=old['status']!=p['status'] or old['phonemes']!=p['phonemes']
        # Do not hide changed unresolved states or equally wrong outputs.
        other+=int(changed and not b and not (delta>0))
        if trials and trials.eligible_only and (reg or lost or bad or worse or other):
            return True, {'safe':False,'reassignment_only':False}
        if changed:examples.append({'word':word,'gold':' '.join(gold),'before':' '.join(old['phonemes']) if d0 is not None else old['status'],'after':' '.join(p['phonemes']) if d1 is not None else p['status'],'errors_before':d0,'errors_after':d1})
        if occurrences(old,line):before_words.add(word)
        applied=occurrences(p,line)
        if applied:after_words.add(word)
        new_positions={pos for pos in applied if (j,pos) in new_matches}
        if new_positions:
            new_applied.add(word)
            if b:
                new_exact.add(word);evidence.append({'word':word,'gold':' '.join(gold)})
                old_positions={t['position'] for t in old['trace'] if t['input']==r['input'] and t['output']==r['output']}
                exact_sites+=len(new_positions)
                reassigned_sites+=len(new_positions & old_positions)
                if new_positions-old_positions:new_mapping_words.add(word)
    # Actual new, correct applications are required, not merely new matches.
    # A neutral candidate must leave every prediction identical.
    safe=bool(new_exact) and not (reg or lost or bad or worse or other) and (gain>0 or reduced>0 or not examples)
    # A neutral replacement that only moves the identical mapping between
    # rules has no demonstrated benefit beyond reassignment on this GOLD.
    reassignment_only=safe and not examples and exact_sites==reassigned_sites
    safe=safe and not reassignment_only
    candidate={'line':line,'kind':'generalization','original':content,'replacement':replacement,
               'gain':gain,'regressions':reg,'lost_covered':lost,'new_incorrect':bad,'phoneme_errors_reduced':reduced,
               'phoneme_worsened_words':worse,'phoneme_improved_words':improved,'other_changed_words':other,
               'safe':safe,'after':after if trials else counts(preds),'support_words':len(new_exact),'examples':examples,
               'new_context_words':len({entries[j][0] for j,_ in new_matches}), 'old_context_words':old_match_words,
               'new_applied_words':len(new_applied),'new_exact_words':len(new_exact),'applied_before':len(before_words),'applied_after':len(after_words),
               'exact_application_sites':exact_sites,'reassigned_application_sites':reassigned_sites,
               'new_mapping_words':len(new_mapping_words),'reassignment_only':reassignment_only,
               'removed_context_units':removed,'new_exact_examples':list({x['word']:x for x in evidence}.values()),'neutral':not examples}
    return True, candidate


def generalize(engine, entries, source, compile_source, *, max_candidates=500,
               mode='standard', objective='exact', on_progress=None, cancelled=None, on_performance=None, eligible_only=False):
    from G2P_Engine import _match_plan, _matches_plans, _resolved_side
    def sites(rule, positions):
        left,right=(_match_plan(_resolved_side(side,rule[side],engine.categories))
                    for side in ('left','right'))
        size=len(rule['input'])
        return {(j,pos) for j,pos in positions
                if _matches_plans(entries[j][0],pos,pos+size,left,right)}
    def positions(spelling):
        for j,(word,_,_) in enumerate(entries):
            if word in engine.lexicon:continue
            pos=word.find(spelling)
            while pos>=0:
                yield j,pos
                pos=word.find(spelling,pos+1)
    def progress(phase, done=0, total=0):
        if cancelled and cancelled(): raise InterruptedError('Analysis cancelled.')
        if on_progress: on_progress(phase,done,total)
    def counts(preds):
        return {'total':len(entries),'correct':sum(p['status']=='OK' and p['phonemes']==g for p,(_,g,_) in zip(preds,entries)),
                'complete':sum(p['status']=='OK' for p in preds),'conflicts':sum(p['status']=='CONFLICT' for p in preds),
                'uncovered':sum(p['status']=='UNCOVERED' for p in preds)}
    def occurrences(p,line):
        return {t['position'] for t in p['trace'] if t['line']==line} if p['status']=='OK' else set()
    progress('preparing')
    baseline=[]
    for w,_,_ in entries:
        if cancelled and cancelled(): raise InterruptedError('Analysis cancelled.')
        baseline.append(engine.transcribe(w))
    distances=[phoneme_distance(p['phonemes'],g) if p['status']=='OK' else None for p,(_,g,_) in zip(baseline,entries)]
    used={t['line'] for p in baseline if p['status']=='OK' for t in p['trace']}
    lines=source.splitlines(keepends=True)
    # Cache positions per input; include non-OK words, never lexical overrides.
    locations={}
    options=[]; targeted=0
    for r in engine.mapping_rules:
        progress('generating')
        line=r['line']; spelling=r['input']
        if line not in used or not (r['left'] or r['right']):continue
        targeted+=1
        if spelling not in locations:
            locations[spelling]=list(positions(spelling))
        locs=locations[spelling]
        old_matches=sites(r,locs)
        outside=set(locs)-old_matches
        if not outside:continue
        raw=lines[line-1].rstrip('\r\n'); head=raw.split('#',1)[0].split('/',1)[0].strip()
        # Enumerate removals in the parsed context, then score new attested
        # contexts without recompiling a whole project for every hypothesis.
        left_atoms=r['left']; right_atoms=r['right']
        def pieces(atoms):
            return [dict(a,value=c) if a['type']=='literal' else a for a in atoms for c in (a['value'] if a['type']=='literal' else [a['value']])]
        L,R=pieces(left_atoms),pieces(right_atoms)
        left=side_variants(left_atoms,'left');right=side_variants(right_atoms,'right')
        for ls,ln in left:
            for rs,rn in right:
                if not (ln or rn):continue
                broadened={**r,'left':L[ln:],'right':R[:len(R)-rn]}
                new_matches=sites(broadened,outside)
                if not new_matches:continue
                new=head+(' / '+(' '.join(x for x in (ls,'_',rs) if x)) if ls or rs else '')
                options.append((line,new,ln+rn,r,new_matches,len({entries[j][0] for j,_ in old_matches})))
    # Favor wider evidence, then simpler contexts. Candidates are independent.
    options.sort(key=lambda x:(-len({entries[j][0] for j,_ in x[4]}),-x[2],len(x[1]),x[0],x[1]))
    chosen=options[:max_candidates]; candidates=[]; tested=validated=reassignment_only_count=other_measured=0;found=False
    tasks=[(*item,sorted({j for j,_ in locations[item[3]['input']]})) for item in chosen]
    from sweetg2p.refinement_parallel import candidate_scores
    with candidate_scores('generalization',engine,source,(entries,baseline,distances),tasks,
                          compile_source,score_generalization,mode,progress,cancelled,on_performance,eligible_only) as rows:
        for valid,candidate in rows:
            tested+=1;validated+=int(valid)
            if candidate is None:continue
            safe=candidate['safe']
            reassignment_only_count+=int(candidate['reassignment_only'])
            if not safe:
                other_measured+=1
                if eligible_only:continue
            if mode=='quick':
                if safe:candidates.append(candidate);found=True;break
            else:candidates.append(candidate)
    candidates.sort(key=lambda c:(not c['safe'],-c['new_exact_words'],-c['removed_context_units'],-c['gain'],-c['phoneme_errors_reduced'],c['line'],c['replacement']))
    progress('completed',tested,tested)
    return {'refinement_version':1,'strategy':'generalization','baseline':counts(baseline),'baseline_errors':sum(d for d in distances if d is not None),
            'map_rules':len(engine.mapping_rules),'targeted_rules':targeted,'generated':len(options),'tested':tested,'validated':validated,'mode':mode,'objective':objective,
            'reassignment_only_count':reassignment_only_count,'search_budget':max_candidates,'scheduled_candidates':len(chosen),'stop_reason':'first_safe_improvement' if found else 'budget_exhausted' if len(options)>len(chosen) else 'search_exhausted',
            'candidates':candidates,**({'other_measured_proposals':other_measured} if eligible_only else {}),'note':'Strict context relaxation with new exact trace evidence. Independent replacements, not additive. No MAP rules added or removed. GOLD evidence is not a guarantee of generalization.'}
