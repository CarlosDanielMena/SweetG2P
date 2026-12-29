"""Run from the GUI root with PYTHONPATH=. python tests/test_maintenance_066dj.py"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sweetg2p.server import Workspace, create_app, MaintenanceRequest, read_words
from sweetg2p.maintenance import assess, signature

CFG="""PROJECT_NAME = 'Maintenance'
PROJECT_LANGUAGE = 'Test'
PROJECT_BASE_DIR = '..'
TRAINING_CORPUS_FILE = 'project/Corpus.cps'
GRAPHEMES_FILE = 'project/Graphemes.grp'
PHONEMES_FILE = 'project/Phonemes.phn'
CORPUS_CONFIG_FILE = 'project/Corpus.cfg'
EM_CONFIG_FILE = 'project/EM.cfg'
G2P_CONFIG_FILE = 'project/G2P.cfg'
G2P_RULES_FILE = 'project/G2P_Rules.rlp'
LEXICAL_EXCEPTIONS_FILE = 'project/Lexical_Exceptions.lst'
CORPUS_RESULTS_DIR = 'results/corpus'
EM_RESULTS_DIR = 'results/em'
G2P_RESULTS_DIR = 'results/g2p'
LOGS_DIR = 'logs'
REPORTS_DIR = 'reports'
EMPTY_SYMBOL = '∅'
"""
CONFLICT='c -> k / [ _\nc -> s / _ a\na -> a\no -> o\nm -> m\n'
MERGE='c -> k / _ a # kept\na -> a\nc -> k / _ o\no -> o\nc -> k / _ u\nu -> u'
WORDS='ca\tk a\nco\tk o\ncu\tk u\n'


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)/'project'
        self.folder.mkdir()
        for name in ('Lexical_Exceptions.lst','G2P.cfg','EM.cfg','Corpus.cfg'):
            (self.folder/name).write_text('', encoding="utf-8")
        for name in ('Graphemes.grp','Phonemes.phn'):
            (self.folder/name).write_text('\n'.join('abcdefghijklmnopqrstuvwxyz'), encoding="utf-8")
        config=self.folder/'Project.cfg'
        config.write_text(CFG, encoding="utf-8")
        self.w=Workspace(config)
        self.rules=self.folder/'G2P_Rules.rlp'
        self.gold=self.folder/'Corpus.cps'
        env=patch.dict(os.environ,SWEETG2P_RDA_WORKERS='1',SWEETG2P_RRA_WORKERS='1')
        env.start()
        self.addCleanup(env.stop)

    def fixture(self,rules,gold):
        self.rules.write_text(rules, encoding="utf-8")
        self.gold.write_text(gold, encoding="utf-8")

    def run_case(self,strategy='simplify',**kw):
        saved=self.w.unused_input_hashes()
        r=self.w.maintain_rules(search=MaintenanceRequest(strategy=strategy,**kw).model_dump())
        self.assertEqual(saved,self.w.unused_input_hashes())
        if strategy=='simplify' and r['steps']:
            a,b=[self.w._fresh_engine(s)[0] for s in [self.rules.read_text(encoding="utf-8"),r['proposed_source']]]
            self.assertLess(len(b.mapping_rules),len(a.mapping_rules))
            for w,_,_ in read_words(self.gold,None):
                self.assertEqual(signature(a.transcribe(w)),signature(b.transcribe(w)))
        return r

    def test_merge_history_and_collision(self):
        self.fixture('RSMA_CLUSTER_001 = {e,i}\n'+MERGE,WORDS)
        r=self.run_case()
        self.assertEqual(r['after']['maps'],4)
        text=r['proposed_source']
        self.assertEqual(text.count('# c -> k / _ a # kept # RSMA: Merged rule'),2)
        self.assertTrue(text.endswith('RSMA_CLUSTER_002 = {a,o,u}\nc -> k / _ {RSMA_CLUSTER_002}\n'))
        self.assertGreaterEqual(r['cycles'],2)

    def test_reuse_identical_cluster_and_preserve_uncovered(self):
        self.fixture('V = {o,u,a}\n'+MERGE,WORDS+'x\tx\n')
        r=self.run_case()
        self.assertEqual(r['after']['uncovered'],1)
        self.assertTrue(r['proposed_source'].endswith('c -> k / _ {V}\n'))
        self.assertNotIn('RSMA_CLUSTER_',r['proposed_source'])

    def test_strict_even_if_deletion_improves_gold(self):
        self.fixture('c -> k\nc -> s / _ a\na -> a\n','ca\tk a\nco\tk o\no\to\n')
        r=self.run_case()
        self.assertEqual(r['after']['incorrect'],1)
        self.assertIn('c -> s / _ a',r['proposed_source'] or self.rules.read_text(encoding="utf-8"))

    def test_unused_and_redundant_annotations(self):
        self.fixture('x -> x # note\nc -> k\nc -> k / _ a\na -> a\no -> o\n','ca\tk a\nco\tk o\n')
        text=self.run_case()['proposed_source']
        self.assertIn('# x -> x # note # RSMA: Unused rule',text)
        self.assertIn('# c -> k / _ a # RSMA: Redundant rule',text)

    def test_cumulative_overlap_and_no_conflict_removal(self):
        self.fixture('c -> k / [ _\nc -> k / _ a\na -> a\n','ca\tk a\n')
        self.assertEqual(self.run_case()['after']['maps'],2)
        self.fixture(CONFLICT,'ca\tk a\n')
        self.assertEqual(self.run_case()['after']['conflicts'],1)

    def test_exact_priority_and_legacy_cra(self):
        self.fixture(CONFLICT,'ca\tk a\n')
        r=self.run_case('conflict')
        self.assertEqual(r['impact']['to_correct'],1)
        self.assertEqual(r['impact']['adverse'],0)
        self.assertFalse(r['can_explore'])
        self.assertEqual(self.w.conflict_resolution()['after']['correct'],1)

    def test_conflict_to_incorrect_allowed(self):
        self.fixture(CONFLICT,'ca\tk m\n')
        r=self.run_case('conflict')
        self.assertEqual(r['impact']['to_incorrect'],1)
        self.assertEqual(r['impact']['adverse'],0)
        self.assertEqual(r['after']['incorrect'],1)

    def test_exploration_bounded_independent_and_stale(self):
        self.fixture(CONFLICT,'ca\tk a\nco\tk o\nmca\tm s a\n')
        args=dict(max_candidates=2)
        r=self.run_case('conflict',**args)
        self.assertTrue(r['can_explore'])
        args.update(explore=True,safe_job=r['safe_job'])
        e=self.run_case('conflict',**args)
        self.assertEqual(len(e['alternatives']),2)
        self.assertIsNone(e['proposed_source'])
        for alt in e['alternatives']:
            self.assertEqual(alt['impact']['adverse'],1)
            self.assertEqual(alt['after']['conflicts'],0)
            self.assertEqual(alt['proposed_source'].count('# RSMA: Conflicting rule'),1)
        self.rules.write_text(CONFLICT+'# changed\n', encoding="utf-8")
        with self.assertRaises(HTTPException):self.run_case('conflict',**args)

    def test_forbidden_transitions_and_risk_overlap(self):
        def state(status,phones=''):return dict(status=status,phonemes=phones.split())
        entries=[('a',['a'],1)]
        for x,y in [('CONFLICT','UNCOVERED'),('UNCOVERED','CONFLICT'),('OK','CONFLICT')]:
            self.assertIsNone(assess(entries,[state(x)],[state(y)]))
        i=assess(entries,[state('OK','a')],[state('UNCOVERED')])
        self.assertEqual((i['adverse'],len(i['risks'])),(1,2))

    def test_no_conflicts_and_cancel(self):
        self.fixture(MERGE,WORDS)
        r=self.run_case('conflict')
        self.assertFalse(r['can_explore'])
        self.assertFalse(r['proposed_source'])
        with self.assertRaises(InterruptedError):self.w.maintain_rules(cancelled=lambda:True)

    def test_parallel_identical(self):
        for source,gold,strategy in [(MERGE,WORDS,'simplify'),(CONFLICT,'ca\tk a\n','conflict')]:
            self.fixture(source,gold)
            a=self.run_case(strategy)
            with patch.dict(os.environ,SWEETG2P_RDA_WORKERS='2'):
                b=self.run_case(strategy)
            for key in ['steps','after','proposed_source']:
                self.assertEqual(a[key],b[key])

    def test_rra_real_progress(self):
        self.fixture('c -> s\na -> a\no -> o\n','ca\tk a\nco\ts o\n')
        events=[]
        self.w.refine_rules(on_progress=lambda phase,*_:events.append(phase),compatible_block=True)
        self.assertLess(events.index('output_reformulation'),events.index('context_specialization'))
        self.assertLess(events.index('context_specialization'),events.index('testing'))

    def test_async_and_risk_validation(self):
        self.fixture(MERGE,WORDS)
        with TestClient(create_app(self.w.project_file)) as client:
            url='/api/rules/maintenance/start'
            self.assertEqual(client.post(url,json={'max_risk_words':0}).status_code,422)
            result=client.post(url,json={'strategy':'simplify'})
            self.assertEqual(result.status_code,200,result.text)
            for _ in range(200):
                job=client.get('/api/rules/discover/status').json()
                if job['status']!='running':break
                time.sleep(.01)
            self.assertEqual(job['status'],'completed',job)
            self.assertEqual(job['result']['after']['maps'],4)
            self.assertIn('elapsed_seconds',job['result'])


if __name__=='__main__':unittest.main()
