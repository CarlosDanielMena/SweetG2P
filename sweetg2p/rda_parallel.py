"""Ordered, bounded process execution for read-only RDA passes.

No server or Workspace object is sent to workers. All inputs are snapshots.
A pool lives for one analysis (including all Deep rounds), never nested.
"""
from collections import deque
from concurrent.futures import ProcessPoolExecutor, TimeoutError
import multiprocessing as mp
import os
from pathlib import Path
import sys
from time import perf_counter


def worker_count(n, requested=None):
    value = requested or os.environ.get('SWEETG2P_RDA_WORKERS', 'auto')
    available = len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else (os.cpu_count() or 1)
    if value == 'auto':
        return max(1, min(8, available, n // 256))
    count = int(value)
    if count < 1:
        raise ValueError('RDA workers must be auto or a positive integer.')
    return max(1, min(count, available, max(1, n), 61 if sys.platform == 'win32' else count))


def _initialize():
    from sweetg2p.paths import prepare_engine_imports
    prepare_engine_imports()


_state = None


def _set_state(key, kind, snapshot, source, payload):
    global _state
    from G2P_Engine import RuleEngine
    compiled, lexicon, lex_lines = snapshot
    engine = RuleEngine(compiled, lexicon, lex_lines)
    _state = (key, engine, source if kind.startswith(('refine_', 'maintenance_')) else source.rstrip()+'\n', payload, {})


def _initialize_resident(key, kind, snapshot, source, payload):
    _initialize()
    _set_state(key, kind, snapshot, source, payload)


def _batch(key, kind, snapshot, source, payload, tasks):
    """A worker caches the immutable inputs of its current phase."""
    global _state
    from G2P_Engine import RuleEngine
    from Rule_Parser import RLSValidator
    from sweetg2p.rule_discovery import _word_gaps, _word_two_gaps, _score_single, _score_single_cached, _score_pair
    if _state is None or _state[0] != key:
        _set_state(key, kind, snapshot, source, payload)
    _, engine, base, payload, single_cache = _state
    started = perf_counter()
    compile_time = 0.0
    def compile_rule(instruction):
        compiled = engine.compiled
        validator = RLSValidator(base+instruction+'\n', compiled['grapheme_inventory'],
                                 compiled['phoneme_inventory'], compiled['empty_symbol'])
        if not validator.validate():return None
        trial = dict(compiled, categories=validator.categories, rules=validator.rules)
        return RuleEngine(trial, engine.lexicon, engine.lexicon_lines)
    def factory(instruction):
        nonlocal compile_time
        start = perf_counter()
        try:return compile_rule(instruction)
        finally:compile_time += perf_counter()-start
    if kind in ('single', 'pair'):
        from sweetg2p.rda_trials import trial_factory
        if '_compiler' not in single_cache:
            single_cache['_compiler'] = trial_factory(
                engine, base, compile_rule, payload if kind == 'single' else None)
        compile_rule = single_cache['_compiler']
    if kind.startswith('refine_'):
        from sweetg2p.rule_refinement import score_correction
        from sweetg2p.context_generalization import score_generalization
        scorer = {'refine_correction': score_correction,
                  'refine_generalization': score_generalization}[kind]
        def replacement_factory(text):
            nonlocal compile_time
            start = perf_counter()
            try:
                return compile_snapshot(engine, text)
            finally:
                compile_time += perf_counter()-start
        from sweetg2p.refinement_trials import prepare
        if 'trials' not in single_cache:
            single_cache['trials'] = prepare(engine,base,payload)
        trials = single_cache['trials']
        before = trials.compile_seconds if trials else 0.0
        rows = [scorer(task,engine,base,payload,replacement_factory,trials=trials) for task in tasks]
        if trials:
            compile_time += trials.compile_seconds-before
    elif kind.startswith('maintenance_'):
        from sweetg2p.maintenance import screen
        rows = [screen(kind, engine, base, payload, task) for task in tasks]
    elif kind == 'gaps':
        rows = [_word_gaps(engine,task,*payload) for task in tasks]
    elif kind == 'two_gaps':
        rows = [_word_two_gaps(engine,task,payload) for task in tasks]
    elif kind == 'single':
        rows = [_score_single_cached(task,engine,*payload,factory) if len(task)==5 else
                _score_single(*task,engine,*payload,factory) for task in tasks]
    elif kind == 'pair':
        rows = [_score_pair(*task,engine,*payload,factory,single_cache) for task in tasks]
    else:raise ValueError('Unknown RDA task.')
    return rows, perf_counter()-started, compile_time


def compile_snapshot(engine, text):
    """Compile replacement text using the already validated linguistic snapshot."""
    from G2P_Engine import RuleEngine
    from Rule_Parser import RLSValidator
    compiled = engine.compiled
    validator = RLSValidator(text, compiled['grapheme_inventory'],
                             compiled['phoneme_inventory'], compiled['empty_symbol'])
    if not validator.validate():
        return None
    return RuleEngine(dict(compiled, categories=validator.categories, rules=validator.rules),
                      engine.lexicon, engine.lexicon_lines)


class RDAProcesses:
    def __init__(self, workers):
        self.workers = workers
        self.pool = None
        self.serial = 0
        self.seconds = {}
        self.compute_seconds = {}
        self.compile_seconds = 0.0

    def __enter__(self):
        return self if self.workers > 1 else None

    def __exit__(self, *exc):
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True)

    def run(self, kind, engine, source, payload, tasks, *, batch_size, cancelled=None, resident=False):
        if not tasks:return
        self.serial += 1
        key = self.serial
        snapshot = engine.compiled, engine.lexicon, engine.lexicon_lines
        if resident and self.pool is not None:
            raise ValueError('A resident snapshot requires a fresh pool.')
        if self.pool is None:
            # Server is multithreaded; never fork it. Also works on Windows/macOS.
            self.pool = ProcessPoolExecutor(max_workers=self.workers,
                mp_context=mp.get_context('spawn'),
                initializer=_initialize_resident if resident else _initialize,
                initargs=(key,kind,snapshot,source,payload) if resident else ())
        if resident:
            # A single immutable RRA phase: transfer the large baseline once per
            # worker at startup, not once per candidate batch.
            snapshot,source,payload=None,None,None
        # Amortize IPC on large TRAIN snapshots without changing result order.
        if kind in ('single', 'pair', 'gaps', 'two_gaps') and batch_size > 1:
            batch_size = max(batch_size, min(48, len(tasks) // (3 * self.workers)))
        batches = iter(tasks[i:i+batch_size] for i in range(0,len(tasks),batch_size))
        queue = deque()
        started = perf_counter()
        def check():
            if cancelled and cancelled():raise InterruptedError('Analysis cancelled.')
        def submit():
            check()
            batch = next(batches, None)
            if batch is not None:
                queue.append(self.pool.submit(_batch,key,kind,snapshot,source,payload,batch))
        try:
            for _ in range(self.workers):submit()
            while queue:
                check()
                # Consume in the original candidate order, regardless of completion order.
                future = queue[0]
                try:rows, compute, compile_time = future.result(timeout=.1)
                except TimeoutError:continue
                queue.popleft()
                self.compute_seconds[kind] = self.compute_seconds.get(kind,0)+compute
                self.compile_seconds += compile_time
                for row in rows:
                    check()
                    yield row
                submit()
        finally:
            for future in queue:future.cancel()
            self.seconds[kind] = self.seconds.get(kind,0)+perf_counter()-started
