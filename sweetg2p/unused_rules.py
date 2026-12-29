"""Find unused or trace-applied MAP instructions and verify a jointly neutral deactivation block.

Never infer redundancy from trace counts alone. Preserve status and phoneme
sequence (including partial output) for every saved GOLD entry.
"""
from G2P_Engine import context_matches


def analyze_unused(engine, entries, source, compile_source, *, max_trials=40,
                   on_progress=None, cancelled=None, applied_only=False, start_rank=1):
    def progress(phase, done=0, total=0):
        if cancelled and cancelled():
            raise InterruptedError('Analysis cancelled.')
        if on_progress:
            on_progress(phase, done, total)

    def signature(pred):
        return pred['status'], tuple(pred['phonemes'])

    lines=source.splitlines(keepends=True)
    baseline=[]; used=set(); trace_counts={}; trace_words={}
    for word, _, _ in entries:
        progress('preparing')
        pred=engine.transcribe(word)
        baseline.append(signature(pred))
        for t in pred['trace']:
            line=t['line']; used.add(line)
            trace_counts[line]=trace_counts.get(line,0)+1
            trace_words.setdefault(line,set()).add(word)
    candidates=[]
    words=sorted({w for w,_,_ in entries})
    for rule in engine.mapping_rules:
        if (rule['line'] in used) != applied_only:
            continue
        progress('generating')
        spelling=rule['input']; matching=0; containing=0
        for word in words:
            if spelling not in word: continue
            containing+=1
            if any(context_matches(word,pos,pos+len(spelling),rule,engine.categories)
                   for pos in range(len(word)) if word.startswith(spelling,pos)):
                matching+=1
        candidates.append({'line':rule['line'],'original':lines[rule['line']-1].rstrip('\r\n'),
                           'input_words':containing,'context_words':matching,'status':'untested',
                           'trace_applications':trace_counts.get(rule['line'],0),
                           'trace_words':len(trace_words.get(rule['line'],()))})
    # For unused rules, first try a single batch and split failing groups.
    # For applied rules, test individually in ascending trace support. Keep
    # only jointly verified subsets. All trial states include earlier accepted
    # deactivations, so individually neutral alternatives cannot silently interact.
    accepted=set(); trials=0
    marker='# REDUNDANT ON GOLD: ' if applied_only else '# UNUSED ON GOLD: '
    def proposed(numbers):
        return ''.join(marker+line if i in numbers else line
                       for i,line in enumerate(lines,1))

    def verify(group):
        nonlocal trials
        if not group or trials>=max_trials:return
        progress('testing',trials,max_trials)
        trials+=1
        union=accepted|{c['line'] for c in group}
        trial=compile_source(proposed(union))
        changed=[]
        if trial is not None:
            for (word,_,_), before in zip(entries,baseline):
                if cancelled and cancelled(): raise InterruptedError('Analysis cancelled.')
                after=signature(trial.transcribe(word))
                if before!=after:
                    changed.append({'word':word,'before':before[0]+' · '+' '.join(before[1]),
                                    'after':after[0]+' · '+' '.join(after[1])})
                    if len(changed)>=5:break
        if trial is not None and not changed:
            accepted.update(c['line'] for c in group)
            for c in group:c['status']='verified'
        elif len(group)==1:
            group[0].update(status='retained',examples=changed,
                            reason='Compilation failed' if trial is None else 'Prediction changed')
        else:
            mid=len(group)//2
            verify(group[:mid]);verify(group[mid:])
    if applied_only:
        candidates.sort(key=lambda c:(c['trace_words'],c['trace_applications'],c['line']))
        for rank,c in enumerate(candidates,1):
            c['rank']=rank
            if rank>=start_rank and trials<max_trials:
                verify([c])
    else:
        verify(candidates)
    # Independently audit the final source, even when a previous batch passed.
    text=proposed(accepted) if accepted else None
    if text is not None:
        progress('ranking',0,len(entries))
        trial=compile_source(text)
        if trial is None:raise RuntimeError('Final deactivation block did not compile.')
        for (word,_,_), before in zip(entries,baseline):
            if cancelled and cancelled():raise InterruptedError('Analysis cancelled.')
            if signature(trial.transcribe(word))!=before:raise RuntimeError('Final deactivation block changed GOLD.')
    progress('completed',trials,trials)
    return {**({'redundancy_version':1} if applied_only else {'unused_version':1}),'total_words':len(entries),'mapping_rules':len(engine.mapping_rules),
            'applied':len(used),'constraints':len(engine.rules)-len(engine.mapping_rules),
            'unused':len(engine.mapping_rules)-len(used) if applied_only else len(candidates),'verified':len(accepted),'retained':sum(c['status']=='retained' for c in candidates),
            'untested':sum(c['status']=='untested' for c in candidates),'trials':trials,'max_trials':max_trials,
            'candidates':candidates,'proposed_source':text,
            'note':'Verified only on saved GOLD. FORBID instructions are excluded. Deactivation can affect unseen words or diagnostics.',
            **({'start_rank':start_rank,'next_rank':start_rank+trials if start_rank+trials<=len(candidates) else None} if applied_only else {})}
