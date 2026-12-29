"""One integrated read-only RRA job; real backend with Chromium bridge."""
import time
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect
from sweetg2p.server import create_app
from rra_support import project
from rra_support import fixture
from rra_support import launch,boot,open_rra,_bridge,close_snapshot


def make_correction(tmp_path):
    folder=project(tmp_path)/'project'
    (folder/'G2P_Rules.rlp').write_text('c -> s\ns -> s\nm -> s\na -> a\ne -> e\n', encoding="utf-8")
    return folder


def test_integrated_block_matches_legacy_preview_and_read_only(tmp_path):
    folder=make_correction(tmp_path);rules=folder/'G2P_Rules.rlp';original=rules.read_bytes()
    with TestClient(create_app(folder/'Project.cfg')) as client:
        initial=client.post('/api/rules/refine',json={}).json()
        proposals=[{k:c[k] for k in ('line','original','replacement','kind')} for c in initial['candidates'] if c['safe']]
        expected=client.post('/api/rules/refine/batch/compatible',json={'project':str(folder/'Project.cfg'),'input_hashes':initial['input_hashes'],'replacements':proposals}).json()
        job=client.post('/api/rules/refine/start',json={'compatible_block':True}).json()
        for _ in range(400):
            job=client.get('/api/rules/discover/status').json()
            if job['status']!='running':break
            time.sleep(.025)
        assert job['status']=='completed',job
        b=job['result']['compatible_block'];assert b['count']==2 and b['proposed_source']==expected['proposed_source'] and b['metrics']==expected['metrics']
        assert not b['risky'] and rules.read_bytes()==original
        assert client.post('/api/rules/refine/batch/apply',json={'project':str(folder/'Project.cfg'),'token':b['token']}).status_code==405
        assert rules.read_bytes()==original


@pytest.mark.parametrize('strategy',['correction','generalization'])
def test_copy_only_ui_persistence_and_stale_guard(tmp_path,strategy):
    if strategy=='correction':folder=make_correction(tmp_path)
    else:_,folder,_=fixture(tmp_path)
    rules=folder/'G2P_Rules.rlp';before=rules.read_bytes();gold=(folder/'Corpus.cps').read_bytes()
    with TestClient(create_app(folder/'Project.cfg')) as client,sync_playwright() as pw:
        browser=launch(pw)
        try:
            errors=[];calls=[];context=browser.new_context(viewport={'width':1440,'height':900})
            def bridge(req):calls.append(req['url']);return _bridge(client,req)
            p=boot(context,bridge,errors);open_rra(p);p.locator('#refinementStrategy').select_option(strategy)
            p.locator('#refinementAnalyze').click();expect(p.locator('#refinementStatus')).to_contain_text('Analysis complete. Compatible block:',timeout=30000)
            copy=p.locator('#refinementBlockCopy');expect(copy).to_be_enabled();assert p.locator('#refinementMode,#refinementBuildCompatible,#refinementBatchApply,[data-refinement-replace],#refinementBatchVerify').count()==0
            expect(p.locator('#ruleRefinementDialog .rra-advanced')).not_to_have_attribute('open','')
            expect(p.locator('#refinementBody .rra-impact-table')).to_be_visible();copy.click();expect(p.locator('#refinementStatus')).to_contain_text('Reviewed Rulipop copied');copied=p.evaluate('window.copied');assert 'Replaced by RRA' in copied
            assert rules.read_bytes()==before
            p.locator('[data-refinement-tab=excluded]').click();expect(p.locator('[data-refinement-tab=excluded]')).to_have_attribute('aria-pressed','true');p.locator('[data-refinement-tab=included]').click()
            p.locator('#ruleRefinementClose').click();open_rra(p);expect(p.locator('#refinementStatus')).to_contain_text('Retained analysis is current');expect(copy).to_be_enabled()
            p.locator('#refinementBody [data-refinement-line]').first.click();editor=p.locator('#sourceText');original=editor.input_value();editor.fill(original+'# draft\n');expect(copy).to_be_disabled()
            editor.fill(original);p.locator('#saveButton').evaluate('(el)=>el.click()');expect(p.locator('#refinementStatus')).to_contain_text('Retained analysis is current');expect(copy).to_be_enabled()
            storage=close_snapshot(p);p=boot(context,bridge,errors,storage);open_rra(p);copy=p.locator('#refinementBlockCopy');expect(copy).to_be_enabled();copy.click();expect(p.locator('#refinementStatus')).to_contain_text('Reviewed Rulipop copied');assert p.evaluate('window.copied')==copied
            rules.write_bytes(before+b'# external\n');p.evaluate('window.copied=null');copy.click();expect(p.locator('#refinementStatus')).to_contain_text('Results outdated');expect(copy).to_be_disabled();assert p.evaluate('window.copied') is None
            rules.write_bytes(before);p.locator('#refinementRecheck').click();expect(copy).to_be_enabled();assert calls.count('/api/rules/refine/start')==1 and not any('/batch/' in u for u in calls)
            assert rules.read_bytes()==before and (folder/'Corpus.cps').read_bytes()==gold and not errors,errors
            p.locator('#ruleRefinementDialog .rra-advanced summary').click();p.locator('#refinementClear').click();expect(copy).to_be_hidden();assert p.locator('#refinementBody .rra-proposal').count()==0
        finally:browser.close()


def test_integrated_progress_and_cancellation(tmp_path):
    from sweetg2p.server import Workspace
    folder=make_correction(tmp_path);w=Workspace(folder/'Project.cfg');before=w.unused_input_hashes();events=[]
    r=w.refine_rules(search={'mode':'standard'},compatible_block=True,on_progress=lambda *x:events.append(x))
    stages=[x[0] for x in events];assert 'completed' not in stages
    assert stages.index('testing')<stages.index('refinement_block')<stages.index('refinement_final')<stages.index('refinement_finished')
    assert r['compatible_block']['count']==2 and before==w.unused_input_hashes()
    for stop in ('refinement_block','refinement_final'):
        cancelled=False
        def progress(phase,*_):
            nonlocal cancelled
            if phase==stop:cancelled=True
        with pytest.raises(InterruptedError):w.refine_rules(search={'mode':'standard'},compatible_block=True,on_progress=progress,cancelled=lambda:cancelled)
        assert before==w.unused_input_hashes()


def test_empty_block(tmp_path):
    from sweetg2p.server import Workspace
    folder=make_correction(tmp_path)
    (folder/'G2P_Rules.rlp').write_text('c -> k\ns -> s\nm -> m\na -> a\ne -> e\n', encoding="utf-8")
    w=Workspace(folder/'Project.cfg');before=w.unused_input_hashes();r=w.refine_rules(search={'mode':'standard'},compatible_block=True)
    assert r['compatible_block']['count']==0 and not r['compatible_block'].get('proposed_source')
    assert before==w.unused_input_hashes()
