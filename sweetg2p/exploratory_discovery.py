"""Read-only, bounded exploration of one deliberately non-safe new MAP.

Each alternative is independently audited on all saved GOLD. It is not a
batch, and the optional continuation probe is not part of the copied rule.
All per-entry safety checks use the same policy as Safe Discovery.
"""
from sweetg2p.rule_discovery import (discover, _hybrid_metrics, adverse_flags,
    candidate_risk_lower_bound, RDA_ADVERSE_CATEGORIES, RDA_SAFETY_POLICY_VERSION, complete_gold_counts)
from sweetg2p.candidate_reuse import CandidateReuse

MAX_AUDITS = 24
MAX_ALTERNATIVES = 3
PROBE_BUDGET = 130
PROBE_AUDIT_LIMIT = 12


def _impact(entries, old, new, counts, paired):
    changes={key:0 for key in RDA_ADVERSE_CATEGORIES}
    good={'new_exact':0,'new_coverage':0,'phoneme_improved':0}
    risks=[]; benefits=[]; beneficial_words=0
    for (word,gold,_),a,b in zip(entries,old,new):
        flags=adverse_flags(a[0],a[1],a[2],b[0],b[1],b[2])
        for flag in flags:changes[flag]+=1
        positive=[]
        if not a[1] and b[1]:positive.append('new_exact')
        if a[0]!='OK' and b[0]=='OK':positive.append('new_coverage')
        if a[2] is not None and b[2] is not None and b[2]<a[2]:positive.append('phoneme_improved')
        for flag in positive:good[flag]+=1
        if not flags and not positive:continue
        row={'word':word,'gold':' '.join(gold),'before':' '.join(a[3]) if a[0]=='OK' else a[0],
             'after':' '.join(b[3]) if b[0]=='OK' else b[0],
             'errors_before':a[2],'errors_after':b[2],'risks':flags,'benefits':positive}
        if flags:risks.append(row)
        if positive:
            beneficial_words+=1
            if len(benefits)<30:benefits.append(row)
    return {'baseline':complete_gold_counts(entries,old,counts),'final':complete_gold_counts(entries,new,counts),'paired':paired(old,new),**changes,**good,
            'adverse_words':len(risks),'risk_examples':risks[:30],
            'beneficial_words':beneficial_words,'benefit_examples':benefits}


def discover_exploratory(engine, entries, source, compile_source, *, search,
                         parse_instruction=None, on_progress=None, cancelled=None, parallel=None, reuse=None):
    """Enumerate risky single MAPs, audit at most 24, probe at most 3 branches."""
    def check():
        if cancelled and cancelled():raise InterruptedError('Exploratory Discovery cancelled.')
    def progress(phase,done=0,total=0):
        check()
        if on_progress:on_progress(phase,done,total)
    predictions, counts, transition, paired = _hybrid_metrics(entries,check)
    progress('explore_preparing')
    initial=predictions(engine)
    source=source.rstrip()+'\n'
    risk_budget=search['max_risk_words']
    passes=[]; candidates={}; generated=tested=probe_generated=probe_tested=audited=0
    proposals=[]
    if counts(initial)['correct']!=len(entries):
        for mode in ('standard','extended','phoneme'):
            def single_progress(phase,done,total):
                progress(f'explore:search:{mode}:{"ranking" if phase=="completed" else phase}',done,total)
            report=discover(engine,entries,source,lambda rule:compile_source(source+rule+'\n'),
                            search=None if mode=='standard' and search['max_candidates'] is not None else {**search,'mode':mode},
                            parse_instruction=parse_instruction,on_progress=single_progress,cancelled=cancelled,
                            parallel=parallel,reuse=reuse)
            generated+=report['generated'];tested+=report['tested']
            passes.append({'mode':mode,'generated':report['generated'],'tested':report['tested']})
            for c in report['candidates']:
                # The maximum overlapping count is a necessary lower bound;
                # only the full audit can establish the exact unique-entry risk.
                lower=candidate_risk_lower_bound(c)
                if not 0<lower<=risk_budget:continue
                if not (c['gain'] or c['newly_covered'] or c['phoneme_improved_words']):continue
                if c['rule'] not in candidates or c['support_words']>candidates[c['rule']]['support_words']:
                    candidates[c['rule']]={**c,'mode':mode,'risk_lower':lower}
        ordered=sorted(candidates.values(),key=lambda c:(c['risk_lower'],-c['net_gain'],
                    -c['newly_covered'],-c['phoneme_errors_reduced'],-c['support_words'],len(c['rule']),c['rule']))
        # Diversify contexts/mappings before spending the whole-GOLD audit budget.
        groups={}
        for c in ordered:groups.setdefault(c['rule'].split(' / ',1)[0],[]).append(c)
        shortlist=[]
        for depth in range(max(map(len,groups.values()),default=0)):
            for group in groups.values():
                if depth<len(group):shortlist.append(group[depth])
                if len(shortlist)>=MAX_AUDITS:break
            if len(shortlist)>=MAX_AUDITS:break
        valid=[]
        for c in shortlist:
            progress('explore_auditing',audited,len(shortlist));audited+=1
            rule=c['rule'];branch_source=source+rule+'\n';branch=compile_source(branch_source)
            if branch is None or len(branch.mapping_rules)!=len(engine.mapping_rules)+1:continue
            rows=predictions(branch)
            if transition(initial,rows) is not None:continue  # never disguise a Safe candidate as exploratory
            impact=_impact(entries,initial,rows,counts,paired)
            if not 0<impact['adverse_words']<=risk_budget:continue
            if not (impact['new_exact'] or impact['new_coverage'] or impact['phoneme_improved']):continue
            valid.append((c,impact,branch,branch_source,rows))
        valid.sort(key=lambda v:(v[1]['adverse_words'],
                                  -(v[1]['final']['correct']-v[1]['baseline']['correct']),
                                  -v[1]['new_coverage'],-(v[1]['paired']['errors_before']-v[1]['paired']['errors_after']),
                                  -v[0]['support_words'],len(v[0]['rule']),v[0]['rule']))
        # Display alternatives, not successive steps; avoid repeatedly presenting the same mapping.
        picked=[];seen=set();seen_effects=set()
        for row in valid:
            mapping=row[0]['rule'].split(' / ',1)[0]
            effect=tuple(row[4])
            if mapping in seen or effect in seen_effects:continue
            seen.add(mapping);seen_effects.add(effect);picked.append(row)
            if len(picked)==MAX_ALTERNATIVES:break
        verification_rows={}
        for index,(c,impact,branch,branch_source,rows) in enumerate(picked,1):
            # Search for a seed-dependent safe continuation rather than stopping
            # at the first ordinary Safe candidate. Verify at most 12 distinct
            # follow-up hypotheses on both the branch and the original source.
            progress(f'explore:probe:{index}:{len(picked)}:preparing')
            def probe_progress(phase,done,total):
                progress(f'explore:probe:{index}:{len(picked)}:{"ranking" if phase=="completed" else phase}',done,total)
            private=CandidateReuse() if reuse is not None else None
            if private:private.start()
            p_generated=p_tested=attempted=0
            seen_follow=set();fallback=None;dependent=None
            for method in ('standard','extended','phoneme'):
                continuation=discover(branch,entries,branch_source,lambda rule:compile_source(branch_source+rule+'\n'),
                    search=None if method=='standard' else {**search,'mode':method,'max_candidates':PROBE_BUDGET},
                    parse_instruction=parse_instruction,on_progress=probe_progress,cancelled=cancelled,
                    parallel=parallel,reuse=private)
                p_generated+=continuation['generated'];p_tested+=continuation['tested']
                safe=[candidate for candidate in continuation['candidates']
                      if not candidate_risk_lower_bound(candidate)
                      and (candidate['gain']>0 or method=='phoneme' and candidate['phoneme_errors_reduced']>0)]
                safe.sort(key=lambda candidate:(-candidate['gain'],-candidate['phoneme_errors_reduced'],
                          -candidate['support_words'],len(candidate['rule']),candidate['rule']))
                for candidate in safe:
                    follow=candidate['rule']
                    if follow in seen_follow:continue
                    if attempted>=PROBE_AUDIT_LIMIT:break
                    seen_follow.add(follow);attempted+=1
                    probe_progress('verifying',attempted,PROBE_AUDIT_LIMIT)
                    final_engine=compile_source(branch_source+follow+'\n')
                    if final_engine is None:continue
                    final=predictions(final_engine)
                    result=transition(rows,final)
                    if result is None or not (result[0]>0 or method=='phoneme' and result[1]>0):continue
                    original_trial=compile_source(source+follow+'\n')
                    direct=transition(initial,predictions(original_trial)) if original_trial is not None else None
                    directly_safe=direct is not None and (direct[0]>0 or direct[1]>0)
                    measured={'outcome':'also_safe_without_seed' if directly_safe else 'seed_dependent',
                              'rule':follow,'mode':method,'gain':result[0],'phoneme_errors_reduced':result[1],
                              'recovered_regressions':sum(a[1] and not b[1] and c[1] for a,b,c in zip(initial,rows,final)),
                              'additional_original_errors_fixed':sum(not a[1] and not b[1] and c[1] for a,b,c in zip(initial,rows,final)),
                              'combined':_impact(entries,initial,final,counts,paired)}
                    if not directly_safe:dependent=measured;break
                    if fallback is None:fallback=measured
                if dependent or attempted>=PROBE_AUDIT_LIMIT:break
            probe_generated+=p_generated;probe_tested+=p_tested
            probe={'outcome':'not_found','tested':p_tested,'generated':p_generated,
                   'budget_per_pass':PROBE_BUDGET,'audited':attempted,'audit_limit':PROBE_AUDIT_LIMIT}
            if dependent or fallback:probe.update(dependent or fallback)
            verification_rows[c['rule']]=rows
            proposals.append({'rule':c['rule'],'mode':c['mode'],'support_words':c['support_words'],
                              'impact':impact,'probe':probe})
        # Final whole-GOLD check of every independent rule that may be copied.
        for index,p in enumerate(proposals):
            progress('explore_final',index,len(proposals))
            verified=compile_source(source+p['rule']+'\n')
            if verified is None or predictions(verified)!=verification_rows[p['rule']]:
                raise RuntimeError('Exploratory seed failed final GOLD verification.')
        progress('explore_final',len(proposals),len(proposals))
        proposals.sort(key=lambda p:({'seed_dependent':0,'also_safe_without_seed':1,'not_found':2}[p['probe']['outcome']],
                                      p['impact']['adverse_words'],-p['impact']['final']['correct'],p['rule']))
    progress('explore_finished')
    return {'exploratory_discovery_version':1,'safety_policy_version':RDA_SAFETY_POLICY_VERSION,'search':search,'baseline':complete_gold_counts(entries,initial,counts),
            'map_rules_before':len(engine.mapping_rules),
            'proposals':proposals,'generated':generated,'tested':tested,'passes':passes,
            'eligible_hypotheses':len(candidates),'audited':audited,'audit_limit':MAX_AUDITS,
            'probe_generated':probe_generated,'probe_tested':probe_tested,'probe_budget':PROBE_BUDGET,
            'risk_budget':risk_budget,'max_alternatives':MAX_ALTERNATIVES,
            'stop_reason':'all_exact' if counts(initial)['correct']==len(entries) else 'completed',
            'note':'Independent, intentionally non-safe MAP additions. The bounded continuation probe searches for one safe single addition using the same whole-GOLD safety criteria; it is not copied. No guarantee that a follow-up exists or that GOLD gains generalize. No project files changed.'}
