#-*- coding: utf-8 -*- 
########################################################################
#G2P_Development.py
#Author: Carlos Daniel Hernández Mena
#Date: 2 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage: $ python3 G2P_Development.py --project ../Project_Files/Project.cfg
#Purpose: Read-only linguistic development dashboard (stage 005).
#Dependencies: Python 3 standard library and stages 001, 003 and 004.
########################################################################
#IMPORTS
########################################################################
import argparse
import csv
import datetime
import hashlib
import html
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / '001_Corpus_Validation'))
sys.path.insert(0, str(ROOT / '003_G2P_Rule_Format'))
sys.path.insert(0, str(ROOT / '004_G2P_Rule_Engine'))
from config_loader import ConfigurationError, load_declarative_config, project_path, read_inventory, resolve_base
from Rule_Parser import RLSValidator, load_project
from G2P_Engine import RuleEngine, load_lexicon, read_words, edit_distance

########################################################################
#CONFIGURATION / DATA INTEGRITY
########################################################################
CONFIG_NAMES = {'G2P_RESULTS_FOLDER','MIN_PROBABILITY','MIN_EXPECTED_COUNT',
	'TOP_K_ALTERNATIVES','LOG_WARNING_MARGIN','GRAPHEMES_TO_MONITOR',
	'MAX_ERRORS_TXT','PREVIEW_MAX_CANDIDATES','MAX_HTML_CANDIDATES'}
OPTIONAL_DEFAULTS = {'PREVIEW_MAX_CANDIDATES':24,'MAX_HTML_CANDIDATES':300}
REQUIRED_CONFIG = {'MIN_PROBABILITY','MIN_EXPECTED_COUNT','TOP_K_ALTERNATIVES',
	'GRAPHEMES_TO_MONITOR','MAX_ERRORS_TXT'}
FIELDS_EM = {'entrada','salida','p_final','conteo_esperado','palabras_con_aporte','ejemplos_y_conteos'}


def sha(path):
	return hashlib.sha256(path.read_bytes()).hexdigest()
#ENDDEF


def as_finite(value, name, min_value=0, max_value=None):
	if type(value) not in (int, float) or not math.isfinite(value) or value < min_value or (max_value is not None and value > max_value):
		raise ConfigurationError('{} must be a finite number in the valid range.'.format(name))
	#ENDIF
	return float(value)
#ENDDEF


def checked_positive_int(value, name, maximum=100000):
	if type(value) is not int or not 1 <= value <= maximum:
		raise ConfigurationError('{} must be an integer between 1 and {}.'.format(name, maximum))
	#ENDIF
	return value
#ENDDEF


def config(project_file):
	project_file = Path(project_file).expanduser().resolve()
	settings, paths = load_project(project_file)
	base = resolve_base(project_file, settings['PROJECT_BASE_DIR'])
	if base != project_file.parent:
		raise ConfigurationError('Project.cfg must be located at the project root.')
	#ENDIF
	for name in ('LEXICAL_EXCEPTIONS_FILE','G2P_CONFIG_FILE','TRAINING_CORPUS_FILE','EM_RESULTS_DIR'):
		if name not in settings:
			raise ConfigurationError('Project.cfg is missing {}'.format(name))
		#ENDIF
		paths[name] = project_path(base, settings[name], name)
	#ENDFOR
	conf = load_declarative_config(paths['G2P_CONFIG_FILE'], CONFIG_NAMES, REQUIRED_CONFIG)
	for name, value in OPTIONAL_DEFAULTS.items():
		conf.setdefault(name, value)
	#ENDFOR
	as_finite(conf['MIN_PROBABILITY'], 'MIN_PROBABILITY', 0, 1)
	as_finite(conf['MIN_EXPECTED_COUNT'], 'MIN_EXPECTED_COUNT')
	if 'LOG_WARNING_MARGIN' in conf:
		as_finite(conf['LOG_WARNING_MARGIN'], 'LOG_WARNING_MARGIN')
	#ENDIF
	for name in ('TOP_K_ALTERNATIVES','MAX_ERRORS_TXT','PREVIEW_MAX_CANDIDATES','MAX_HTML_CANDIDATES'):
		checked_positive_int(conf[name], name, 20000)
	#ENDFOR
	if type(conf['GRAPHEMES_TO_MONITOR']) is not list or any(type(t) is not str or not t for t in conf['GRAPHEMES_TO_MONITOR']):
		raise ConfigurationError('GRAPHEMES_TO_MONITOR must be a list of nonempty input strings.')
	#ENDIF
	return project_file, settings, paths, conf
#ENDDEF

########################################################################
#LINGUISTIC STATE / WORD-LEVEL GAP EVIDENCE
########################################################################

def load_engine(settings, paths):
	graphemes = read_inventory(paths['GRAPHEMES_FILE'], 'Graphemes.grp', single_character=True)
	phonemes = read_inventory(paths['PHONEMES_FILE'], 'Phonemes.phn')
	if settings['EMPTY_SYMBOL'] in phonemes:
		raise ConfigurationError('EMPTY_SYMBOL cannot occur in Phonemes.phn.')
	#ENDIF
	raw = paths['G2P_RULES_FILE'].read_text(encoding='utf-8-sig')
	validator = RLSValidator(raw, graphemes, phonemes, settings['EMPTY_SYMBOL'])
	valid = validator.validate()
	lexicon, lex_lines, lex_diag = load_lexicon(paths['LEXICAL_EXCEPTIONS_FILE'], graphemes, phonemes, settings['EMPTY_SYMBOL'])
	errors = [{'severity':d.severity,'code':d.code,'line':d.line,'message':d.message} for d in validator.diagnostics]
	errors.extend({'severity':d['severity'],'code':d['code'],'line':d['line'],'message':d['message']} for d in lex_diag)
	if not valid or any(d['severity']=='ERROR' for d in lex_diag):
		return None, errors
	#ENDIF
	compiled = {'categories':validator.categories,'rules':validator.rules,
		'grapheme_inventory':graphemes,'phoneme_inventory':phonemes,'empty_symbol':settings['EMPTY_SYMBOL']}
	return RuleEngine(compiled, lexicon, lex_lines), errors
#ENDDEF


def furthest_prefix(engine, word):
	if word in engine.lexicon:
		return len(word)
	#ENDIF
	if not word or set(word)-engine.alphabet_set:
		return 0
	#ENDIF
	available = engine.applicable_rules(word)
	reachable = {0}
	for pos in range(len(word)):
		if pos in reachable:
			for rule in available[pos]:
				reachable.add(pos+len(rule['input']))
			#ENDFOR
		#ENDIF
	#ENDFOR
	return max(reachable)
#ENDDEF


def assess(engine, entries):
	word_rows = []
	counters = Counter()
	for word, reference, line in entries:
		if reference is not None and any(p not in engine.phonemes for p in reference):
			reference = None
		#ENDIF
		result = engine.transcribe(word)
		status = result['status']
		correct = status=='OK' and reference is not None and result['phonemes']==reference
		incorrect = status=='OK' and reference is not None and not correct
		pos = next((d.get('position') for d in result['diagnostics'] if d['severity'] in ('ERROR','WARNING') and d.get('position') is not None), None)
		if status=='OK':
			counters['covered'] += 1
			if reference is not None:
				counters['evaluated'] += 1
				if correct: counters['exact'] += 1
				#ENDIF
				if incorrect: counters['incorrect'] += 1
				#ENDIF
			#ENDIF
		else:
			counters[status.lower()] += 1
		#ENDIF
		word_rows.append({'word':word,'line':line,'status':status,'source':result['source'],
			'reference':reference,'predicted':result['phonemes'],'correct':correct,'incorrect':incorrect,
			'position':pos,'frontier':furthest_prefix(engine,word),
			'diagnostics':result['diagnostics']})
	#ENDFOR
	counters['words'] = len(entries)
	return word_rows, dict(counters)
#ENDDEF

########################################################################
#EM DISCOVERY: SUGGESTIONS ONLY, NOT PHONOLOGICAL RULES
########################################################################

def read_em(paths, engine, conf):
	output = paths['EM_RESULTS_DIR']
	model = output/'learned_mappings.csv'
	provenance = output/'training_config.json'
	if not model.exists() or not provenance.exists():
		return [], 'EM outputs not found: run stage 002 first. The rule-based analysis is still available.', None
	#ENDIF
	try:
		info = json.loads(provenance.read_text(encoding='utf-8'))
		em_corpus_hash = info['corpus_sha256']
	except (ValueError, KeyError, TypeError, OSError):
		return [], 'EM provenance is missing or invalid. Regenerate it with stage 002.', None
	#ENDTRY
	if em_corpus_hash != sha(paths['TRAINING_CORPUS_FILE']):
		return [], 'EM was trained on a different version of the corpus; candidate display is suppressed. Re-run stage 002.', sha(model)
	#ENDIF
	is_demo = info.get('source_type') == 'synthetic_demo_fixture'
	if not is_demo and info.get('em_config_sha256'):
		project_em_setting = engine.compiled.get('_em_config_path')
		if project_em_setting is not None and (not project_em_setting.is_file() or info['em_config_sha256'] != sha(project_em_setting)):
			return [], 'EM.cfg has changed since the EM run; candidate display is suppressed. Re-run stage 002.', sha(model)
		#ENDIF
	#ENDIF
	consolidated = {(r['input'], tuple(r['output'])) for r in engine.mapping_rules if not r['left'] and not r['right']}
	fully_banned = {(r['input'], tuple(r['output'])) for r in engine.forbid_rules if not r['left'] and not r['right']}
	selected = defaultdict(list)
	ignored = Counter()
	with model.open(encoding='utf-8-sig', newline='') as file:
		reader = csv.DictReader(file)
		if not reader.fieldnames or not FIELDS_EM.issubset(set(reader.fieldnames)):
			return [], 'EM mapping CSV does not have expected columns; re-run stage 002.', sha(model)
		#ENDIF
		for row in reader:
			try:
				input_seq = row['entrada'].strip()
				output_str = row['salida'].strip()
				probability = float(row['p_final'])
				count = float(row['conteo_esperado'])
				nwords = int(row['palabras_con_aporte'])
			except (ValueError, TypeError):
				ignored['invalid'] += 1
				continue
			#ENDTRY
			output = tuple() if output_str == engine.compiled['empty_symbol'] else tuple(output_str.split())
			if not input_seq or any(ch not in engine.alphabet_set for ch in input_seq) or any(p not in engine.phonemes for p in output) or not math.isfinite(probability) or not math.isfinite(count) or not 0<=probability<=1 or count<0:
				ignored['invalid'] += 1
				continue
			#ENDIF
			if probability < conf['MIN_PROBABILITY'] or count < conf['MIN_EXPECTED_COUNT']:
				continue
			#ENDIF
			if (input_seq,output) in consolidated or (input_seq,output) in fully_banned:
				ignored['consolidated_or_banned'] += 1
				continue
			#ENDIF
			selected[input_seq].append({'input':input_seq,'output':list(output),'output_display':' '.join(output) if output else engine.compiled['empty_symbol'],
				'p_final':probability,'expected_count':count,'evidence_words':nwords,
				'examples':row['ejemplos_y_conteos'].strip(),
				'proposed_rule':input_seq+' -> '+(' '.join(output) if output else engine.compiled['empty_symbol'])})
		#ENDFOR
	#ENDWITH
	candidates = []
	for input_seq, group in selected.items():
		group.sort(key=lambda x:(-x['p_final'],-x['expected_count'],x['output_display']))
		candidates.extend(group[:conf['TOP_K_ALTERNATIVES']])
	#ENDFOR
	note = 'DEMO ONLY: synthetic illustrative EM fixture, NOT a trained model. Its P values are invented for teaching.' if is_demo else ''
	return candidates, note, sha(model)
#ENDDEF


def candidate_frontiers(candidates, rows):
	dead = [row for row in rows if row['status']=='UNCOVERED' and row['position'] is not None]
	for candidate in candidates:
		seq = candidate['input']
		candidate['frontier_hits'] = sum(row['word'].startswith(seq,row['position']) for row in dead)
		candidate['word_occurrences'] = sum(seq in row['word'] for row in dead)
	#ENDFOR
	candidates.sort(key=lambda x:(-x['frontier_hits'],-x['expected_count'],-x['p_final'],x['input'],x['output_display']))
#ENDDEF


def preview(engine, entries, baseline, candidates, limit):
	examples = [(r['word'],r['status'],r['correct'],r['frontier']) for r in baseline]
	for cand in candidates[:limit]:
		proposed = {'kind':'MAP','input':cand['input'],'output':cand['output'],'left':[],'right':[],'line':-1}
		trial = RuleEngine(engine.compiled, engine.lexicon, engine.lexicon_lines)
		trial.mapping_rules.append(proposed)
		gains = Counter()
		sample = []
		for (word,gold,lineno),(prior_word,prior_status,prior_correct,prior_frontier) in zip(entries, examples):
			result = trial.transcribe(word)
			now = result['status']
			ref = gold if gold is None or all(p in engine.phonemes for p in gold) else None
			correct = (now=='OK' and ref is not None and result['phonemes']==ref)
			if prior_status!='OK' and now=='OK':
				gains['newly_covered'] += 1
				if len(sample)<4: sample.append(word+' (covered)')
				#ENDIF
			#ENDIF
			if prior_status=='OK' and now!='OK':
				gains['lost_coverage'] += 1
			#ENDIF
			if prior_correct and not correct:
				gains['lost_correct'] += 1
			#ENDIF
			if not prior_correct and correct:
				gains['new_correct'] += 1
			#ENDIF
			if prior_status!='CONFLICT' and now=='CONFLICT':
				gains['new_conflicts'] += 1
			#ENDIF
			if prior_status=='UNCOVERED' and now=='UNCOVERED' and furthest_prefix(trial,word)>prior_frontier:
				gains['prefix_progress'] += 1
				if len(sample)<4: sample.append(word+' (prefix)')
				#ENDIF
			#ENDIF
		#ENDFOR
		cand['preview'] = dict(gains)
		cand['preview_examples'] = ', '.join(sample)
	#ENDFOR
#ENDDEF

########################################################################
#REPORTING / DRAFT RULES / HISTORY
########################################################################

def csv_write(path, headers, rows):
	with path.open('w',encoding='utf-8',newline='') as stream:
		writer = csv.DictWriter(stream,fieldnames=headers,extrasaction='ignore')
		writer.writeheader()
		writer.writerows(rows)
	#ENDWITH
#ENDDEF


def html_escape(value):
	return html.escape(str(value),quote=True)
#ENDDEF


def file_link(report, path):
	from os.path import relpath
	return quote(relpath(str(path),str(report.parent)).replace('\\','/'),safe='/._-')
#ENDDEF


def history_update(path, hashes, metrics):
	headers = ['timestamp','snapshot_key','rules_sha256','lexicon_sha256','corpus_sha256','em_sha256','g2p_config_sha256',
		'words','covered','exact','incorrect','uncovered','conflict']
	existing = []
	if path.is_file():
		with path.open(encoding='utf-8',newline='') as stream:
			reader = csv.DictReader(stream)
			if reader.fieldnames == headers:
				existing = list(reader)
			#ENDIF
		#ENDWITH
	#ENDIF
	key = hashlib.sha256(json.dumps(hashes,sort_keys=True).encode('utf-8')).hexdigest()
	if not existing or existing[-1]['snapshot_key'] != key:
		record = {'timestamp':datetime.datetime.now().isoformat(timespec='seconds'),'snapshot_key':key,
			'rules_sha256':hashes['rules'],'lexicon_sha256':hashes['lexicon'],'corpus_sha256':hashes['corpus'],
			'em_sha256':hashes['em'] or '','g2p_config_sha256':hashes['config'],
			'words':metrics['words'],'covered':metrics.get('covered',0), 'exact':metrics.get('exact',0),
			'incorrect':metrics.get('incorrect',0), 'uncovered':metrics.get('uncovered',0),
			'conflict':metrics.get('conflict',0)}
		existing.append(record)
		csv_write(path,headers,existing)
	#ENDIF
	return existing
#ENDDEF


def write_html(report, project_name, metrics, word_rows, candidates, hashes, paths, notes, hist, diagnostics):
	e=html_escape
	attention=[]
	for row in word_rows:
		if row['status']=='OK' and not row['incorrect'] and not any(x['severity']=='WARNING' for x in row['diagnostics']):
			continue
		#ENDIF
		pos=row['position']
		reason='; '.join(d['code']+': '+d['message'] for d in row['diagnostics'] if d['severity'] in ('WARNING','ERROR'))
		if row['incorrect']: reason='Reference mismatch; '+reason
		#ENDIF
		if not reason: reason='Review the predicted phonemes against gold.'
		#ENDIF
		attention.append('<tr data-find="{}"><td><strong>{}</strong></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
			e(row['word']).lower(),e(row['word']),e('INCORRECT' if row['incorrect'] else row['status']),
			e(pos+1 if pos is not None else '—'),e(reason),e(' '.join(row['reference'] or []))+' → '+e(' '.join(row['predicted']) or '—')))
	#ENDFOR
	candidate_rows=[]
	preview_rows=[]
	for cand in candidates:
		p=cand.get('preview')
		output=e(cand['output_display'])
		candidate_rows.append('<tr data-find="{}"><td><code>{}</code></td><td><code>{}</code></td><td>{:.4f}</td><td>{:.2f}</td><td>{}</td><td>{}</td><td><code>{}</code></td></tr>'.format(
			e(cand['input']).lower(),e(cand['input']),output,cand['p_final'],cand['expected_count'],
			cand['frontier_hits'],cand['evidence_words'],e(cand['proposed_rule'])))
		if p is not None:
			preview_rows.append('<tr data-find="{}"><td><code>{}</code></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
				e(cand['input']).lower(),e(cand['proposed_rule']),p.get('prefix_progress',0),p.get('newly_covered',0),
				p.get('new_correct',0),p.get('lost_correct',0),p.get('lost_coverage',0),p.get('new_conflicts',0),e(cand['preview_examples'])))
		#ENDIF
	#ENDFOR
	timeline = []
	for item in hist:
		timeline.append('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(e(item['timestamp']),e(item['covered']),e(item['exact']),e(item['uncovered']),e(item['conflict'])))
	#ENDFOR
	links=' · '.join('<a href="{}">{}</a>'.format(file_link(report,p),e(k)) for k,p in paths.items())
	notes_html=''.join('<li>{}</li>'.format(e(note)) for note in notes) or '<li>No data-integrity alerts.</li>'
	diagnostics_html=''.join('<li>{}: {} (line {})</li>'.format(e(d['severity']),e(d['message']),e(d['line'])) for d in diagnostics) or '<li>No rule or lexicon diagnostics.</li>'
	markup='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>G2P Development — Stage 005</title>
<style>:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#f6f8fc;color:#253450;font:15px/1.6 system-ui,Arial,sans-serif}header{background:#182d4a;color:white;padding:34px max(20px,calc((100vw - 1180px)/2))}h1{margin:0;font-size:28px}header p{margin:3px 0;color:#dae6f6}main{max-width:1180px;margin:auto;padding:24px 18px 64px}nav{display:flex;gap:15px;flex-wrap:wrap;margin-bottom:20px}a{color:#155d9e}section{background:white;border:1px solid #e0e7ef;border-radius:12px;padding:22px;margin-bottom:18px}h2{margin:0 0 12px;font-size:20px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}.metric{background:#f5f8fd;border:1px solid #e2eaf5;border-radius:8px;padding:13px}.metric strong{display:block;font-size:25px}.table-wrap{overflow-x:auto;overflow-y:visible}table{border-collapse:collapse;width:100%;min-width:760px;text-align:left}td,th{padding:9px 12px;border-bottom:1px solid #e4eaf2;vertical-align:top}th{background:#eef3f9}code{font-family:ui-monospace,monospace}input{font:inherit;padding:8px;border:1px solid #b8c6d7;border-radius:6px;width:min(100%,370px)}.muted{color:#6b7685}.note{border-left:4px solid #bd8100;background:#fff9ec;padding:10px 14px;margin:12px 0}footer{color:#657386;font-size:13px}tr[hidden]{display:none}</style></head><body>
<header><h1>G2P · Development workbench</h1><p>Stage 005 · {project}</p></header><main><nav><a href="#summary">Overview</a><a href="#attention">Words requiring attention</a><a href="#candidates">EM hypotheses</a><a href="#preview">One-rule simulations</a><a href="#history">History</a><a href="#files">Files</a></nav>
<section id="summary"><h2>Current rules: measured baseline</h2><div class="metrics"><div class="metric"><strong>{words}</strong>Corpus words</div><div class="metric"><strong>{covered}</strong>Covered</div><div class="metric"><strong>{exact}</strong>Exact gold matches</div><div class="metric"><strong>{uncovered}</strong>Uncovered</div><div class="metric"><strong>{conflict}</strong>Conflicts</div><div class="metric"><strong>{n_candidates}</strong>EM hypotheses shown</div></div><div class="note"><strong>Human-in-the-loop only.</strong> Nothing here automatically changes G2P_Rules.rls, the lexical exceptions or the inventories. EM scores are evidence from alignment, not probabilities that a rule is linguistically correct. These previews are in-sample exploratory comparisons, not held-out generalization.</div><h3>Inputs and provenance</h3><p>Rules SHA-256: <code>{rulehash}</code><br>Corpus SHA-256: <code>{corpushash}</code></p><ul>{notes}</ul></section>
<section id="attention"><h2>Words requiring attention ({attention_count})</h2><p>These results are recomputed from the current files; stage 004's previous HTML is not reused. Positions are <strong>1-based</strong>.</p><label>Find word: <input id="attention-search" type="search" placeholder="Search…"></label><div class="table-wrap"><table><thead><tr><th>Word</th><th>Assessment</th><th>Position</th><th>Explanation</th><th>Reference → prediction</th></tr></thead><tbody id="attention-table">{attention_rows}</tbody></table></div></section>
<section id="candidates"><h2>EM hypotheses for linguistic review ({candidate_count})</h2><p>Grouped by learned input; filtered using G2P.cfg. Frontier hits count words where the candidate starts at the first reported uncovered position. They are <strong>not</strong> proof that this output is correct. Evidence examples and full output are in the CSV. Suggestions with a matching unconditional rule already consolidated are not repeated.</p><label>Find input: <input id="candidate-search" type="search" placeholder="e.g. u, x, ch…"></label><div class="table-wrap"><table><thead><tr><th>Input</th><th>Output</th><th>P(output | input)</th><th>Expected count</th><th>Frontier hits</th><th>EM supporting words</th><th>Unreviewed rule text</th></tr></thead><tbody id="candidate-table">{candidate_rows}</tbody></table></div></section>
<section id="preview"><h2>One-rule simulations ({preview_count})</h2><p>Each row tests <strong>one</strong> candidate added in memory to the current rule set, independently of the others. Prefix progress measures previously uncovered words where more initial characters become reachable; coverage and gold metrics are separate. A new conflict or lost correct prediction means linguistic review is especially necessary.</p><div class="table-wrap"><table><thead><tr><th>Candidate</th><th>Prefix progressed</th><th>Newly covered</th><th>New gold-correct</th><th>Lost gold-correct</th><th>Lost coverage</th><th>New conflicts</th><th>Sample words</th></tr></thead><tbody>{preview_rows}</tbody></table></div></section>
<section id="history"><h2>Rule development history</h2><p>A history entry is added only when the rule, lexicon, corpus, EM model or relevant configuration changes. These numbers track the full batch, not automatically validated progress.</p><div class="table-wrap"><table><thead><tr><th>Run</th><th>Covered</th><th>Gold-correct</th><th>Uncovered</th><th>Conflicts</th></tr></thead><tbody>{history_rows}</tbody></table></div></section>
<section id="diagnostics"><h2>Rule and lexical diagnostics</h2><ul>{diagnostics}</ul></section>
<section id="files"><h2>Review exports</h2><p>{links}</p><p><strong>To consolidate:</strong> review proposed rule text and evidence, edit <code>G2P_Rules.rls</code> manually, validate with stage 003, then run stages 004 and 005 again. The draft file is separate and never auto-applied.</p></section><footer>Offline HTML · no internal vertical scrolling · stage 005 · deterministic G2P independent of EM</footer></main>
<script>for (const id of ['attention','candidate']){const input=document.getElementById(id+'-search'); const rows=document.querySelectorAll('#'+id+'-table tr');input.addEventListener('input',()=>{const q=input.value.toLocaleLowerCase().trim();rows.forEach(r=>{r.hidden=!!q&&!r.getAttribute('data-find').includes(q);});});}</script></body></html>'''
	fields = dict(project=e(project_name), words=metrics['words'], covered=metrics.get('covered',0), exact=metrics.get('exact',0),
		uncovered=metrics.get('uncovered',0), conflict=metrics.get('conflict',0), n_candidates=len(candidates),
		rulehash=e(hashes['rules']), corpushash=e(hashes['corpus']), notes=notes_html,
		attention_count=len(attention), attention_rows='\n'.join(attention) or '<tr><td colspan="5">No words require attention.</td></tr>',
		candidate_count=len(candidates),candidate_rows='\n'.join(candidate_rows) or '<tr><td colspan="7">No EM candidates available.</td></tr>',
		preview_count=len(preview_rows),preview_rows='\n'.join(preview_rows) or '<tr><td colspan="8">No preview performed.</td></tr>',
		history_rows='\n'.join(timeline),diagnostics=diagnostics_html,links=links)
	markup = re.sub(r'\{('+'|'.join(fields.keys())+r')\}', lambda match:str(fields[match.group(1)]), markup)
	report.write_text(markup,encoding='utf-8')
#ENDDEF


def write_failed_report(report, diagnostics):
	lines=['<li>{}: {} (line {})</li>'.format(html_escape(d['code']),html_escape(d['message']),html_escape(d['line'])) for d in diagnostics]
	report.write_text('<!doctype html><html lang="en"><meta charset="utf-8"><title>Development blocked</title><body><h1>Invalid rules / exceptions: development blocked</h1><p>Fix the following errors, then rerun. No previous candidates are presented as current.</p><ul>'+''.join(lines)+'</ul></body></html>',encoding='utf-8')
#ENDDEF


def run_project(project):
	cfg, settings, paths, conf = config(project)
	results = paths['G2P_RESULTS_DIR']/'development'
	reports = paths['REPORTS_DIR']/'g2p'/'development'
	logs = paths['LOGS_DIR']/'g2p'
	for directory in (results,reports,logs):
		directory.mkdir(parents=True,exist_ok=True)
	#ENDFOR
	report = reports/'index.html'
	report_files = {'Attention CSV':results/'words_requiring_attention.csv',
		'Candidate CSV':results/'em_candidates_for_review.csv',
		'Preview CSV':results/'candidate_preview.csv',
		'Unreviewed draft':results/'UNREVIEWED_Candidate_Rules.rls.txt',
		'History CSV':results/'development_history.csv',
		'Summary JSON':results/'development_summary.json'}
	stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
	logfile = logs/('development_'+stamp+'.log')
	report_files['Execution log'] = logfile
	engine, issues = load_engine(settings,paths)
	if engine is None:
		for file in (report_files['Attention CSV'],report_files['Candidate CSV'],report_files['Preview CSV'],report_files['Unreviewed draft'],report_files['Summary JSON']):
			file.unlink(missing_ok=True)
		#ENDFOR
		write_failed_report(report, issues)
		logfile.write_text('ERROR: rule/lexicon validation failed. See report.\n',encoding='utf-8')
		return {'status':'FAILED_VALIDATION','issues':issues},report
	#ENDIF
	entries = read_words(paths['TRAINING_CORPUS_FILE'],engine.alphabet)
	baseline, metrics = assess(engine,entries)
	# Compare the stage-002 configuration when EM stored its hash.
	if 'EM_CONFIG_FILE' in settings:
		engine.compiled['_em_config_path'] = project_path(resolve_base(cfg,settings['PROJECT_BASE_DIR']),settings['EM_CONFIG_FILE'],'EM_CONFIG_FILE')
	#ENDIF
	candidates,em_note,em_hash = read_em(paths,engine,conf)
	candidate_frontiers(candidates,baseline)
	preview(engine,entries,baseline,candidates,conf['PREVIEW_MAX_CANDIDATES'])
	hashes = {'rules':sha(paths['G2P_RULES_FILE']),'lexicon':sha(paths['LEXICAL_EXCEPTIONS_FILE']),
		'corpus':sha(paths['TRAINING_CORPUS_FILE']),'config':sha(paths['G2P_CONFIG_FILE']), 'em':em_hash}
	notes = []
	if em_note: notes.append(em_note)
	#ENDIF
	if not em_note: notes.append('EM input was verified against the current corpus SHA-256.')
	#ENDIF
	notes.append('Preview uses ONE added mapping at a time; candidates are not cumulative or automatically accepted.')
	attention_rows = []
	for row in baseline:
		warning = any(d['severity'] in ('WARNING','ERROR') for d in row['diagnostics'])
		if row['status']=='OK' and not row['incorrect'] and not warning: continue
		#ENDIF
		pos = row['position']
		attention_rows.append({'word':row['word'],'line':row['line'],'status':row['status'],
			'assessment':'INCORRECT' if row['incorrect'] else row['status'],
			'position_1based':pos+1 if pos is not None else '',
			'reference':' '.join(row['reference'] or []),'prediction':' '.join(row['predicted']),
			'diagnostics':'; '.join(d['code']+': '+d['message'] for d in row['diagnostics'])})
	#ENDFOR
	csv_write(report_files['Attention CSV'],['word','line','status','assessment','position_1based','reference','prediction','diagnostics'],attention_rows)
	candidates_csv = []
	preview_csv = []
	for cand in candidates:
		candidates_csv.append({'input':cand['input'],'output':cand['output_display'],
			'p_final':format(cand['p_final'],'.10f'),'expected_count':format(cand['expected_count'],'.8f'),
			'em_supporting_words':cand['evidence_words'],'frontier_hits':cand['frontier_hits'],
			'word_occurrences':cand['word_occurrences'],'examples_y_conteos':cand['examples'],
			'unreviewed_rule':cand['proposed_rule']})
		if 'preview' in cand:
			p = cand['preview']
			preview_csv.append({'rule':cand['proposed_rule'],'prefix_progress':p.get('prefix_progress',0),
				'newly_covered':p.get('newly_covered',0), 'new_gold_correct':p.get('new_correct',0),
				'lost_gold_correct':p.get('lost_correct',0),'lost_coverage':p.get('lost_coverage',0),
				'new_conflicts':p.get('new_conflicts',0),'sample_words':cand['preview_examples']})
		#ENDIF
	#ENDFOR
	csv_write(report_files['Candidate CSV'],['input','output','p_final','expected_count','em_supporting_words','frontier_hits','word_occurrences','examples_y_conteos','unreviewed_rule'],candidates_csv)
	csv_write(report_files['Preview CSV'],['rule','prefix_progress','newly_covered','new_gold_correct','lost_gold_correct','lost_coverage','new_conflicts','sample_words'],preview_csv)
	draft = ['# UNREVIEWED EM hypotheses: NOT automatically accepted or validated as linguistic rules.',
		'# Copy only individually reviewed instructions to G2P_Rules.rls.',
		'# No context is inferred by EM; these unconditional mappings may be wrong.',
		'# Each candidate below is independent. Do NOT import this entire file as your rule set.', '']
	for cand in candidates[:conf['MAX_HTML_CANDIDATES']]:
		draft.append('# P={:.5f}; expected={:.2f}; frontier_hits={}'.format(cand['p_final'],cand['expected_count'],cand['frontier_hits']))
		draft.append('# UNREVIEWED: '+cand['proposed_rule'])
	#ENDFOR
	report_files['Unreviewed draft'].write_text('\n'.join(draft)+'\n',encoding='utf-8')
	hist = history_update(report_files['History CSV'],hashes,metrics)
	summary = {'status':'READY_FOR_REVIEW','metrics':metrics, 'hashes':hashes, 'candidate_count':len(candidates),
		'preview_count':len(preview_csv),'attention_count':len(attention_rows),'notes':notes,
		'mode':'human_review_only_no_rule_mutation','em_inference':'not_a_guarantee_of_linguistic_correctness'}
	report_files['Summary JSON'].write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
	write_html(report,settings.get('PROJECT_NAME','G2P Project'),metrics,baseline,
		candidates[:conf['MAX_HTML_CANDIDATES']],hashes,report_files,notes,hist,issues)
	logfile.write_text('G2P Development READY_FOR_REVIEW\nWords: {}; covered: {}; uncovered: {}; gold-correct: {}\nCandidates: {}; previews: {}\n'.format(
		metrics['words'],metrics.get('covered',0),metrics.get('uncovered',0),metrics.get('exact',0),len(candidates),len(preview_csv))+'\n'.join(notes)+'\n',encoding='utf-8')
	return summary,report
#ENDDEF


def main():
	parser = argparse.ArgumentParser(description='G2P development workbench: propose, preview, never modify linguistic rules.')
	parser.add_argument('--project',default=str(ROOT/'Project_Files'/'Project.cfg'))
	args = parser.parse_args()
	try:
		summary,report = run_project(args.project)
	except (ConfigurationError,OSError,UnicodeError,ValueError,KeyError) as exc:
		print('ERROR: '+str(exc),file=sys.stderr)
		return 2
	#ENDTRY
	print('Development: '+summary['status'])
	if summary['status']=='READY_FOR_REVIEW':
		metrics = summary['metrics']
		print('Words: {}; covered: {}; uncovered: {}; gold-correct: {}'.format(metrics['words'],metrics.get('covered',0),metrics.get('uncovered',0),metrics.get('exact',0)))
		print('EM hypotheses: {}; single-rule previews: {}'.format(summary['candidate_count'],summary['preview_count']))
		for note in summary['notes']:
			print('INFO: '+note)
		#ENDFOR
	#ENDIF
	print('HTML report: '+str(report))
	return 0 if summary['status']=='READY_FOR_REVIEW' else 1
#ENDDEF

if __name__=='__main__':
	sys.exit(main())
#ENDIF
