"""Experimental EM configuration search; never writes model or project files.

The training routines are the official EM engine. The predictive evaluation
normalizes its weighted segmentation model over all possible outputs for the
same spelling (including output length). Each grapheme arc consumes >=1 char.
"""
from __future__ import annotations

import hashlib
import math
import multiprocessing as mp
import os
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path

from sweetg2p.em_assistant import CORE, SEEDS, analyze

from sweetg2p.paths import prepare_engine_imports
prepare_engine_imports()
import EM_Trainer as engine

VERSION = 1
BACKOFF = 0.001
CONVERGENCE = 0.001
PATIENCE = 3
INPUT_KEYS = ('project_cfg', 'corpus', 'graphemes', 'phonemes', 'em_cfg')
_worker_data = None
_worker_cancel = None


def fingerprints(workspace):
    return {key: hashlib.sha256(workspace.locate(key).read_bytes()).hexdigest()
            for key in INPUT_KEYS}


def partition(examples, proportion, seed):
    # Official trainer rejects duplicate normalized spellings; group anyway.
    groups = defaultdict(list)
    for example in examples:
        groups[example.palabra].append(example)
    keys = sorted(groups)
    if len(keys) < 5:
        raise ValueError('At least five distinct GOLD spellings are needed for internal validation.')
    random.Random(seed).shuffle(keys)
    count = max(1, min(len(keys)-1, round(len(keys)*proportion/100)))
    held = set(keys[:count])
    return ([e for k in sorted(groups) if k not in held for e in groups[k]],
            [e for k in sorted(groups) if k in held for e in groups[k]])


def feasible(example, ops, forbidden):
    n, m = len(example.palabra), len(example.fonemas)
    reachable = [set() for _ in range(n+1)]
    reachable[0].add(0)
    for i in range(n):
        for j in reachable[i]:
            for a,b in ops:
                if i+a <= n and j+b <= m and (example.palabra[i:i+a], example.fonemas[j:j+b]) not in forbidden:
                    reachable[i+a].add(j+b)
    return m in reachable[n]


def proposed_settings(em, train, forbidden, validated, budget):
    current = tuple(sorted(em['ALLOWED_OPERATIONS']))
    required = {(len(x),len(y)) for x,y in forbidden | validated}
    records = {e.palabra:e.fonemas for e in train}
    suggestions = analyze(records, list(current), em['OPERATION_FACTORS'], em['INITIAL_OPERATION_WEIGHTS'])
    extra = [(r['graphemes'], r['phonemes']) for r in suggestions['operations'] if r['recommended']]
    core = set(CORE) | required
    sets = []
    def add(values):
        key = tuple(sorted(set(values)|required))
        if key and key not in sets:
            sets.append(key)
    add(current)
    add(core)
    add(core | set(extra))
    for op in extra:
        add(core | {op})
    for op in sorted(set(current)-required, key=lambda x:(-sum(x),x)):
        add(set(current)-{op})
    for op in extra:
        add(set(current)|{op})
    # Single operation changes and regularization/initialization variations.
    # All existing factors remain fixed; newly enabled ones use documented seeds.
    result = []
    profiles=[('current',em['SMOOTHING']),('seed',em['SMOOTHING']),
              ('current',0.001),('current',0.1),('local',0.01),
              ('uniform',0.01),('seed',0.1),('seed',0.001)]
    # Diagonal traversal explores operation sets AND hyperparameters even
    # at a small budget (not all operation sets first).
    pairs=sorted(((i,j) for i in range(len(sets)) for j in range(len(profiles))),
                 key=lambda ij:(ij[0]+ij[1],ij[1],ij[0]))
    for i,j in pairs:
        ops=sets[i]
        profile,smooth=profiles[j]
        weights = {}
        factors = {}
        for op in ops:
            factor, seed = SEEDS.get(op,(0.1,0.1))
            factors[op] = em['OPERATION_FACTORS'].get(op, factor)
            weights[op] = (em['INITIAL_OPERATION_WEIGHTS'].get(op,seed) if profile=='current' else
                           seed if profile=='seed' else 1.0 if profile=='uniform' else
                           1.0 if op==(1,1) else seed*0.5)
        row = {'ops':ops, 'factors':factors, 'weights':weights, 'smoothing':smooth}
        if any(all(x[k]==row[k] for k in row) for x in result):
            continue
        row.update(id=len(result)+1, reference=not result, profile=profile)
        result.append(row)
        if len(result)>=budget:
            return result
    return result


def logadd(a,b):
    if a == -math.inf: return b
    if b == -math.inf: return a
    hi,lo = max(a,b),min(a,b)
    return hi+math.log1p(math.exp(lo-hi))


def predictive_log_probability(example, by_input, phoneme_count):
    """log P(y|x) for a trained model, and whether y has a learned path.
    by_input maps input strings to (log total arc mass, output->log mass, lengths);
    denominator = sum of mass of ALL paths, irrespective of output.
    A geometric length / uniform phoneme distribution gives a normalized
    common backoff, without estimating anything from validation.
    """
    word, phones = example.palabra, example.fonemas
    n,m = len(word),len(phones)
    z = [-math.inf]*(n+1)
    z[0]=0.0
    alpha = [[-math.inf]*(m+1) for _ in range(n+1)]
    alpha[0][0]=0.0
    for i in range(n):
        for a in range(1,n-i+1):
            outs=by_input.get(word[i:i+a])
            if not outs: continue
            total, output_masses, lengths = outs
            z[i+a]=logadd(z[i+a],z[i]+total)
            for b in lengths:
                for j in range(m-b+1):
                    if alpha[i][j]!=-math.inf:
                        mass=output_masses.get(phones[j:j+b])
                        if mass is not None:
                            alpha[i+a][j+b]=logadd(alpha[i+a][j+b],alpha[i][j]+mass)
    backoff=-(m+1)*math.log(2)-m*math.log(phoneme_count)
    # When x has no model paths at all, use the entire backoff distribution.
    if z[n]==-math.inf:
        return backoff,False
    supported=alpha[n][m]!=-math.inf
    model=min(0.0,alpha[n][m]-z[n]) if supported else -math.inf
    return logadd(math.log1p(-BACKOFF)+model,math.log(BACKOFF)+backoff),supported


def _init_worker(data, cancel):
    global _worker_data,_worker_cancel
    _worker_data=data
    _worker_cancel=cancel


def _check_cancel():
    if _worker_cancel is not None and (_worker_cancel() if callable(_worker_cancel) else _worker_cancel.is_set()):
        raise InterruptedError('Analysis cancelled.')


def _fit(task):
    config, previous, limit = task
    train, valid, phoneme_count, forbidden, validated, strength = _worker_data
    _check_cancel()
    start = __import__('time').perf_counter()
    # Rebuild deterministic graphs on a worker, but resume parameter vector
    # and sufficient statistics exactly, without repeating EM iterations.
    graphs, inventory, _ = engine.construir_grafos(train,config['factors'],forbidden,config['ops'])
    _check_cancel()
    initial, by_input = engine.inicializar(inventory,config['weights'])
    bonuses=[strength if key in validated else 0.0 for key in inventory]
    if previous is None:
        p=initial
        counts,z,_=engine.e_step(graphs,p,len(p))
        iteration,delta,tv,quiet=0,0.0,0.0,0
        history=[]
        seconds=0
    else:
        p,counts,z,iteration,delta,tv,quiet,history,seconds=previous
        if len(p)!=len(inventory):
            raise RuntimeError('Experimental graph inventory changed between stages.')
    while iteration<limit and quiet<PATIENCE:
        _check_cancel()
        new=engine.m_step(counts,by_input,config['smoothing'],bonuses)
        delta=max(abs(a-b) for a,b in zip(p,new))
        tv=sum(sum(abs(p[k]-new[k]) for k in ids)*0.5 for ids in by_input.values())/len(by_input)
        p=new
        counts,z,_=engine.e_step(graphs,p,len(p))
        iteration+=1
        quiet=quiet+1 if delta<=CONVERGENCE else 0
        history.append([iteration,z,delta,tv])
    _check_cancel()
    mapped=defaultdict(dict)
    for (word,out),prob in zip(inventory,p):
        if prob>0:
            mapped[word][out]=math.log(prob)+math.log(config['factors'][(len(word),len(out))])
    def total_log_mass(masses):
        peak=max(masses.values())
        return peak+math.log(sum(math.exp(v-peak) for v in masses.values()))
    mapped={word:(total_log_mass(masses),masses,tuple(sorted({len(o) for o in masses})))
            for word,masses in mapped.items()}
    scores=[]
    supported=0
    for example in valid:
        _check_cancel()
        score,ok=predictive_log_probability(example,mapped,phoneme_count)
        scores.append(score)
        supported+=int(ok)
    seconds+=__import__('time').perf_counter()-start
    mean=sum(scores)/len(scores)
    se=math.sqrt(sum((v-mean)**2 for v in scores)/(len(scores)-1)/len(scores)) if len(scores)>1 else None
    summary={'iterations':iteration,'converged':quiet>=PATIENCE,'max_change':delta,'mean_tv':tv,
             'validation_log_probability':mean,'validation_se':se,'supported':supported,
             'mapping_count':len(inventory),'train_log_z':z,'model_seconds':round(seconds,3), '_scores':scores}
    return summary,(p,counts,z,iteration,delta,tv,quiet,history,seconds)


def _rank(row):
    return (-row['supported'],-row['validation_log_probability'],len(row['operations']),row['mapping_count'],row['id'])


def _summary(config):
    return {'id':config['id'],'reference':config['reference'],'profile':config['profile'],
            'operations':[{'graphemes':a,'phonemes':b,'factor':config['factors'][(a,b)],
                           'weight':config['weights'][(a,b)]} for a,b in config['ops']],
            'smoothing':config['smoothing']}


def run(workspace, options, progress, cancelled):
    with workspace.lock:
        signature=fingerprints(workspace)
        _,project,paths,em,graphemes,phonemes,forbidden,validated,_=engine.load_settings(workspace.project_file)
        examples=engine.cargar_corpus(paths['TRAINING_CORPUS_FILE'])
        engine.check_training_corpus(examples,graphemes,phonemes)
        if signature!=fingerprints(workspace):
            raise ValueError('Saved inputs changed while being read.')
    train,valid=partition(examples,options['validation_percent'],options['seed'])
    budget=options['configurations'] or (12 if len(examples)>=1000 else 24)
    configs=proposed_settings(em,train,forbidden,validated,budget)
    progress('structural',0,len(configs))
    cache={}
    rows={}
    active=[]
    for n,c in enumerate(configs,1):
        if cancelled(): raise InterruptedError()
        row=_summary(c)
        rows[c['id']]=row
        if c['ops'] not in cache:
            failed=[]
            for e in examples:
                if cancelled(): raise InterruptedError()
                if not feasible(e,c['ops'],forbidden):
                    failed.append(e.palabra)
            cache[c['ops']]=failed
        failed=cache[c['ops']]
        row.update(alignable=len(examples)-len(failed),infeasible_examples=failed[:5],
                   stage='infeasible' if failed else 'pending')
        if not failed:active.append(c)
        progress('structural',n,len(configs))
    data=(train,valid,len(phonemes),forbidden,validated,em['VALIDATION_STRENGTH'])
    workers=min(len(active) or 1,options['workers'] or (2 if len(train)>10000 else 4),engine.available_cpu_count(),8)
    # Conservative approximate peak memory budget: Python graph objects and
    # temporary arcs are rebuilt once per active process. Use at most half of
    # detectable RAM / cgroup limit, with one worker as minimum.
    try:
        memory=os.sysconf('SC_PAGE_SIZE')*os.sysconf('SC_PHYS_PAGES')
        limit=Path('/sys/fs/cgroup/memory.max').read_text().strip()
        if limit!='max':memory=min(memory,int(limit))
    except (OSError,ValueError,AttributeError):
        memory=2*1024**3
    estimate=max(64*1024**2,sum((len(e.palabra)+1)*(len(e.fonemas)+1) for e in train)
                 *max((len(c['ops']) for c in active),default=1)*192)
    workers=min(workers,max(1,memory//2//estimate))
    states={}
    score_vectors={}
    maximum=options['max_iterations']
    ctx=mp.get_context('spawn')
    stop=ctx.Event()
    pool=None
    try:
        if active and workers>1:
            pool=ProcessPoolExecutor(max_workers=workers,mp_context=ctx,initializer=_init_worker,initargs=(data,stop))
        else:
            _init_worker(data,cancelled)
        for phase,limit in [('screening',min(5,maximum)),('refinement',min(15,maximum)),('convergence',maximum)]:
            progress(phase,0,len(active))
            if not active: continue
            def accept(c,result):
                metrics,resume=result
                score_vectors[c['id']]=metrics.pop('_scores')
                rows[c['id']].update(metrics,stage=phase)
                states[c['id']]=resume
            if pool:
                finished=0
                queue={}
                for c in active:
                    old=states.get(c['id'])
                    if old and (old[3]>=limit or old[6]>=PATIENCE):
                        rows[c['id']]['stage']=phase
                        finished+=1
                        progress(phase,finished,len(active))
                    else:
                        queue[pool.submit(_fit,(c,old,limit))]=c
                while queue:
                    if cancelled(): stop.set();raise InterruptedError()
                    done,_=wait(queue,timeout=.2,return_when=FIRST_COMPLETED)
                    for future in done:
                        c=queue.pop(future)
                        accept(c,future.result())
                        finished+=1
                        progress(phase,finished,len(active))
            else:
                for k,c in enumerate(active,1):
                    if cancelled():stop.set();raise InterruptedError()
                    old=states.get(c['id'])
                    if old and (old[3]>=limit or old[6]>=PATIENCE):
                        rows[c['id']]['stage']=phase
                    else:
                        accept(c,_fit((c,old,limit)))
                    progress(phase,k,len(active))
            if phase!='convergence':
                keep=max(2,math.ceil(len(active)/2))
                ranked=sorted(active,key=lambda c:_rank(rows[c['id']]))
                survivors=ranked[:keep]
                reference=next((c for c in ranked if c['reference']),None)
                if reference and reference not in survivors:survivors.append(reference)
                for c in active:
                    if c not in survivors:
                        states.pop(c['id'],None)
                        score_vectors.pop(c['id'],None)
                        rows[c['id']]['stage']='screened out'
                active=survivors
    finally:
        stop.set()
        if pool:pool.shutdown(wait=True,cancel_futures=True)
        else:_init_worker(None,None)
    progress('comparison',0,1)
    finalists=sorted((rows[c['id']] for c in active),key=_rank)
    reference=next((r for r in finalists if r['reference']),None)
    if reference:
        for row in finalists:
            differences=[a-b for a,b in zip(score_vectors[row['id']],score_vectors[reference['id']])]
            mean=sum(differences)/len(differences)
            row['paired_difference']=mean
            row['paired_se']=(math.sqrt(sum((v-mean)**2 for v in differences)/(len(differences)-1)/len(differences))
                              if len(differences)>1 else None)
    if fingerprints(workspace)!=signature:
        raise ValueError('Saved EM inputs changed during analysis. Analyze again.')
    progress('comparison',1,1)
    return {'emca_version':VERSION,'fingerprints':signature,'project':str(workspace.project_file),
            'total':len(examples),'train':len(train),'validation':len(valid),'workers':workers,
            'seed':options['seed'],'budget':budget,'max_iterations':maximum,'validation_percent':options['validation_percent'],
            'current':{'iterations':em['NUM_ITERATIONS'],**_summary(configs[0])},
            'forbidden_count':len(forbidden),'validated_count':len(validated),
            'candidates':list(rows.values()),'finalists':[r['id'] for r in finalists],
            'recommended':finalists[0]['id'] if finalists else None,
            'small_sample':len(valid)<20,'backoff':BACKOFF,'convergence_threshold':CONVERGENCE,
            'patience':PATIENCE}
