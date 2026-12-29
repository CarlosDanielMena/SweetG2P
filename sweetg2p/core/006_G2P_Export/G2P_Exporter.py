#-*- coding: utf-8 -*- 
########################################################################
#G2P_Exporter.py
#Author: Carlos Daniel Hernández Mena
#Date: 2 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage: $ python3 G2P_Exporter.py --project ../Project_Files/Project.cfg
#Purpose: Export a standalone, deterministic, offline G2P ZIP (stage 006).
#Dependencies: Python 3 standard library and stages 001, 003, 004.
########################################################################
#IMPORTS
########################################################################
import argparse
import datetime
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / '001_Corpus_Validation'))
sys.path.insert(0, str(ROOT / '003_G2P_Rule_Format'))
sys.path.insert(0, str(ROOT / '004_G2P_Rule_Engine'))

from config_loader import ConfigurationError, project_path, read_inventory, validate_empty_symbol
from Rule_Parser import load_project, RLSValidator
from G2P_Engine import load_lexicon


class ExportError(ValueError):
	pass
#ENDCLASS


def digest(data):
	return hashlib.sha256(data).hexdigest()
#ENDDEF


def slugify(name):
	text = unicodedata.normalize('NFKD',name)
	value = ''.join(c.lower() if c.isascii() and c.isalnum() else '-' for c in text)
	return re.sub('-+','-',value).strip('-')[:48] or 'g2p-project'
#ENDDEF


def valid_source(settings, paths):
	# Project paths have already been resolved safely by load_project().
	graphemes = read_inventory(paths['GRAPHEMES_FILE'],'Graphemes.grp',single_character=True)
	phonemes = read_inventory(paths['PHONEMES_FILE'],'Phonemes.phn')
	validate_empty_symbol(settings['EMPTY_SYMBOL'], phonemes)
	rules_file = paths['G2P_RULES_FILE']
	if not rules_file.is_file():
		raise ExportError('Missing G2P_Rules.rls: {}'.format(rules_file))
	#ENDIF
	validator = RLSValidator(rules_file.read_text(encoding='utf-8-sig'),graphemes,phonemes,settings['EMPTY_SYMBOL'])
	valid = validator.validate()
	errors = [d for d in validator.diagnostics if d.severity=='ERROR']
	if not valid:
		return None, ['{}:{} {}: {}'.format(rules_file.name,d.line,d.code,d.message) for d in errors]
	#ENDIF
	lexicon, lines, diagnostics = load_lexicon(paths['LEXICAL_EXCEPTIONS_FILE'],graphemes,phonemes,settings['EMPTY_SYMBOL'])
	lex_errors = ['{}:{} {}: {}'.format('Lexical_Exceptions.lst',d['line'],d['code'],d['message']) for d in diagnostics if d['severity']=='ERROR']
	if lex_errors:
		return None,lex_errors
	#ENDIF
	files = {}
	for name,key in [('G2P_Rules.rls','G2P_RULES_FILE'),('Graphemes.grp','GRAPHEMES_FILE'),
		('Phonemes.phn','PHONEMES_FILE'),('Lexical_Exceptions.lst','LEXICAL_EXCEPTIONS_FILE')]:
		files['linguistic/'+name]=paths[key].read_bytes()
	#ENDFOR
	files['transcribe.py']=(ROOT / '006_G2P_Export' / 'Runtime_Transcriber.py').read_bytes()
	for stage,source in [('001_Corpus_Validation','config_loader.py'),('003_G2P_Rule_Format','Rule_Parser.py'),
		('004_G2P_Rule_Engine','G2P_Engine.py')]:
		files['runtime/'+stage+'/'+source]=(ROOT/stage/source).read_bytes()
	#ENDFOR
	files['README.txt']=('''STANDALONE DETERMINISTIC G2P\n=======================================\n\nThis archive contains four linguistic input files and a Python 3 command-line\ntranscriber. It does NOT contain or require a training corpus, EM models,\ntraining outputs, project configuration, or an installed Python package.\nOnly the Python 3 standard library is required.\n\nQUICK START\n-----------\nExtract this ZIP anywhere on Linux, Windows or macOS. From the extracted\nstandalone_g2p directory:\n\n  python3 transcribe.py --verify-only\n  python3 transcribe.py --word méxico\n  python3 transcribe.py --word méxico --word ruido\n  python3 transcribe.py --input words.txt --format tsv --output output.tsv\n  python3 transcribe.py --sentence "hola mundo"\n  python3 transcribe.py --sentence-input sentences.txt --format tsv --output sentences.tsv\n  python3 transcribe.py --sentence "hola mundo" --sentence-mode joined\n  python3 transcribe.py --sentence "hola mundo" --sentence-mode joined --show-word-boundaries\n  python3 transcribe.py --sentence-input sentences.txt --sentence-mode joined --format jsonl\n  python3 transcribe.py --help\n\nOn Windows, use `py transcribe.py` if `python3` is not the command name.\nWord input files contain one orthographic word per line, UTF-8 encoding.\nSentence files contain one lowercase normalized sentence per line, without\npunctuation (empty lines and full-line # comments are ignored). Sentence words\nare transcribed independently (default --sentence-mode words), preserving\nboundaries as " | " in plain/TSV and nested word records in JSONL. Lexical\nexceptions apply per word. With --sentence-mode joined, spelling spaces are\nremoved BEFORE transcribing: "hola mundo" becomes "holamundo" and is sent\nto the G2P engine ONCE, as a single word. By default, joined output has no\nword boundaries. Add --show-word-boundaries to display " | " between original\nwords WHEN the chosen G2P rule trace has an unambiguous correspondence to each\nword. The engine still transcribes the joined string only once. If a chosen\nrule consumes letters from both sides of an original word boundary, or if a\nwhole-string lexical exception has no alignment, the full original joined\ntranscription is still given WITHOUT a guessed division and a clear note.\nJSONL and TSV retain the raw phonemes plus optional alignment metadata.\nIn joined mode, lexical exceptions apply only to the whole joined string,\nand [ ] Rulipop word boundaries refer to the entire joined string. This\nis an experimental choice useful for some TTS pipelines, not a claim of\nlinguistically correct cross-word phonology or prosody. Compare both modes.\nAn uncovered/conflicting word or joined string makes the sentence INCOMPLETE\nand exits with 1; missing phonemes are never guessed. Word and sentence input\nmodes cannot mix. --sentence-mode joined requires sentence input.\nFormats: plain (default), tsv, jsonl.\nExit codes: 0 all words transcribed, 1 some words failed, 2 invalid bundle/input.\nThe engine emits no guessed pronunciation for uncovered/conflicting words.\n\nLINGUISTIC FILES\n----------------\n  linguistic/G2P_Rules.rls\n  linguistic/Graphemes.grp\n  linguistic/Phonemes.phn\n  linguistic/Lexical_Exceptions.lst\n\nLexical exceptions override rule outputs. This release supports ONE canonical\npronunciation per lexical exception; alternatives remain a future feature.\nThe rule engine is deterministic: left-to-right, longest-match with complete\npath backtracking, context specificity and explicit FORBID constraints.\n\nINTEGRITY\n---------\nmanifest.json records SHA-256 checksums of all distributed code and linguistic\nfiles. The CLI checks these before running, to avoid treating an edited export\nas the validated snapshot. Make linguistic edits in the original project and\nre-run stage 006; do not edit this export directly.\n\nWARNING: A valid export does not imply full linguistic coverage or accuracy.\nNo reference corpus is included, so this standalone CLI cannot report PER/WER.\n''').encode('utf-8')
	stats = {'empty_symbol': settings['EMPTY_SYMBOL'],
		'project':settings.get('PROJECT_NAME','Unnamed G2P project'),
		'language':settings.get('PROJECT_LANGUAGE',''),
		'categories':len(validator.categories),
		'mapping_rules':sum(r['kind']=='MAP' for r in validator.rules),
		'forbidden_mappings':sum(r['kind']=='FORBID' for r in validator.rules),
		'lexical_exceptions':len(lexicon),
		'validation_warnings':len([d for d in validator.diagnostics if d.severity=='WARNING']) + len([d for d in diagnostics if d['severity']=='WARNING'])}
	warnings = ['{}:{} {}: {}'.format(rules_file.name,d.line,d.code,d.message) for d in validator.diagnostics if d.severity=='WARNING']
	warnings += ['Lexical_Exceptions.lst:{} {}: {}'.format(d['line'],d['code'],d['message']) for d in diagnostics if d['severity']=='WARNING']
	return (files,stats,warnings),[]
#ENDDEF


def make_zip(files,stats,destination):
	manifest={'format_version':1,'project':stats['project'],'language':stats['language'],
		'empty_symbol':stats['empty_symbol'],
		'linguistic_counts':{key:stats[key] for key in ('categories','mapping_rules','forbidden_mappings','lexical_exceptions')},
		'files':{name:digest(data) for name,data in sorted(files.items())}}
	all_files=dict(files)
	all_files['manifest.json']=(json.dumps(manifest,indent=2,sort_keys=True,ensure_ascii=False)+'\n').encode('utf-8')
	destination.parent.mkdir(parents=True,exist_ok=True)
	with tempfile.NamedTemporaryFile(prefix='.export006_',suffix='.zip',dir=str(destination.parent),delete=False) as tmp:
		tmp_path=Path(tmp.name)
	#ENDWITH
	try:
		with zipfile.ZipFile(tmp_path,'w') as archive:
			for name in sorted(all_files):
				item=zipfile.ZipInfo('standalone_g2p/'+name,date_time=(1980,1,1,0,0,0))
				item.compress_type=zipfile.ZIP_DEFLATED
				item.external_attr=0o644 << 16
				archive.writestr(item,all_files[name],compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
			#ENDFOR
		#ENDWITH
		with zipfile.ZipFile(tmp_path,'r') as archive:
			if archive.testzip() is not None:
				raise ExportError('ZIP CRC validation failed.')
			#ENDIF
		os.replace(tmp_path,destination)
	finally:
		if tmp_path.exists():
			tmp_path.unlink()
		#ENDIF
	#ENDTRY
	return manifest
#ENDDEF


def link(from_dir,to_file):
	return quote(os.path.relpath(str(to_file),str(from_dir)).replace('\\','/'),safe='/.-_')
#ENDDEF


def render_report(title,valid,stats,errors,output_path,manifest_path,report_path):
	e= lambda value: html.escape(str(value),quote=True)
	status='READY' if valid else 'BLOCKED'
	stat_html=''.join('<div class="metric"><strong>{}</strong><span>{}</span></div>'.format(e(value),e(label)) for label,value in [
		('Mapping rules',stats.get('mapping_rules','—')),('FORBID',stats.get('forbidden_mappings','—')),
		('Categories',stats.get('categories','—')),('Exceptions',stats.get('lexical_exceptions','—')),
		('Warnings',stats.get('validation_warnings','—'))])
	diagnostics=''.join('<li>{}</li>'.format(e(err)) for err in errors) or '<li>No structural errors.</li>'
	links=('<a href="{}">Standalone ZIP</a> · <a href="{}">Export manifest</a>'.format(link(report_path.parent,output_path),link(report_path.parent,manifest_path)) if valid else 'Export withheld because validation failed.')
	return '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>G2P · Standalone Export</title><style>
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.6 system-ui,-apple-system,Segoe UI,sans-serif;background:#f7f9fc;color:#24344c}}
header{{background:#162a46;color:#fff;padding:30px max(24px,calc((100vw - 980px)/2))}}
main{{max-width:980px;padding:24px 18px 55px;margin:0 auto}}section{{background:#fff;border:1px solid #dde5ee;border-radius:12px;padding:23px;margin-bottom:18px}}
h1{{margin:0;font-size:27px}}h2{{margin:0 0 12px;font-size:19px}}.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:10px}}
.metric{{border:1px solid #e1e9f2;border-radius:10px;background:#f7faff;padding:16px}}.metric strong{{display:block;font-size:23px}}
.metric span{{color:#5a6b80}}.status{{font-weight:700;color:#117244}}.status.bad{{color:#b02b2b}}a{{color:#135fa0}}code{{background:#f3f6f9;padding:2px 5px}}li{{margin:4px 0}}
</style></head><body><header><h1>G2P · Standalone Export</h1><p>{title}</p></header><main>
<section><h2>Export status</h2><p class="status {bad}">{status}</p><div class="metrics">{stats}</div>
<p>Independent of EM, training corpora, development history and project configuration.</p></section>
<section><h2>Package</h2><p>{links}</p><p>Extract anywhere, then run <code>python3 transcribe.py --verify-only</code> and <code>python3 transcribe.py --word WORD</code>.</p></section>
<section><h2>Diagnostics</h2><ul>{diagnostics}</ul></section>
<section><h2>Important limitation</h2><p>This exporter validates the rule files and the lexicon. It does not certify linguistic accuracy or full-word coverage. Lexical variants are not yet supported.</p></section></main></body></html>'''.format(
		title=e(title),bad='' if valid else 'bad',status=status,stats=stat_html,links=links,diagnostics=diagnostics)
#ENDDEF


def export_project(project_file):
	settings,paths=load_project(project_file)
	# Resolve the linguistic base from Project.cfg, not from process cwd.
	from config_loader import resolve_base
	base=resolve_base(project_file,settings['PROJECT_BASE_DIR'])
	paths['LEXICAL_EXCEPTIONS_FILE']=project_path(base,settings.get('LEXICAL_EXCEPTIONS_FILE'),'LEXICAL_EXCEPTIONS_FILE')
	project_name=settings.get('PROJECT_NAME','Unnamed G2P project')
	slug=slugify(project_name)
	outdir=paths['G2P_RESULTS_DIR']/'export'
	report_dir=paths['REPORTS_DIR']/'g2p'/'export'
	log_dir=paths['LOGS_DIR']/'g2p'
	archive_path=outdir/('g2p_'+slug+'_standalone.zip')
	manifest_path=outdir/'export_manifest.json'
	report_path=report_dir/'index.html'
	log_dir.mkdir(parents=True,exist_ok=True)
	outdir.mkdir(parents=True,exist_ok=True)
	report_dir.mkdir(parents=True,exist_ok=True)
	try:
		validated, errors = valid_source(settings,paths)
	except (ConfigurationError, ExportError, OSError, UnicodeError) as error:
		validated=None
		errors=[str(error)]
	#ENDTRY
	if validated is None:
		for artifact in (archive_path,manifest_path):
			if artifact.exists():
				artifact.unlink()
			#ENDIF
		#ENDFOR
		stats={}
		valid=False
	else:
		files,stats,warnings=validated
		manifest=make_zip(files,stats,archive_path)
		manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8')
		valid=True
		errors = warnings
	#ENDIF
	report_path.write_text(render_report(project_name,valid,stats,errors,archive_path,manifest_path,report_path),encoding='utf-8')
	stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
	log_file=log_dir/('export_'+stamp+'.log')
	message='\n'.join(['G2P export: {}'.format('READY' if valid else 'BLOCKED'),
		'Project: {}'.format(project_name),
		'Mapping rules: {}'.format(stats.get('mapping_rules','n/a')),
		'Lexical exceptions: {}'.format(stats.get('lexical_exceptions','n/a'))] + errors +
		['Package: {}'.format(archive_path) if valid else 'Package: not created',
		'HTML report: {}'.format(report_path)])
	log_file.write_text(message+'\n',encoding='utf-8')
	return valid,archive_path,report_path,manifest_path,message
#ENDDEF


def main(argv=None):
	parser=argparse.ArgumentParser(description='Export a standalone offline deterministic G2P without training files.')
	parser.add_argument('--project',default=str(ROOT/'Project_Files'/'Project.cfg'))
	args=parser.parse_args(argv)
	try:
		valid,archive,report,manifest,message=export_project(args.project)
	except (ConfigurationError, ExportError, OSError, ValueError) as error:
		print('ERROR: {}'.format(error),file=sys.stderr)
		return 2
	#ENDTRY
	print(message)
	return 0 if valid else 1
#ENDDEF


if __name__=='__main__':
	sys.exit(main())
#ENDIF
