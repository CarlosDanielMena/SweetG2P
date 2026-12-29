"""Differential RRA checks with temporary synthetic projects, no installed corpus."""
from itertools import product
import pytest
from sweetg2p import server
from sweetg2p.refinement_trials import Trials
from sweetg2p.refinement_batch import BlockRows, build_source
from test_maintenance_066dj import CFG

SOURCE = """V = {a,bc}
a -> a
b -> b
c -> c
a -> b / [ _
a -> b / _ {V}
a -> c / _ a
aa -> a
FORBID a -> c / b _
# retained
"""


def workspace(root, source=SOURCE, words='aa\ta\nab\tb b\n'):
    folder=root/'project'
    folder.mkdir()
    (folder/'Project.cfg').write_text(CFG,encoding='utf8')
    for f in ['Corpus.cfg','EM.cfg','G2P.cfg','Lexical_Exceptions.lst']:
        (folder/f).touch()
    for f in ['Phonemes.phn','Graphemes.grp']:
        (folder/f).write_text('a\nb\nc\n', encoding="utf-8")
    (folder/'Corpus.cps').write_text(words,encoding='utf8')
    (folder/'G2P_Rules.rlp').write_text(source,encoding='utf8')
    return server.Workspace(folder/'Project.cfg')


def view(p):
    return p['status'],p['phonemes'],p['trace']


def test_graph_and_line_identity(tmp_path):
    w=workspace(tmp_path)
    base=w._fresh_engine(SOURCE)[0]
    base.lexicon['bcc']=['a']
    trials=Trials(base,SOURCE,([],[],[],False))
    for line,new in [(2,'a -> ∅'),(5,'a -> c / [ _'),(6,'a -> c / _ {V}'),
                     (7,'a -> b / _ a'),(2,'a -> b / b _'),(2,'a -> a / _ a'),
                     (8,'aa -> c / [ _ a'),(2,'a -> c'),(2,'a -> z')]:
        text=SOURCE.splitlines()
        text[line-1]=new
        oracle=server.compile_snapshot(base,'\n'.join(text))
        trial=trials.replace(line,new,base._rules_by_line[line])
        assert (oracle is None)==(trial is None)
        if trial is None:continue
        for n in range(1,6):
            for chars in product('abc',repeat=n):
                word=''.join(chars)
                assert oracle.applicable_rules(word)==trial.applicable_rules(word)
                assert view(oracle.transcribe(word))==view(trial.transcribe(word))


@pytest.mark.parametrize('strategy',['correction','generalization'])
@pytest.mark.parametrize('workers',['1','2'])
@pytest.mark.parametrize('block',[True,False])
def test_report_equivalence(tmp_path,monkeypatch,strategy,workers,block):
    source='a -> b\nb -> c\nc -> c\nab -> a b / [ _ # trailing\n'
    w=workspace(tmp_path,source,'ab\ta b\ncab\tc a b\na\ta\nb\tb\ncc\tc c\n')
    before=w.unused_input_hashes()
    monkeypatch.setenv('SWEETG2P_RRA_WORKERS',workers)
    real=server.measure
    def checked(*args,**kw):
        result=real(*args,**kw)
        if kw.pop('rows',None) is not None:
            assert real(*args,**kw)==result
        return result
    monkeypatch.setattr(server,'measure',checked)
    def search():
        r=w.refine_rules(search=dict(strategy=strategy,max_candidates=None,max_context=4),
                         compatible_block=block)
        r.get('compatible_block',{}).pop('token',None)
        assert r['tested'] and r['candidates']
        return r
    monkeypatch.setenv('SWEETG2P_RRA_REFERENCE','1')
    ref=search()
    monkeypatch.delenv('SWEETG2P_RRA_REFERENCE')
    assert search()==ref
    assert w.unused_input_hashes()==before


def test_off_trace_support_and_renumbering(tmp_path):
    source='a -> a\nb -> b\nc -> c\nb -> b / [ _\nb -> c / _ a\nb -> b / [ _ a\n'
    w=workspace(tmp_path,source)
    e=w._fresh_engine(source)[0]
    entries=[('ba',[],1),('cc',[],2),('bc',[],3)]
    rows=BlockRows(e,entries,None)
    assert rows.initial[0]['status']=='OK'
    r={'line':6,'original':source.splitlines()[5],'replacement':'b -> b / [ _ aa','kind':'context'}
    text,mapping=build_source(source,[r])
    trial=server.compile_snapshot(e,text)
    cached=rows.next_rows(e,trial,6,mapping[6])
    assert cached[0]['status']=='CONFLICT'
    assert list(map(view,cached))==[view(trial.transcribe(x[0])) for x in entries]


def test_supporting_without_direct_application(tmp_path):
    # Mirrors the indirect support in portfolio. The final rule suppresses
    # line 4 but line 5 wins the source-order tie. Narrowing 6 must hurt.
    src='a -> a\nb -> b\nc -> c\nb -> c / a _\nb -> b / _ ]\nb -> b / ca _\n'
    w=workspace(tmp_path,src)
    e=w._fresh_engine(src)[0]
    entries=[('cab',list('cab'),1)]
    cache=BlockRows(e,entries,None)
    p=cache.initial[0]
    assert p['status']=='OK' and p['trace'][-1]['line']==5
    assert not any(t['line']==6 for t in p['trace'])
    trials=Trials(e,src,(entries,[p],[0],False))
    assert trials.matches(6)==(0,)
    new='b -> b / aca _'
    assert trials.replace(6,new,e._rules_by_line[6]).transcribe('cab')['status']=='CONFLICT'
    r={'line':6,'original':src.splitlines()[5],'replacement':new,'kind':'context'}
    text,mapping=build_source(src,[r])
    trial=server.compile_snapshot(e,text)
    assert cache.next_rows(e,trial,6,mapping[6])[0]['status']=='CONFLICT'


def test_reassignment_is_counted_and_excluded(tmp_path):
    source='ca -> c a / [ _ b\nca -> c a\nb -> b\na -> a\nc -> c\n'
    w=workspace(tmp_path,source,'caba\tc a b a\nbcab\tb c a b\n')
    opts=dict(strategy='generalization')
    report=w.refine_rules(search=opts)
    r=next(c for c in report['candidates'] if c['replacement']=='ca -> c a / _ b')
    assert r['neutral'] and r['reassignment_only'] and not r['safe']
    filtered=w.refine_rules(search=opts,compatible_block=True)
    assert filtered['reassignment_only_count']==report['reassignment_only_count']>=1
    assert filtered['compatible_block']['count']==0 and r not in filtered['candidates']
