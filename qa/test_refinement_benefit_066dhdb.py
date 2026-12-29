from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect
from sweetg2p.server import Workspace, create_app
from rra_support import fixture
from rra_support import launch,boot,open_rra,_bridge


def reassignment_fixture(tmp_path):
    _,folder,_=fixture(tmp_path)
    (folder/'Corpus.cps').write_text('casa\tk a s a\nmcas\tm k a s\n', encoding="utf-8")
    (folder/'G2P_Rules.rlp').write_text('ca -> k a / [ _ s\nca -> k a\ns -> s\nm -> m\na -> a\n', encoding="utf-8")
    return folder


def test_omit_same_mapping_neutral_candidate(tmp_path):
    folder=reassignment_fixture(tmp_path); w=Workspace(folder/'Project.cfg');before=w.unused_input_hashes()
    r=w.refine_rules(search={'strategy':'generalization'},compatible_block=True)
    assert r['candidates']==[] and r['reassignment_only_count']==1
    diagnostic=w.refine_rules(search={'strategy':'generalization'},compatible_block=False)
    c=next(c for c in diagnostic['candidates'] if c['replacement']=='ca -> k a / _ s')
    assert c['neutral'] and c['reassignment_only'] and not c['safe']
    assert c['exact_application_sites']==c['reassigned_application_sites']==1 and c['new_mapping_words']==0
    assert r['reassignment_only_count']>=1 and r['compatible_block']['count']==0
    # A direct compatible-block request cannot bypass the new step policy.
    with TestClient(create_app(folder/'Project.cfg')) as client:
        b=client.post('/api/rules/refine/batch/compatible',json={'project':str(folder/'Project.cfg'),'input_hashes':before,'replacements':[{k:c[k] for k in ('line','original','replacement','kind')}]})
        assert b.status_code==200 and b.json()['count']==0,b.text
    assert before==w.unused_input_hashes()


def test_preserve_neutral_new_segmentation_and_gain(tmp_path):
    _,folder,w=fixture(tmp_path);r=w.refine_rules(search={'strategy':'generalization'},compatible_block=True)
    c=r['candidates'][0];assert c['safe'] and c['neutral'] and c['new_mapping_words']==1 and c['reassigned_application_sites']==0
    assert r['compatible_block']['count']==1
    (folder/'G2P_Rules.rlp').write_text((folder/'G2P_Rules.rlp').read_text(encoding="utf-8").replace('c -> k','c -> s'), encoding="utf-8")
    r=w.refine_rules(search={'strategy':'generalization'},compatible_block=True)
    assert r['candidates'][0]['gain']==1 and r['compatible_block']['count']==1


def test_visible_clear_and_benefit(tmp_path):
    _,folder,_=fixture(tmp_path);rules=folder/'G2P_Rules.rlp';original=rules.read_bytes()
    with TestClient(create_app(folder/'Project.cfg')) as client,sync_playwright() as pw:
        browser=launch(pw)
        try:
            errors=[];context=browser.new_context(viewport={'width':1440,'height':900});p=boot(context,lambda req:_bridge(client,req),errors);open_rra(p)
            clear=p.locator('#refinementClear');expect(clear).to_be_visible();expect(clear).to_be_disabled();expect(p.locator('#ruleRefinementDialog .rra-advanced')).not_to_have_attribute('open','')
            p.locator('#refinementStrategy').select_option('generalization');p.locator('#refinementAnalyze').click()
            expect(p.locator('#refinementStatus')).to_contain_text('Compatible block: 1',timeout=30000)
            benefit=p.locator('#refinementBody .rra-benefit');expect(benefit).to_contain_text('Structural generalization');expect(benefit).to_contain_text('predictions unchanged');expect(benefit).to_contain_text('0 newly correct words');expect(benefit).to_contain_text('Jointly verified: 1 GOLD words');expect(clear).to_be_enabled();clear.click();expect(p.locator('#refinementBlockCopy')).to_be_hidden();expect(clear).to_be_disabled();assert rules.read_bytes()==original and not errors,errors
        finally:browser.close()
