"""Differential tests against the unchanged full Rulipop compiler and transcriber."""
from itertools import product
import pytest
from sweetg2p.server import RuleEngine, RLSValidator
from sweetg2p.rda_trials import trial_factory
from sweetg2p.rda_parallel import compile_snapshot


def base():
    source = ('V = {a,bc}\na -> a\nb -> b\nc -> c\na -> b / _ {V}\n'
              'FORBID a -> c / b _\n# trailing comment\n\n')
    v = RLSValidator(source, list('abc'), list('abc'))
    assert v.validate()
    engine = RuleEngine(dict(categories=v.categories, rules=v.rules,
        grapheme_inventory=list('abc'), phoneme_inventory=list('abc'), empty_symbol='∅'),
        {'ab':['b']}, {'ab':1})
    return source.rstrip()+'\n', engine


def test_multiple_trials_share_no_added_rules():
    src, eng = base()
    full = lambda r: compile_snapshot(eng, src+r+'\n')
    fast = trial_factory(eng,src,full)
    for rule in ['a -> c / [ _', 'a -> c / _ b', 'a -> c / b _',
                 'ab -> c\nc -> a / _ ]', 'aa -> ∅', 'a -> b', 'a -> a',
                 'ab -> c\nab -> a', 'ab -> c / {V} _', 'c -> z', 'ba -> b / _ a']:
        a,b = full(rule),fast(rule)
        assert (a is None) == (b is None)
        if a is None: continue
        for n in range(1,6):
            for chars in product('abc',repeat=n):
                w=''.join(chars)
                assert a.applicable_rules(w)==b.applicable_rules(w)
                left,right=a.transcribe(w),b.transcribe(w)
                for k in ('status','phonemes','trace','source'):
                    assert left[k]==right[k]


@pytest.mark.parametrize('mode',['safe','exploratory','multi'])
@pytest.mark.parametrize('workers',['1','2'])
def test_full_reports(mode,workers,tmp_path,monkeypatch):
    from sweetg2p.server import Workspace, RuleDiscoveryRequest
    folder=tmp_path/'project'
    folder.mkdir()
    cfg=folder/'Project.cfg'
    cfg.write_text("""PROJECT_NAME = 'Fixture'
PROJECT_LANGUAGE = 'Synthetic'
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
""",encoding='utf8')
    for name in ('Corpus.cfg','EM.cfg','G2P.cfg','Lexical_Exceptions.lst'):
        (folder/name).touch()
    (folder/'Graphemes.grp').write_text('a\nc\ne\nm\ns\n', encoding="utf-8")
    (folder/'Phonemes.phn').write_text('a\ne\nk\nm\ns\n', encoding="utf-8")
    (folder/'G2P_Rules.rlp').write_text('c -> s\ns -> s\na -> a\nm -> m\ne -> e\n', encoding="utf-8")
    (folder/'Corpus.cps').write_text('casa\tk a s a\ncama\ts a m a\ncasame\tk a s a m a\nmesa\tm e s a\n', encoding="utf-8")
    monkeypatch.setenv('SWEETG2P_RDA_WORKERS',workers)
    opts=RuleDiscoveryRequest(mode=mode,max_candidates=130,max_steps=3,include_singletons=True).model_dump()
    def run():
        return Workspace(cfg).discover_rules(search=opts)
    monkeypatch.setenv('SWEETG2P_RDA_REFERENCE','1')
    old=run()
    monkeypatch.delenv('SWEETG2P_RDA_REFERENCE')
    assert old==run()
