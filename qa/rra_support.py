"""Small synthetic projects and a Chromium bridge to the installed app."""
import os
from pathlib import Path
import shutil

import sweetg2p
from sweetg2p.server import Workspace

PACKAGE = Path(sweetg2p.__file__).resolve().parent


def launch(pw):
    return pw.chromium.launch(headless=True, executable_path=os.getenv('SWEETG2P_CHROMIUM'))


def project(tmp_path):
    target = tmp_path / 'Synthetic project'
    shutil.copytree(PACKAGE / 'template', target)
    folder = target / 'project'
    (folder / 'Graphemes.grp').write_text('a\nc\ne\nm\ns\n', encoding='utf8')
    (folder / 'Phonemes.phn').write_text('a\ne\nk\nm\ns\n', encoding='utf8')
    (folder / 'Corpus.cps').write_text('casa\tk a s a\nmesa\tm e s a\n', encoding='utf8')
    (folder / 'G2P_Rules.rlp').write_text('c -> k\ns -> s\nm -> m\na -> a\ne -> e\n', encoding='utf8')
    return target


def fixture(tmp_path, fallback='k', gold='k'):
    loc=project(tmp_path); folder=loc/'project'
    (folder/'Corpus.cps').write_text(f'casa\tk a s a\nmaca\tm a {gold} a\n', encoding="utf-8")
    (folder/'G2P_Rules.rlp').write_text(f'ca -> k a / [ _ # preserve\nc -> {fallback}\ns -> s\nm -> m\na -> a\n', encoding="utf-8")
    return loc,folder,Workspace(folder/'Project.cfg')

HTML=(PACKAGE/'static/index.html').read_text(encoding='utf8')
CSS=(PACKAGE/'static/styles.css').read_text(encoding='utf8')
JS=(PACKAGE/'static/app.js').read_text(encoding='utf8')
NOTES_CSS=(PACKAGE/'static/notes.css').read_text(encoding='utf8')
NOTES_JS=(PACKAGE/'static/notes.js').read_text(encoding='utf8')


def _bridge(client,req):
    resp=client.request(req.get('method','GET'),req['url'],content=req.get('body'),headers={'Content-Type':'application/json'})
    try:data=resp.json()
    except ValueError:data={}
    return {'status':resp.status_code,'data':data}

def boot(context, bridge, errors, storage=None):
    page=context.new_page()
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.expose_function('__bridge',bridge)
    page.set_content(HTML);page.add_style_tag(content=CSS);page.add_style_tag(content=NOTES_CSS)
    # The sandbox blocks navigation even to localhost. Use Chromium with a
    # storage implementation seeded from the preceding page's complete state.
    page.evaluate("""rows=>{const items=new Map(rows);window.__storage=items;Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem:k=>items.get(k)??null,setItem:(k,v)=>items.set(k,String(v)),removeItem:k=>items.delete(k)}});}""",storage or [])
    page.evaluate('''() => {window.fetch=async(url,opts={})=>{const r=await window.__bridge({url:String(url),method:opts.method||'GET',body:opts.body??null});return new Response(JSON.stringify(r.data),{status:r.status,headers:{'Content-Type':'application/json'}});};Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async t=>window.copied=t}});}''')
    page.add_script_tag(content=NOTES_JS);page.add_script_tag(content=JS)
    page.wait_for_function("document.getElementById('projectName').textContent !== 'Opening project…'")
    return page


def close_snapshot(page):
    storage=page.evaluate("Array.from(window.__storage.entries())");page.close();return storage


def open_rra(page):
    page.locator('#openRuleRefinement').evaluate('(el)=>el.click()')
    return page.locator('#refinementBody .discovery-card').first
