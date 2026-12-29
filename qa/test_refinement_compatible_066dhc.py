from fastapi.testclient import TestClient
from sweetg2p.server import create_app
from rra_support import project
from test_refinement_batch_066dh import request, action
from playwright.sync_api import sync_playwright, expect
from rra_support import launch,boot,open_rra,_bridge,close_snapshot


def test_greedy_block_and_stale_guard(tmp_path):
    folder=project(tmp_path)/'project';rules=folder/'G2P_Rules.rlp'
    rules.write_text('c -> s\ns -> s\nm -> s\na -> a\ne -> e\n', encoding="utf-8");original=rules.read_bytes()
    with TestClient(create_app(folder/'Project.cfg')) as client:
        r=client.post('/api/rules/refine',json={}).json()
        a=next(x for x in r['candidates'] if x['line']==1 and x['replacement']=='c -> k')
        b=next(x for x in r['candidates'] if x['line']==3 and x['replacement']=='m -> m')
        bad=dict(b,replacement='m -> k')
        data=request(client,folder,r,[a,a,bad,b])
        response=client.post('/api/rules/refine/batch/compatible',json=data);assert response.status_code==200,response.text
        p=response.json();assert p['included']==[0,3] and [x['index'] for x in p['excluded']]==[1,2]
        assert p['count']==2 and not p['risky'] and p['after']['correct']==2
        assert rules.read_bytes()==original
        assert client.post('/api/rules/refine/batch/copy',json=action(data,p)).json()['proposed_source']==p['proposed_source']
        rules.write_bytes(original+b'# external\n')
        assert client.post('/api/rules/refine/batch/copy',json=action(data,p)).status_code==409
        assert client.post('/api/rules/refine/batch/apply',json=action(data,p)).status_code==405
        assert rules.read_bytes()==original+b'# external\n'
        rules.write_bytes(original)
        assert client.post('/api/rules/refine/batch/apply',json=action(data,p)).status_code==405
        copied=client.post('/api/rules/refine/batch/copy',json=action(data,p)).json()['proposed_source']
        assert copied==p['proposed_source'] and copied.count('Replaced by RRA')==2
        assert rules.read_bytes()==original


def test_automatic_block_and_stable_queue(tmp_path):
    folder=project(tmp_path)/'project';rules=folder/'G2P_Rules.rlp'
    rules.write_text('c -> s\ns -> s\nm -> s\na -> a\ne -> e\n', encoding="utf-8");original=rules.read_bytes()
    with TestClient(create_app(folder/'Project.cfg')) as client,sync_playwright() as pw:
        browser=launch(pw)
        try:
            errors=[];calls=[];context=browser.new_context(viewport={'width':1440,'height':900})
            def bridge(r):calls.append(r['url']);return _bridge(client,r)
            page=boot(context,bridge,errors);open_rra(page)
            page.locator('#refinementAnalyze').click()
            expect(page.locator('#refinementStatus')).to_contain_text('Compatible block: 2',timeout=20000)
            assert rules.read_bytes()==original
            page.locator('#refinementBlockCopy').click();expect(page.locator('#refinementStatus')).to_contain_text('Reviewed Rulipop copied')
            assert page.evaluate('window.copied').count('Replaced by RRA')==2 and rules.read_bytes()==original
            copied=page.evaluate('window.copied')
            cards=page.locator('#refinementBody .rra-proposal')
            expect(cards).to_have_count(2)
            titles=cards.locator('h3').all_inner_texts()
            assert titles[0].startswith('#1') and all('Included' in t for t in titles)
            assert page.locator('#refinementBatchApply,[data-refinement-replace]').count()==0
            page.locator('#ruleRefinementClose').click()
            page.locator('#runButton').click()
            expect(page.locator('#runButton')).to_be_enabled(timeout=20000)
            open_rra(page)
            expect(page.locator('#refinementStatus')).to_contain_text('Retained analysis is current')
            expect(cards).to_have_count(2)
            assert cards.locator('h3').all_inner_texts()==titles
            page.evaluate('window.copied=null')
            page.locator('#refinementBlockCopy').click()
            page.wait_for_function('window.copied !== null')
            assert page.evaluate('window.copied')==copied and rules.read_bytes()==original
            assert not any('/batch/apply' in u for u in calls)
            assert calls.count('/api/rules/refine/start')==1 and not errors,errors
        finally:browser.close()
