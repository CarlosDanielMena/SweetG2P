"""Adaptive, ordered, read-only batch transcription for Evaluate Rules.

Workers receive one immutable compiled snapshot and batches of words, not the
Workspace or file paths. Only the parent aggregates results and writes reports.
CLI/standalone stage 004 is still sequential. A pool lives for one evaluation.
"""
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import multiprocessing as mp
import os
import sys

from sweetg2p.rda_parallel import _initialize


def evaluation_workers(engine, entries, requested=None):
    count = len(entries)
    usable = getattr(os, 'process_cpu_count', os.cpu_count)() or 1
    if hasattr(os, 'sched_getaffinity'):
        usable = min(usable, len(os.sched_getaffinity(0)))
    choice = requested if requested is not None else os.environ.get('SWEETG2P_EVAL_WORKERS', 'auto')
    if choice != 'auto':
        workers = int(choice)
        if workers < 1:
            raise ValueError('Evaluation workers must be auto or a positive integer.')
        return max(1, min(workers, usable, count, 61 if sys.platform == 'win32' else workers))
    # Startup and trace transfer make multiprocessing unattractive for short
    # runs. Estimate work using corpus characters and mapping rules; measured
    # against EN04. No fixed requirement on the number of physical cores.
    characters = sum(len(word) for word, _, _ in entries)
    work = characters * max(1, len(engine.mapping_rules))
    if count < 5000 or characters < 40000 or work < 30_000_000:
        return 1
    return max(1, min(8, usable, max(2, work // 15_000_000), max(2, count // 1200)))


_worker_engine = None


def _init_worker(snapshot):
    global _worker_engine
    _initialize()
    from G2P_Engine import RuleEngine
    _worker_engine = RuleEngine(*snapshot)


def _transcribe_batch(words):
    return [_worker_engine.transcribe(word) for word in words]


def _parallel_predictions(engine, entries, workers):
    snapshot = (engine.compiled, engine.lexicon, engine.lexicon_lines)
    # spawn is safe in the GUI's threaded server on Linux, Windows and macOS.
    # Use bounded queues and deterministic result ordering. All results are
    # gathered before report generation so a lost worker cannot leave mixed
    # parallel/serial rows in exported files.
    batch_size = max(64, min(512, (len(entries) + workers * 8 - 1) // (workers * 8)))
    batches = iter([word for word, _, _ in entries[i:i+batch_size]]
                   for i in range(0, len(entries), batch_size))
    pending = deque()
    results = []
    with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context('spawn'),
                             initializer=_init_worker, initargs=(snapshot,)) as pool:
        def submit():
            batch = next(batches, None)
            if batch is not None:
                pending.append(pool.submit(_transcribe_batch, batch))
        for _ in range(workers * 2):
            submit()
        while pending:
            results.extend(pending.popleft().result())
            submit()
    return results


def transcribe_entries(engine, entries):
    workers = evaluation_workers(engine, entries)
    if workers > 1:
        try:
            return _parallel_predictions(engine, entries, workers)
        except (BrokenProcessPool, OSError):
            # Resource exhaustion or an unavailable subprocess must not block
            # evaluation. Restart from the authoritative parent snapshot.
            pass
    return (engine.transcribe(word) for word, _, _ in entries)
