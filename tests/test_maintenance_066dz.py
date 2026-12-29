"""Differential tests against ordinary RuleEngine and full Rulipop validation."""
from copy import deepcopy
from itertools import product
import pytest
from test_refinement_066dy import workspace, view, SOURCE
from sweetg2p.maintenance import (_DeletionView, _edit_engine, compile_snapshot,
                                  deactivate, merge_groups, merged_block, signature,
                                  without)


def test_filtered_graph_matches_rebuild(tmp_path):
    src = SOURCE + 'bc -> ∅\n'
    engine, errors = workspace(tmp_path,src)._fresh_engine(src)
    assert engine, errors
    engine.lexicon['bcc']=['a']
    engine.lexicon_lines['bcc']=1
    words = [''.join(t) for n in range(1,5) for t in product('abc',repeat=n)]
    graph = {w:engine.applicable_rules(w) for w in words}
    removed=set()
    cumulative=engine
    for r in engine.mapping_rules:
        line=r['line']
        removed.add(line)
        cumulative=without(cumulative,line)
        for lines, expected in (({line},without(engine,line)),(removed,cumulative)):
            trial=_DeletionView(engine,lines,graph.__getitem__)
            for w in words:
                assert view(trial.transcribe(w))==view(expected.transcribe(w))


def test_off_trace_support(tmp_path):
    src='a -> a\nb -> b\nc -> c\nb -> c / a _\nb -> b / _ ]\nb -> b / ca _\n'
    engine,errors=workspace(tmp_path,src)._fresh_engine(src)
    assert engine,errors
    word='cab'
    row=engine.transcribe(word)
    assert row['status']=='OK' and 6 not in [r['line'] for r in row['trace']]
    trial=_DeletionView(engine,{6},engine.applicable_rules)
    assert trial.transcribe(word)['status']=='CONFLICT'


@pytest.mark.parametrize('newline',['\n','\r\n'])
def test_append_and_merge(tmp_path,newline):
    src=(SOURCE+'b -> c / _ a\nb -> c / _ b').replace('\n',newline)
    engine,errors=workspace(tmp_path,src)._fresh_engine(src)
    assert engine,errors
    snapshot=deepcopy(engine.compiled)
    cases=[({2},['a -> b / [ _ a']), (set(),['a -> a']),
           (set(),['b -> a / _ {V}']), (set(),['b -> c / _ {MISSING}'])]
    for key,slots in merge_groups(engine):
        cases.append((slots,merged_block(engine,key,slots,src.splitlines())))
    assert len(cases)>4
    for removed,block in cases:
        text=deactivate(src,removed,'Changed',block)
        actual=_edit_engine(engine,removed,block,text)
        expected=compile_snapshot(engine,text)
        assert (actual is None)==(expected is None)
        if expected:
            assert actual.compiled==expected.compiled
    assert engine.compiled==snapshot
