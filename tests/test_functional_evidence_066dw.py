"""Local conflict prevention, using real parser, evaluation, evidence API and RSMA."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from fastapi.testclient import TestClient
from sweetg2p.server import create_app, MaintenanceRequest
from test_maintenance_066dj import CFG

RULES = """p -> p
or -> ɔ
t -> t
foli -> f oʊ l ɪ
o -> ə / i _
o -> oʊ / _ ]
o -> oʊ / li _
"""
GOLD = 'portfolio\tp ɔ t f oʊ l ɪ oʊ\n'


class FunctionalEvidence(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)/'project'
        folder.mkdir()
        for name in ('Lexical_Exceptions.lst','G2P.cfg','EM.cfg','Corpus.cfg'):
            (folder/name).write_text('', encoding="utf-8")
        (folder/'Project.cfg').write_text(CFG, encoding="utf-8")
        (folder/'Graphemes.grp').write_text('\n'.join('abcdefghijklmnopqrstuvwxyz'), encoding="utf-8")
        (folder/'Phonemes.phn').write_text('p\nɔ\nt\nf\noʊ\nl\nɪ\nə\na\n', encoding="utf-8")
        self.rules = folder/'G2P_Rules.rlp'
        self.corpus = folder/'Corpus.cps'
        self.rules.write_text(RULES, encoding="utf-8")
        self.corpus.write_text(GOLD, encoding="utf-8")
        self.client = TestClient(create_app(folder/'Project.cfg'))
        self.addCleanup(self.client.close)
        self.w = self.client.app.state.workspace

    def report(self, **params):
        response=self.client.get('/api/rules/evidence',params=dict(page=1, **params))
        self.assertEqual(response.status_code,200)
        return response.json()

    def test_portfolio_and_maintenance(self):
        self.assertFalse(self.report()['observed_available'])
        baseline = self.w.evaluate()
        self.assertEqual(baseline['metrics']['correct'],1)
        report=self.report(status='supporting')
        item,=report['rules']
        self.assertEqual((item['line'],item['applications'],item['supporting_applications']),(7,0,1))
        self.assertEqual(report['support_by_word']['portfolio'],[dict(line=7,selected=6,rivals=[5],position=9)])
        self.assertNotIn('support_by_word',self.report(known_revision=report['revision']))
        self.assertEqual(self.report(status='not-applied')['rules'][0]['line'],5)
        engine=self.w._fresh_engine(RULES.replace('o -> oʊ / li _',''))[0]
        self.assertEqual(engine.transcribe('portfolio')['status'],'CONFLICT')
        result=self.w.maintain_rules(search=MaintenanceRequest(strategy='simplify').model_dump())
        # Simplification may remove the rival first, making support unnecessary.
        if result['steps']:
            trial=self.w._fresh_engine(result['proposed_source'])[0].transcribe('portfolio')
            self.assertEqual(trial['status'],'OK')
            self.assertEqual(trial['phonemes'],baseline['rows'][0]['phonemes'])
        self.assertEqual(self.rules.read_text(encoding="utf-8"),RULES)

    def test_mixed_and_shifted_lines(self):
        self.rules.write_text(RULES+'a -> a\n', encoding="utf-8")
        self.corpus.write_text(GOLD+'portfolioa\tp ɔ t f oʊ l ɪ oʊ a\n', encoding="utf-8")
        self.w.evaluate()
        r=self.report(status='with-support')
        self.assertEqual(r['mixed_rules'],1)
        self.assertEqual(r['rules'][0]['status'],'observed')
        self.assertEqual(self.report(status='supporting')['rules'],[])
        self.rules.write_text('# comment\n'+self.rules.read_text(encoding="utf-8"), encoding="utf-8")
        r=self.report(status='with-support')
        self.assertEqual(r['support_by_word']['portfolio'][0],dict(line=8,selected=7,rivals=[6],position=9))
        self.rules.write_text(RULES.replace('o -> ə / i _',''), encoding="utf-8")
        self.assertFalse(self.report()['observed_available'])
        self.assertFalse(self.report()['support_by_word'])

    def test_no_false_support(self):
        for extra in ('FORBID o -> ə / i _\n','o -> oʊ / oli _\n','o -> oʊ / i _ ]\n'):
            self.rules.write_text(RULES+extra, encoding="utf-8")
            self.w.evaluate()
            self.assertFalse(self.report()['support_by_word'],extra)
        self.rules.write_text(RULES.replace('o -> ə','o -> oʊ'), encoding="utf-8")
        self.w.evaluate()
        self.assertFalse(self.report()['support_by_word'])
