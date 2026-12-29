"""Exercise package data from a fresh workspace, including paths with spaces."""
import io
import os
from pathlib import Path
import subprocess
import sys
import zipfile
import pytest
from fastapi.testclient import TestClient
from sweetg2p import __version__
from sweetg2p.server import create_app, _write_performance


def test_offline_launch_and_project(tmp_path, monkeypatch):
	monkeypatch.chdir(tmp_path)
	monkeypatch.setenv('SWEETG2P_LOG_DIR', str(tmp_path/'logs'))
	monkeypatch.setenv('SWEETG2P_EM_WORKERS','1')
	_write_performance('rda', {'workers': 1})
	assert (tmp_path/'logs/rda_performance.jsonl').is_file()
	app = create_app()
	blank = app.state.workspace.project_file
	with TestClient(app) as client:
		assert 'LOCAL · '+__version__ in client.get('/').text
		assert client.get('/static/sweetg2p-icon.png').content.startswith(b'\x89PNG')
		assert client.get('/',headers={'origin':'https://example.org'}).status_code==403
		assert client.get('/',headers={'host':'example.org'}).status_code==403
		r = client.post('/api/project/new',json={'name':'Prueba á','parent_directory':str(tmp_path)})
		assert r.status_code==200,r.text
		entry=Path(r.json()['entry'])
		project=Path(r.json()['path']).parent
		for name,text in {'Corpus.cps':'ca\tk a\nco\tk o\n','Graphemes.grp':'a\nc\no\n','Phonemes.phn':'a\nk\no\n','G2P_Rules.rlp':'a -> a\nc -> k\no -> o\n'}.items():
			(project/name).write_text(text,encoding='utf-8')
		for endpoint in ('/api/corpus/analyze','/api/em/train','/api/run'):
			r=client.post(endpoint)
			assert r.status_code==200,r.text
		assert r.json()['metrics']['correct']==2
		export=client.post('/api/export/g2p')
		assert export.status_code==200,export.text
		with zipfile.ZipFile(io.BytesIO(export.content)) as z:
			assert z.testzip() is None
			assert 'standalone_g2p/transcribe.py' in z.namelist()
	assert not blank.exists()
	with TestClient(create_app(entry)) as client:
		assert client.post('/api/run').json()['metrics']['correct']==2


@pytest.mark.skipif(not sys.platform.startswith('linux'),reason='Linux desktop')
def test_menu_entry(tmp_path,monkeypatch):
	from sweetg2p.shortcut import install
	monkeypatch.setenv('XDG_DATA_HOME',str(tmp_path))
	entry=install()
	assert install()==entry
	assert sys.executable in entry.read_text(encoding="utf-8")
	entry.write_text('local customizations', encoding="utf-8")
	with pytest.raises(FileExistsError):
		install()


def test_module_launch(tmp_path):
	r=subprocess.run([sys.executable,'-m','sweetg2p','--version'],capture_output=True,text=True)
	assert r.returncode==0 and __version__ in r.stdout
