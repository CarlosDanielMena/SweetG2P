import unittest
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from sweetg2p.server import Workspace,create_app
from sweetg2p import lea
from test_maintenance_066dj import CFG


class LEATests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)/'project'
        folder.mkdir()
        home=patch.object(Path,'home',return_value=Path(tmp.name))
        home.start()
        self.addCleanup(home.stop)
        for f in ('G2P.cfg','EM.cfg','Corpus.cfg','Lexical_Exceptions.lst'):
            (folder/f).write_text('', encoding="utf-8")
        for f in ('Graphemes.grp','Phonemes.phn'):
            (folder/f).write_text('\n'.join('abcdefghijklmnopqrstuvwxyz'), encoding="utf-8")
        self.cfg=folder/'Project.cfg'
        self.cfg.write_text(CFG, encoding="utf-8")
        self.rules=folder/'G2P_Rules.rlp'
        self.rules.write_bytes(b'\xef\xbb\xbf# KEEP\r\nca -> k a / [ _ ]\r\nco -> k o / [ _ ]\r\na -> a\r\no -> o\r\nc -> s\r\nwr -> r / [ _\r\n')
        self.gold=folder/'Corpus.cps'
        self.gold.write_text('ca\tk a\nco\tk o\nwra\tr a\n', encoding="utf-8")
        self.w=Workspace(self.cfg)
        self.lex=self.w.locate('exceptions')
        self.lex.write_bytes(b'# preserve\nx\tx\n')
        self.orig=self.w.unused_input_hashes()

    def selection(self):
        r=lea.run(self.w,'migration',500,None,None)
        self.assertEqual([c['word'] for c in r['candidates']],['ca','co'])
        data=(r['token'],['ca','co'])
        v=lea.preview(self.w,'migration',*data)
        self.assertEqual(v['after']['correct'],3)
        self.assertEqual(v['after']['exceptions'],3)
        self.assertEqual(self.orig,self.w.unused_input_hashes())
        return (*data,v['confirmation'])

    def test_commit(self):
        data=self.selection()
        with self.assertRaises(ValueError):lea.commit(self.w,*data[:2],'bad')
        result=lea.commit(self.w,*data)
        self.assertIn(b'# ca -> k a / [ _ ] # LEA: Migrated to lexical exceptions\r\n',self.rules.read_bytes())
        self.assertTrue(self.rules.read_bytes().startswith(b'\xef\xbb\xbf# KEEP'))
        self.assertTrue(self.lex.read_bytes().startswith(b'# preserve\nx\tx\n'))
        self.assertTrue((Path(result['backup'])/'exceptions').exists())
        with self.assertRaises(ValueError):lea.commit(self.w,*data)

    def test_stale(self):
        data=self.selection()
        self.gold.write_text('ca\tk a\n', encoding="utf-8")
        with self.assertRaises(ValueError):lea.commit(self.w,*data)
        self.assertEqual(self.orig['rules'],self.w.unused_input_hashes()['rules'])

    def test_rollback_and_restart(self):
        # A temporary directory may be reached through an alias (e.g. /var on macOS).
        target = self.rules.resolve(strict=True)
        saved = (self.lex.read_bytes(), self.rules.read_bytes())
        for ex in (OSError, KeyboardInterrupt):
            with self.subTest(interruption=ex.__name__):
                data = self.selection()
                install = lea.install
                interrupted = []

                def fail(p, d):
                    if Path(p).resolve() == target:
                        # Interrupt the second write, after the first has succeeded.
                        self.assertNotEqual(self.lex.read_bytes(), saved[0])
                        self.assertEqual(self.rules.read_bytes(), saved[1])
                        interrupted.append(target)
                        raise ex()
                    install(p, d)

                with patch.object(lea, 'install', fail), self.assertRaises(ex):
                    lea.commit(self.w, *data)
                self.assertEqual(interrupted, [target])
                pending = lea.journal(self.w) / 'pending.json'
                if ex is OSError:
                    self.assertEqual(self.orig, self.w.unused_input_hashes())
                    self.assertFalse(pending.exists())
                else:
                    self.assertTrue(pending.exists())
                self.w = Workspace(self.cfg)
                self.assertFalse(pending.exists())
                self.assertEqual(self.orig, self.w.unused_input_hashes())
                self.assertEqual((self.lex.read_bytes(), self.rules.read_bytes()), saved)

    def test_discovery_and_cancellation(self):
        self.rules.write_text('a -> a\nb -> b\nc -> c\nd -> d\ne -> e\nf -> f\n', encoding="utf-8")
        self.gold.write_text('ba\tb a\nca\tc a\nda\td a\nea\te a\nfa\tf o\n', encoding="utf-8")
        with self.assertRaises(InterruptedError):lea.run(self.w,'discovery',130,None,lambda:True)
        r=lea.run(self.w,'discovery',130,None,None)
        self.assertEqual(r['candidates'][0]['word'],'fa')
        self.assertTrue(r['candidates'][0]['peers'])
        v=lea.preview(self.w,'discovery',r['token'],['fa'])
        self.assertEqual(v['after']['correct'],5)
        self.assertEqual(v['additions'],'fa\tf o\n')
        self.gold.write_text('fa\tf o\n', encoding="utf-8")
        r=lea.run(self.w,'discovery',130,None,None)
        self.assertFalse(r['candidates'])
        self.assertEqual(r['other'][0]['level'],'Insufficient evidence')

    def test_shared_solution_routes_to_rules(self):
        self.rules.write_text('a -> a\no -> o\nc -> s\n', encoding="utf-8")
        self.gold.write_text('ca\tk a\nco\tk o\n', encoding="utf-8")
        r=lea.run(self.w,'discovery',130,None,None)
        self.assertFalse(r['candidates'])
        self.assertEqual([x['level'] for x in r['other']],['Rule-based solution']*2)

    def test_api(self):
        with TestClient(create_app(self.cfg)) as client:
            for strategy in ('discovery','migration'):
                job=client.post('/api/exceptions/analysis/start?strategy='+strategy).json()
                for _ in range(200):
                    if job['status']!='running':break
                    time.sleep(.02)
                    job=client.get('/api/rules/discover/status').json()
                self.assertEqual(job['status'],'completed',job)
                r=job['result']
                self.assertEqual(r['input_hashes'],client.get('/api/exceptions/inputs').json())
            data=dict(strategy='migration',token=r['token'],words=['ca'])
            url='/api/exceptions/selection'
            v=client.post(url,json=data).json()
            self.assertEqual(self.orig,self.w.unused_input_hashes())
            self.assertEqual(client.post(url,json=dict(data,confirmation=v['confirmation'])).json()['migrated'],1)
