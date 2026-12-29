"""Ordered RRA candidate scoring using the existing RDA process pool.

Auto is deliberately conservative: Quick normally benefits little from speculative
work. Standard uses an estimate of affected word/candidate pairs, not corpus size
alone. These provisional thresholds are not claimed to be hardware-optimal.
"""
from contextlib import contextmanager, closing
import os
from time import perf_counter
from sweetg2p.rda_parallel import RDAProcesses, worker_count


def select_workers(tasks, entries, strategy, mode, requested):
    if requested != 'auto':
        return worker_count(len(tasks), requested)
    if mode == 'quick' or len(tasks) < 16:
        return 1
    if strategy == 'generalization':
        work = sum(len(t[-1]) for t in tasks)
    else:
        counts = {s:sum(s in word for word,_,_ in entries)
                  for s in {t[3]['input'] for t in tasks}}
        work = sum(counts[t[3]['input']] for t in tasks)
    # Conservative portable pilot policy. Generalization scoring is often
    # much cheaper per affected word (including rejected compilations), so
    # require a larger workload to amortize spawning. Explicit overrides
    # remain available for calibration on other hardware.
    work_per_worker = 50000 if strategy == 'generalization' else 20000
    return worker_count(len(tasks), str(max(1,min(4,len(tasks)//8,work//work_per_worker))))


@contextmanager
def candidate_scores(strategy, engine, source, payload, tasks, compile_source,
                     scorer, mode, progress, cancelled, on_performance, eligible_only=False):
    payload = (*payload,eligible_only)
    requested = os.environ.get('SWEETG2P_RRA_WORKERS','auto')
    workers = select_workers(tasks,payload[0],strategy,mode,requested)
    processes = RDAProcesses(workers)
    compile_seconds = 0.0
    start = perf_counter()
    def factory(text):
        nonlocal compile_seconds
        t = perf_counter()
        try:return compile_source(text)
        finally:compile_seconds += perf_counter()-t
    def serial():
        from sweetg2p.refinement_trials import prepare
        nonlocal compile_seconds
        trials = prepare(engine,source,payload)
        for task in tasks:
            result = scorer(task,engine,source,payload,factory,cancelled,trials)
            if trials is not None:
                compile_seconds = trials.compile_seconds
            yield result
    try:
        with processes as parallel:
            raw = parallel.run('refine_'+strategy,engine,source,payload,tasks,
                               batch_size=1 if mode=='quick' else max(1,min(4,len(tasks)//workers)),cancelled=cancelled,resident=True) if parallel else serial()
            def ordered():
                with closing(raw):
                    for i in range(len(tasks)):
                        progress('testing',i,len(tasks))
                        yield next(raw)
            with closing(ordered()) as results:
                yield results
    finally:
        if on_performance:
            on_performance({'workers':workers,'requested':requested,
                            'scheduled_candidates':len(tasks),
                            'candidate_seconds':perf_counter()-start,
                            'worker_phase_seconds':processes.seconds,
                            'worker_compute_seconds_sum':processes.compute_seconds,
                            'worker_compile_seconds_sum':processes.compile_seconds,
                            'parent_compile_seconds':compile_seconds})
