"""Cancellable local analysis and EM training controllers."""
from __future__ import annotations
import ast
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from time import perf_counter
from typing import TYPE_CHECKING
from fastapi import HTTPException
from sweetg2p import lea, emca
from sweetg2p.paths import log_directory
if TYPE_CHECKING:
    from sweetg2p.server import Workspace

def _write_performance(assistant, record):
    """Best-effort diagnostic file, intentionally silent in the normal terminal."""
    try:
        log_dir=log_directory()
        log_dir.mkdir(exist_ok=True, parents=True)
        with (log_dir/f'{assistant}_performance.jsonl').open('a',encoding='utf-8') as handle:
            handle.write(json.dumps(record,ensure_ascii=False)+'\n')
    except OSError:
        # Diagnostic I/O must not turn a successful analysis into a failure.
        pass


class RuleDiscoveryController:
    """Read-only, cancelable background analysis with real per-candidate progress.

    Job status uses its own lock: polling and cancellation never wait for the
    potentially expensive Rulipop/GOLD analysis. No partial report is published.
    """
    def __init__(self):
        self.lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.snapshot = {'status': 'idle'}

    def status(self):
        with self.lock:
            return dict(self.snapshot)

    def running(self):
        with self.lock:
            return self.snapshot['status'] == 'running'

    def start(self, workspace, search=None):
        with self.lock:
            if self.snapshot['status'] == 'running':
                raise HTTPException(409, 'Rule Discovery analysis is already running.')
            self.cancel_event = threading.Event()
            self.snapshot = {'status': 'running', 'job_id': uuid.uuid4().hex,
                             'phase': 'preparing', 'completed': 0, 'total': 0,
                             'progress_percent': None, 'message': ('Reading saved EM inputs…' if search and search.get('emca') else 'Reading saved GOLD and Rulipop rules…')}
            initial = dict(self.snapshot)
            worker = threading.Thread(target=self._execute, args=(workspace, self.cancel_event, initial['job_id'], search),
                                      daemon=True, name='sweetg2p-rule-discovery')
            worker.start()
            return initial

    def cancel(self):
        with self.lock:
            if self.snapshot['status'] == 'running':
                self.cancel_event.set()
                self.snapshot['message'] = 'Cancelling after the current candidate…'
            return dict(self.snapshot)

    def _execute(self, workspace, event, job_id, search=None):
        started = perf_counter()
        messages = {'preparing': 'Reading and transcribing saved GOLD…',
                    'generating': 'Finding candidate mappings…',
                    'testing': 'Testing candidate rules against GOLD…',
                    'ranking': 'Ranking measured candidates…',
                    'completed': 'Analysis complete.'}
        if search and search.get('emca'):
            messages.update(structural='Checking structural alignment feasibility…',
                            screening='Training and screening experimental configurations…',
                            refinement='Continuing promising configurations…',
                            convergence='Continuing to convergence or iteration limit…',
                            comparison='Comparing final validation scores…')
        if search and search.get('maintenance'):
            messages.update(prepare='Transcribing saved GOLD…',cycle='Starting simplification cycle…',
                unused='Checking unused rules…',redundancy='Testing redundant rules…',
                merging='Verifying merged rules…',round='Preparing conflict analysis…',
                generating='Generating conflict-specific candidates…',resolving='Evaluating conflict resolutions…',
                checking='Checking the cumulative resolution…',final='Verifying the proposed Rulipop on GOLD…')
        if search and search.get('lexical'):
            messages.update(generating='Reviewing problematic GOLD spellings…',testing='Verifying lexical exceptions together on GOLD…')
        if search and search.get('conflict'):
            messages.update(generating='Finding conflict-specific hypotheses…',testing='Testing resolutions against GOLD…',ranking='Auditing final source on all GOLD…')
        if search and search.get('redundancy'):
            messages.update(generating='Ranking applied MAP rules by trace support…',testing='Testing cumulative rule deactivations…',ranking='Auditing final block on all GOLD…')
        if search and search.get('unused'):
            messages.update(generating='Finding MAP rules absent from traces…',testing='Verifying joint deactivation batches…',ranking='Auditing final block on all GOLD…')
        if search and search.get('refinement'):
            messages.update(output_reformulation='Generating Output Reformulation hypotheses…',
                            context_specialization='Generating Context Specialization hypotheses…')
            messages['generating'] = 'Finding refinements of existing rules…'
            messages['testing'] = 'Testing replacement rules against GOLD…'
            messages.update(refinement_ranked='Candidate evaluation complete. Preparing compatible block…',
                            refinement_block='Building compatible block…',refinement_final='Final GOLD verification…',
                            refinement_finished='Final verification complete.')
        if search and search.get('mode') == 'safe':
            messages.update(safe_preparing='Reading and transcribing saved GOLD…',
                            safe_final='Verifying the complete rule sequence on saved GOLD…',
                            safe_finished='Final GOLD verification complete.')
        if search and search.get('mode') == 'multi':
            messages['generating'] = 'Finding two-gap rule pairs…'
            messages['testing'] = 'Testing rule pairs jointly against GOLD…'
        def progress(phase, completed, total):
            if event.is_set():
                raise InterruptedError('Analysis cancelled.')
            with self.lock:
                if self.snapshot.get('job_id') != job_id:
                    raise InterruptedError('Stale analysis.')
                if phase.startswith('explore:'):
                    parts=phase.split(':')
                    if parts[1]=='search':
                        _,_,mode,phase=parts
                        self.snapshot.update(explore_stage='search',discovery_mode=mode)
                        message=messages.get(phase,'Preparing exploratory hypotheses…')
                    else:
                        _,_,branch,limit,phase=parts
                        self.snapshot.update(explore_stage='probe',explore_branch=int(branch),explore_branches=int(limit))
                        message=f'Testing a safe continuation for alternative {branch}/{limit}…'
                elif phase.startswith('iterative:'):
                    _, step, limit, mode, phase, correct = phase.split(':')
                    self.snapshot.update(iteration=int(step), max_steps=None if limit=='unlimited' else int(limit),
                                         discovery_mode=mode, exact_so_far=int(correct))
                    unit = 'Rule budget' if search and search.get('mode') in ('hybrid','quick','deep','safe') else 'Step'
                    if search and search.get('mode')=='safe':self.snapshot['accepted_rules']=int(step)-1
                    detail = ('Testing rule pairs jointly against GOLD…' if phase=='testing' else 'Finding two-gap rule pairs…' if phase=='generating' else messages.get(phase,'Verifying complete GOLD…')) if mode=='multi' else messages.get(phase,'Verifying complete GOLD…')
                    message = (f'Quick Discovery · {mode.title()} · {correct} exact · ' if search and search.get('mode') == 'quick' else f'{unit} {step}/{limit} · {mode.title()} · {correct} exact · ')+detail
                    if search and search.get('mode')=='safe':message=detail
                else:
                    message = messages.get(phase,'Analyzing…')
                    if phase.startswith('explore_'):
                        self.snapshot['explore_stage']={'explore_preparing':'prepare','explore_auditing':'audit','explore_final':'final','explore_finished':'finished'}.get(phase,'prepare')
                        message={'explore_preparing':'Reading saved GOLD…','explore_auditing':'Auditing benefits and adverse changes on GOLD…','explore_final':'Verifying the exploratory rule on GOLD…','explore_finished':'Final GOLD verification complete.'}.get(phase,message)
                    if phase in ('safe_final','safe_finished'):
                        self.snapshot.update(accepted_rules=completed,max_steps=total)
                        completed=total=0
                if phase in ('cycle','round'):
                    self.snapshot['iteration']=completed
                self.snapshot.update(phase=phase, completed=completed, total=total,
                                     progress_percent=(round(100*completed/total, 1)
                                                       if (search and (search.get('lea_strategy') or search.get('emca')) or phase in ('testing','ranking','completed','refinement_block','output_reformulation','context_specialization','prepare','unused','redundancy','merging','resolving','checking','final')) and total else None),
                                     message=message)
        try:
            if search and search.get('emca'):
                report=emca.run(workspace, search['emca'], progress, event.is_set)
            elif search and search.get('maintenance'):
                report=workspace.maintain_rules(on_progress=progress,cancelled=event.is_set,
                    search={k:v for k,v in search.items() if k!='maintenance'})
            elif search and search.get('lea_strategy'):
                def lea_progress(phase,done,total):
                    messages[phase]={'prepare':'Reading saved GOLD…','audit':'Validating lexical entries…',
                        'mapping':'Inferring mappings from aligned flanks…','context':'Comparing GOLD correspondences…','detect':'Checking word boundaries and rule usage…'}.get(phase,phase.replace('_',' ')+'…')
                    progress(phase,done,total)
                report=lea.run(workspace,search['lea_strategy'],search['budget'],lea_progress,event.is_set)
            elif search and search.get('lexical'):
                report=workspace.lexical_exception_analysis(on_progress=progress,cancelled=event.is_set)
            elif search and search.get('conflict'):
                report=workspace.conflict_resolution(on_progress=progress,cancelled=event.is_set,search={k:v for k,v in search.items() if k!='conflict'})
            elif search and search.get('redundancy'):
                report=workspace.rule_redundancy(on_progress=progress,cancelled=event.is_set,search={k:v for k,v in search.items() if k!='redundancy'})
            elif search and search.get('unused'):
                report = workspace.unused_rules(on_progress=progress,cancelled=event.is_set,search={k:v for k,v in search.items() if k!='unused'})
            elif search and search.get('refinement'):
                perf = {}
                report = workspace.refine_rules(on_progress=progress, cancelled=event.is_set,
                                                search={k:v for k,v in search.items() if k not in ('refinement','compatible_block')},on_performance=perf.update,
                                                compatible_block=bool(search.get('compatible_block')))
                record = dict(perf, timestamp=datetime.now(timezone.utc).isoformat(),
                              mode=search.get('mode','standard'), strategy=search.get('strategy','correction'),
                              words=report['baseline']['total'], tested=report['tested'], project=workspace.base.name)
                _write_performance('rra',record)
            else:
                perf = {}
                report = workspace.discover_rules(on_progress=progress, cancelled=event.is_set, search=search, on_performance=perf.update)
                record = dict(perf, timestamp=datetime.now(timezone.utc).isoformat(),
                              mode=(search or {}).get('mode','standard'), words=report['baseline']['total'],
                              tested=report['tested'], project=workspace.base.name)
                _write_performance('rda',record)
            if event.is_set():
                raise InterruptedError('Analysis cancelled.')
        except InterruptedError:
            with self.lock:
                if self.snapshot.get('job_id') == job_id:
                    self.snapshot.update(status='cancelled', phase='cancelled', message='Analysis cancelled; no files changed.')
        except Exception as exc:
            error = str(exc.detail) if isinstance(exc, HTTPException) else f'{type(exc).__name__}: {exc}'
            with self.lock:
                if self.snapshot.get('job_id') == job_id:
                    self.snapshot.update(status='failed', phase='failed', message='Analysis failed.', error=error)
        else:
            # Wall-clock execution time, including all search phases and final verification.
            report = {**report, 'elapsed_seconds': round(perf_counter()-started, 3)}
            with self.lock:
                if self.snapshot.get('job_id') == job_id:
                    self.snapshot.update(status='completed', phase='completed', progress_percent=100,
                                         result=report, message='Analysis complete; no files changed.')


class EMTrainingController:
    """One local background EM job; progress remains readable without a project lock."""

    _ITERATION = re.compile(
        r'^Iteration\s+(\d+): sum log Z = ([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)'
        r'(?:; max change P = ([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?))?'
    )
    _INVENTORY = re.compile(r'^Corpus: (\d+) words; candidate inventory: (\d+) mappings\.$')

    def __init__(self):
        self.lock = threading.Lock()
        self.snapshot = {'status': 'idle'}
        self.started = None

    def status(self):
        with self.lock:
            result=dict(self.snapshot)
            if result['status']=='running' and self.started is not None:
                result['elapsed_seconds']=round(perf_counter()-self.started,3)
            return result

    def running(self):
        with self.lock:
            return self.snapshot['status'] == 'running'

    def reset(self):
        with self.lock:
            if self.snapshot['status'] == 'running':
                raise HTTPException(409, 'Cannot switch projects while EM training is running.')
            self.snapshot = {'status': 'idle'}
            self.started = None


    def _change(self, **changes):
        with self.lock:
            self.snapshot.update(changes)

    def start(self, workspace: Workspace):
        with self.lock:
            if self.snapshot['status'] == 'running':
                raise HTTPException(409, 'EM training is already running.')
            # Validate all corpus issues before spawning the background trainer.
            workspace._ensure_corpus_valid()
            # Only literal config values are read; this is not a user-provided script.
            try:
                config_tree = ast.parse(workspace.locate('em_cfg').read_text(encoding='utf-8-sig'))
                total = next(ast.literal_eval(node.value) for node in config_tree.body
                             if isinstance(node, ast.Assign) and len(node.targets) == 1
                             and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'NUM_ITERATIONS')
            except (OSError, UnicodeError, SyntaxError, ValueError, StopIteration) as exc:
                raise HTTPException(422, f'Cannot read EM iteration count: {exc}')
            if type(total) is not int or not 1 <= total <= 100000:
                raise HTTPException(422, 'EM NUM_ITERATIONS must be a positive integer.')
            self.started=perf_counter()
            self.snapshot = {
                'elapsed_seconds':0.0, 'status': 'running', 'job_id': uuid.uuid4().hex,
                'phase': 'preparing', 'iteration': 0, 'total_iterations': total,
                'progress_percent': 0, 'sum_log_z': None, 'max_delta_p': None,
                'word_count': None, 'candidates': None,
                'message': 'Preparing training corpus and alignment candidates…',
            }
            snapshot = dict(self.snapshot)
            thread = threading.Thread(target=self._execute, args=(workspace,), daemon=True, name='sweetg2p-em-training')
            thread.start()
            return snapshot

    def _parse_output(self, line: str):
        workers = re.fullmatch(r'EM workers: (\d+) \(.*\)\.', line)
        if workers:
            self._change(workers=int(workers.group(1)))
            return
        inventory = self._INVENTORY.match(line)
        if inventory:
            self._change(phase='initializing', word_count=int(inventory.group(1)),
                         candidates=int(inventory.group(2)), message='Initializing EM probabilities…')
            return
        match = self._ITERATION.match(line)
        if match:
            iteration = int(match.group(1))
            total = self.status()['total_iterations']
            self._change(phase='iterating', iteration=iteration,
                         progress_percent=round(100 * min(iteration, total) / total, 1),
                         sum_log_z=float(match.group(2)),
                         max_delta_p=float(match.group(3)) if match.group(3) is not None else None,
                         message=(f'Iteration {iteration} of {total}' if iteration else 'Initial E-step completed'))
            if iteration == total:
                self._change(phase='saving', message='Writing learned mappings and reports…')

    def _execute(self, workspace: Workspace):
        try:
            result = workspace.train_em(on_progress=self._parse_output)
        except HTTPException as exc:
            self._change(status='failed', phase='failed', elapsed_seconds=round(perf_counter()-self.started,3), message='EM training failed.',
                         error=str(exc.detail))
        except Exception as exc:
            self._change(status='failed', phase='failed', elapsed_seconds=round(perf_counter()-self.started,3), message='EM training failed.',
                         error=f'{type(exc).__name__}: {exc}')
        else:
            elapsed=result.get('elapsed_seconds',round(perf_counter()-self.started,3))
            result={**result,'elapsed_seconds':elapsed}
            self._change(status='completed', phase='completed', elapsed_seconds=elapsed,
                         iteration=result['iterations'], progress_percent=100,
                         message='EM training completed. Learned mappings are ready.', result=result)
