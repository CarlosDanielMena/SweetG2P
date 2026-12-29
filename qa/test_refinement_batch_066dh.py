import pytest
from fastapi.testclient import TestClient
from sweetg2p.server import create_app
from sweetg2p.refinement_batch import build_source
from rra_support import fixture
from rra_support import project


def request(client,folder,report,cs):
    return {'project':str((folder/'Project.cfg').resolve()),'input_hashes':report['input_hashes'],'replacements':cs}


def action(data,p,allow=False):
    return {'project':data['project'],'token':p['token'],'allow_risk':allow}


def test_format_and_duplicate():
    cs=[dict(line=2,original='ea -> ɛ / thr _ d',replacement='ea -> ɛ / _ d',kind='generalization')]
    source='th -> θ\nea -> ɛ / thr _ d\noo -> uː\n'
    assert build_source(source,cs)[0]=='th -> θ\n\n# ea -> ɛ / thr _ d # Replaced by RRA — Context Generalization\nea -> ɛ / _ d\n\noo -> uː\n'
    with pytest.raises(ValueError):build_source(source,cs*2)
    with pytest.raises(ValueError):build_source(source,[dict(cs[0],line=1)])


def test_preview_copy_apply_and_stale_token(tmp_path):
    _,folder,_=fixture(tmp_path);rules=folder/'G2P_Rules.rlp';original=rules.read_bytes();gold=(folder/'Corpus.cps').read_bytes()
    with TestClient(create_app(folder/'Project.cfg')) as c:
        r=c.post('/api/rules/refine',json={'strategy':'generalization'}).json();data=request(c,folder,r,[r['candidates'][0]])
        p=c.post('/api/rules/refine/batch/preview',json=data);assert p.status_code==200,p.text;p=p.json()
        assert not p['risky'] and p['new_exact_evidence']=={'1':['maca']} and p['before']==p['after']
        a=action(data,p);assert c.post('/api/rules/refine/batch/copy',json=a).json()['proposed_source']==p['proposed_source'];assert rules.read_bytes()==original
        apply='/api/rules/refine/batch/apply'
        copy='/api/rules/refine/batch/copy'
        assert c.post(apply,json=a).status_code==405
        assert rules.read_bytes()==original
        external=original+b'# external\n'
        rules.write_bytes(external)
        assert c.post(copy,json=a).status_code==409
        assert c.post(apply,json=a).status_code==405
        assert c.post('/api/rules/refine/batch/preview',json=data).status_code==409
        assert rules.read_bytes()==external
        assert (folder/'Corpus.cps').read_bytes()==gold
        assert not list(folder.parent.rglob('*.bak'))


def test_joint_evaluation_and_risk(tmp_path):
    folder=project(tmp_path)/'project';rules=folder/'G2P_Rules.rlp';rules.write_text('c -> s\ns -> s\nm -> s\na -> a\ne -> e\n', encoding="utf-8")
    with TestClient(create_app(folder/'Project.cfg')) as c:
        original=rules.read_bytes()
        r=c.post('/api/rules/refine',json={}).json()
        # Two independent replacements fix different words; combined must be measured.
        cs=[next(x for x in r['candidates'] if x['line']==1 and x['replacement']=='c -> k'),next(x for x in r['candidates'] if x['line']==3 and x['replacement']=='m -> m')]
        data=request(c,folder,r,cs);p=c.post('/api/rules/refine/batch/preview',json=data);assert p.status_code==200,p.text;p=p.json()
        assert p['count']==2 and p['after']['correct']==2 and p['metrics']['gain']==2 and not p['risky']
        assert c.post('/api/rules/refine/batch/preview',json={**data,'replacements':[cs[0],cs[0]]}).status_code==400
        assert c.post('/api/rules/refine/batch/copy',json=action(data,p)).status_code==409
        # Explicitly verify a bad replacement and require risk acknowledgment.
        bad={**cs[0],'replacement':'c -> m'};p=c.post('/api/rules/refine/batch/preview',json={**data,'replacements':[bad]}).json();assert p['risky']
        assert c.post('/api/rules/refine/batch/copy',json=action(data,p)).status_code==422
        assert c.post('/api/rules/refine/batch/apply',json=action(data,p)).status_code==405
        assert c.post('/api/rules/refine/batch/apply',json=action(data,p,True)).status_code==405
        accepted=c.post('/api/rules/refine/batch/copy',json=action(data,p,True))
        assert accepted.status_code==200 and accepted.json()['proposed_source']==p['proposed_source']
        assert rules.read_bytes()==original


def test_interaction_not_additive(tmp_path):
    folder=project(tmp_path)/'project';rules=folder/'G2P_Rules.rlp';rules.write_text('c -> k\ns -> s\nm -> m\na -> a\ne -> e\n', encoding="utf-8")
    (folder/'Corpus.cps').write_text('casa\tk a s a\nmeme\tm e m e\n', encoding="utf-8")
    with TestClient(create_app(folder/'Project.cfg')) as c:
        r=c.post('/api/rules/refine',json={}).json()
        # Individually either change spoils the same word. Joint regression is one, not two.
        cs=[dict(line=1,original='c -> k',replacement='c -> s',kind='output'),dict(line=4,original='a -> a',replacement='a -> e',kind='output')]
        p=c.post('/api/rules/refine/batch/preview',json=request(c,folder,r,cs)).json()
        assert p['metrics']['regressions']==1 and p['after']['correct']==1 and p['risky']


def test_line_map_tracks_inserted_comments_and_blank_lines():
    src='th -> θ\nea -> ɛ / thr _ d\noo -> uː\nu -> ʌ / j _ dge\ne -> ɛ\n'
    mapping={}
    replacements=[dict(line=2,original='ea -> ɛ / thr _ d',replacement='ea -> ɛ / _ d',kind='generalization'),dict(line=4,original='u -> ʌ / j _ dge',replacement='u -> ʌ / _ d',kind='generalization')]
    out,replaced=build_source(src,replacements,line_map=mapping)
    assert set(mapping)=={1,3,5}
    assert all(out.splitlines()[new-1]==src.splitlines()[old-1] for old,new in mapping.items())
    assert all(out.splitlines()[replaced[r['line']]-1]==r['replacement'] for r in replacements)
