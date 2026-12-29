#-*- coding: utf-8 -*- 
########################################################################
#Corpus_Validator.py
#Author: Carlos Daniel Hernández Mena
#Date: 1 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage:
#	$ python3 Corpus_Validator.py --project ../Project_Files/Project.cfg
#Example:
#	$ time python3 Corpus_Validator.py
#Input: WORD<TAB>PHONEME PHONEME ... (one record per line)
#Requires: Python 3 standard library only.
#This program does not modify the corpus or create data partitions.
########################################################################
#IMPORTS
########################################################################

import argparse
import csv
import datetime
import hashlib
import html
import json
import logging
import os
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from config_loader import ConfigurationError, load_declarative_config, project_path, read_inventory, resolve_base

########################################################################
#CONFIGURATION SCHEMA (LANGUAGE-NEUTRAL)
########################################################################

PROJECT_NAMES = {
	'PROJECT_NAME', 'PROJECT_LANGUAGE', 'PROJECT_BASE_DIR',
	'TRAINING_CORPUS_FILE', 'GRAPHEMES_FILE', 'PHONEMES_FILE',
	'CORPUS_CONFIG_FILE', 'EM_CONFIG_FILE', 'G2P_CONFIG_FILE',
	'G2P_RULES_FILE', 'LEXICAL_EXCEPTIONS_FILE',
	'CORPUS_RESULTS_DIR', 'EM_RESULTS_DIR', 'G2P_RESULTS_DIR',
	'LOGS_DIR', 'REPORTS_DIR', 'EMPTY_SYMBOL',
}
REQUIRED_PROJECT = {
	'PROJECT_BASE_DIR', 'TRAINING_CORPUS_FILE', 'GRAPHEMES_FILE',
	'PHONEMES_FILE', 'CORPUS_CONFIG_FILE', 'CORPUS_RESULTS_DIR',
	'LOGS_DIR', 'REPORTS_DIR', 'EMPTY_SYMBOL',
}
CORPUS_NAMES = {
	'MIN_GRAPHEME_COUNT', 'MIN_PHONEME_COUNT', 'MIN_PATTERN_COUNT',
	'MAX_EXAMPLES', 'ORTHOGRAPHIC_PATTERNS', 'TARGETED_COVERAGE_CASES',
}
POSITIONS = {'INITIAL', 'MEDIAL', 'FINAL', 'ANYWHERE'}
REQUIRED_CASE = {
	'name', 'graphemes', 'grapheme_position', 'phonemes',
	'phoneme_position', 'min_words', 'request',
}
OPTIONAL_CASE = {'examples'}

########################################################################
#COMMON UTILITIES
########################################################################

def nfc(value):
	return unicodedata.normalize('NFC', value)
#ENDDEF


def require_str(value, name):
	if not isinstance(value, str) or not value.strip():
		raise ConfigurationError('{} must be a nonempty string.'.format(name))
	#ENDIF
	return nfc(value.strip())
#ENDDEF


def require_count(value, name):
	if type(value) is not int or value < 0:
		raise ConfigurationError('{} must be a nonnegative integer.'.format(name))
	#ENDIF
	return value
#ENDDEF


def load_settings(project_cfg):
	project_cfg = Path(project_cfg).resolve()
	project = load_declarative_config(project_cfg, PROJECT_NAMES, REQUIRED_PROJECT)
	base = resolve_base(project_cfg, project['PROJECT_BASE_DIR'])
	# Support both legacy root-Project.cfg and the portable SweetG2P project/ folder.
	if base != project_cfg.parent and not (project_cfg.parent.name == 'project' and base == project_cfg.parent.parent):
		raise ConfigurationError('Project.cfg must be at project root or within its project/ input folder: {}'.format(base))
	#ENDIF
	paths = {}
	for name in PROJECT_NAMES:
		if name != 'PROJECT_BASE_DIR' and (name.endswith('_FILE') or name.endswith('_DIR')):
			if name in project:
				paths[name] = project_path(base, project[name], name)
			#ENDIF
		#ENDIF
	#ENDFOR
	for name in ('PROJECT_NAME', 'PROJECT_LANGUAGE'):
		project[name] = require_str(project.get(name, 'Unnamed project' if name == 'PROJECT_NAME' else 'Unspecified'), name)
	#ENDFOR
	empty_symbol = require_str(project['EMPTY_SYMBOL'], 'EMPTY_SYMBOL')
	if any(ch.isspace() for ch in empty_symbol):
		raise ConfigurationError('EMPTY_SYMBOL cannot contain whitespace.')
	#ENDIF
	cfg = load_declarative_config(paths['CORPUS_CONFIG_FILE'], CORPUS_NAMES, CORPUS_NAMES)
	for name in ('MIN_GRAPHEME_COUNT','MIN_PHONEME_COUNT','MIN_PATTERN_COUNT','MAX_EXAMPLES'):
		cfg[name] = require_count(cfg[name], name)
	#ENDFOR
	graphemes = read_inventory(paths['GRAPHEMES_FILE'], 'Graphemes.grp', single_character=True)
	phonemes = read_inventory(paths['PHONEMES_FILE'], 'Phonemes.phn')
	if empty_symbol in phonemes:
		raise ConfigurationError('EMPTY_SYMBOL belongs in Project.cfg, not in Phonemes.phn.')
	#ENDIF
	if not isinstance(cfg['ORTHOGRAPHIC_PATTERNS'], list):
		raise ConfigurationError('ORTHOGRAPHIC_PATTERNS must be a list.')
	#ENDIF
	patterns = [require_str(value,'ORTHOGRAPHIC_PATTERNS element') for value in cfg['ORTHOGRAPHIC_PATTERNS']]
	if len(set(patterns)) != len(patterns):
		raise ConfigurationError('Duplicate ORTHOGRAPHIC_PATTERNS entries.')
	#ENDIF
	gset = set(graphemes)
	for pattern in patterns:
		if any(char not in gset for char in pattern):
			raise ConfigurationError('Orthographic pattern {!r} uses symbols outside Graphemes.grp.'.format(pattern))
		#ENDIF
	#ENDFOR
	cfg['ORTHOGRAPHIC_PATTERNS'] = patterns
	if not isinstance(cfg['TARGETED_COVERAGE_CASES'], list):
		raise ConfigurationError('TARGETED_COVERAGE_CASES must be a list.')
	#ENDIF
	cases = []
	seen = set()
	for i, original in enumerate(cfg['TARGETED_COVERAGE_CASES'], 1):
		if not isinstance(original, dict):
			raise ConfigurationError('Targeted coverage case {} must be a dictionary.'.format(i))
		#ENDIF
		missing = REQUIRED_CASE - set(original)
		unknown = set(original) - REQUIRED_CASE - OPTIONAL_CASE
		if missing or unknown:
			raise ConfigurationError('Case {}: missing fields {}; unknown fields {}.'.format(i, sorted(missing), sorted(unknown)))
		#ENDIF
		case = dict(original)
		for key in ('name', 'graphemes', 'grapheme_position', 'phonemes', 'phoneme_position', 'request'):
			case[key] = require_str(case[key], 'case {}.{}'.format(i,key))
		#ENDFOR
		case['name'] = case['name'].strip()
		if case['name'] in seen:
			raise ConfigurationError('Duplicate targeted coverage case name {!r}.'.format(case['name']))
		#ENDIF
		seen.add(case['name'])
		case['min_words'] = require_count(case['min_words'], 'case {}.min_words'.format(i))
		for key in ('grapheme_position', 'phoneme_position'):
			if case[key] not in POSITIONS:
				raise ConfigurationError('Case {}: {} must be INITIAL, MEDIAL, FINAL or ANYWHERE.'.format(i,key))
			#ENDIF
		#ENDFOR
		if any(char not in gset for char in case['graphemes']):
			raise ConfigurationError('Case {}: unknown grapheme in {!r}.'.format(i,case['graphemes']))
		#ENDIF
		if case['phonemes'] != '*':
			if any(token not in phonemes for token in case['phonemes'].split()):
				raise ConfigurationError('Case {}: unknown phoneme token in {!r}.'.format(i,case['phonemes']))
			#ENDIF
		#ENDIF
		case['examples'] = case.get('examples', [])
		if not isinstance(case['examples'], list) or any(not isinstance(e,str) or not e.strip() for e in case['examples']):
			raise ConfigurationError('Case {}.examples must be a list of nonempty strings.'.format(i))
		#ENDIF
		case['examples'] = [nfc(e.strip()) for e in case['examples']]
		cases.append(case)
	#ENDFOR
	cfg['TARGETED_COVERAGE_CASES'] = cases
	return project_cfg, project, base, paths, cfg, graphemes, phonemes
#ENDDEF


def read_corpus(path):
	if not path.is_file():
		raise ValueError('Corpus file not found: {}'.format(path))
	#ENDIF
	records = {}
	first_line = {}
	warnings = []
	with path.open('r', encoding='utf-8-sig') as stream:
		for lineno, raw in enumerate(stream, 1):
			if not raw.strip() or raw.lstrip().startswith('#'):
				continue
			#ENDIF
			fields = raw.rstrip('\r\n').split('\t')
			if len(fields) != 2 or not fields[0].strip() or not fields[1].strip():
				raise ValueError('{}:{}: expected WORD<TAB>PHONEME PHONEME ...'.format(path,lineno))
			#ENDIF
			word = nfc(fields[0].strip()).lower()
			if any(ch.isspace() for ch in word):
				raise ValueError('{}:{}: words cannot contain whitespace.'.format(path,lineno))
			#ENDIF
			phones = tuple(nfc(token) for token in fields[1].split())
			if word in records:
				if records[word] != phones:
					raise ValueError('Conflicting transcriptions for {!r} at lines {} and {}.'.format(word,first_line[word],lineno))
				#ENDIF
				warnings.append('Identical duplicate {!r}: lines {} and {} (counted once).'.format(word,first_line[word],lineno))
				continue
			#ENDIF
			records[word] = phones
			first_line[word] = lineno
		#ENDFOR
	#ENDWITH
	if not records:
		raise ValueError('Corpus contains no records. Add words and phoneme transcriptions first.')
	#ENDIF
	return records, warnings
#ENDDEF


def match_position(start, end, length, position):
	if position == 'ANYWHERE':
		return True
	#ENDIF
	if position == 'INITIAL':
		return start == 0
	#ENDIF
	if position == 'FINAL':
		return end == length
	#ENDIF
	return start > 0 and end < length
#ENDDEF


def contains_pattern(units, pattern, position):
	if isinstance(units, str):
		start = units.find(pattern)
		while start >= 0:
			if match_position(start,start+len(pattern),len(units),position):
				return True
			#ENDIF
			start = units.find(pattern,start+1)
		#ENDWHILE
		return False
	#ENDIF
	pattern = tuple(pattern)
	for start in range(len(units)-len(pattern)+1):
		if tuple(units[start:start+len(pattern)]) == pattern and match_position(start,start+len(pattern),len(units),position):
			return True
		#ENDIF
	#ENDFOR
	return False
#ENDDEF


def case_matches(word, phones, case):
	if not contains_pattern(word,case['graphemes'],case['grapheme_position']):
		return False
	#ENDIF
	if case['phonemes'] == '*':
		return True
	#ENDIF
	return contains_pattern(phones,case['phonemes'].split(),case['phoneme_position'])
#ENDDEF


def status(count, target):
	return 'OK' if count >= target else ('ABSENT' if count == 0 else 'BELOW_TARGET')
#ENDDEF


def examples_text(words, records, limit):
	return '; '.join('{} → {}'.format(word, ' '.join(records[word])) for word in sorted(words)[:limit])
#ENDDEF


def analyze_coverage(records, cfg, graphemes, phonemes):
	patterns = cfg['ORTHOGRAPHIC_PATTERNS']
	buckets = [
		('G',graphemes,cfg['MIN_GRAPHEME_COUNT'],'grapheme'),
		('F',phonemes,cfg['MIN_PHONEME_COUNT'],'phoneme'),
		('P',patterns,cfg['MIN_PATTERN_COUNT'],'orthographic pattern'),
	]
	counts = Counter()
	samples = {}
	for kind, entries, _, _ in buckets:
		for item in entries:
			samples[(kind,item)] = []
		#ENDFOR
	#ENDFOR
	for word, phones in records.items():
		features = {('G', g) for g in word} | {('F', p) for p in phones}
		features.update(('P', p) for p in patterns if p in word)
		for feature in features:
			counts[feature] += 1
			if feature in samples:
				samples[feature].append(word)
			#ENDIF
		#ENDFOR
	#ENDFOR
	rows, requests = [], []
	for kind, entries, target, label in buckets:
		for item in entries:
			count = counts[(kind,item)]
			missing = max(0,target-count)
			rows.append([kind,item,count,target,missing,status(count,target),examples_text(samples[(kind,item)],records,cfg['MAX_EXAMPLES'])])
			if missing:
				requests.append((2 if count == 0 else 3,-missing,'INVENTORY',
					'{} {!r}: {} distinct word(s), target {}, missing at least {}. Collect real examples with reviewed transcriptions.'.format(label,item,count,target,missing)))
			#ENDIF
		#ENDFOR
	#ENDFOR
	return rows, requests
#ENDDEF


def analyze_targeted(records, cfg):
	rows, requests = [], []
	for case in cfg['TARGETED_COVERAGE_CASES']:
		matched = [w for w,p in records.items() if case_matches(w,p,case)]
		count = len(matched)
		missing = max(0,case['min_words']-count)
		rows.append([case['name'],case['graphemes'],case['grapheme_position'],case['phonemes'],case['phoneme_position'],
			count,case['min_words'],missing,status(count,case['min_words']),examples_text(matched,records,cfg['MAX_EXAMPLES']),
			'; '.join(case['examples']),case['request']])
		if missing:
			requests.append((0 if count == 0 else 1,-missing,'TARGETED_CASE',
				'{}: {} matching word(s), target {}, missing at least {}. {} Existing examples: {}'.format(
				case['name'],count,case['min_words'],missing,case['request'],examples_text(matched,records,cfg['MAX_EXAMPLES']) or '(none)')))
		#ENDIF
	#ENDFOR
	return rows, requests
#ENDDEF


def analyze_positions(records, cfg):
	rows = []
	for pattern in cfg['ORTHOGRAPHIC_PATTERNS']:
		for position in ('INITIAL','MEDIAL','FINAL'):
			matched = [w for w in records if contains_pattern(w,pattern,position)]
			rows.append([pattern,position,len(matched),examples_text(matched,records,cfg['MAX_EXAMPLES'])])
		#ENDFOR
	#ENDFOR
	return rows
#ENDDEF


def inventory_warnings(records, graphemes, phonemes):
	gset,fset = set(graphemes),set(phonemes)
	warnings = []
	for word, phones in sorted(records.items()):
		unknown_g = sorted(set(word)-gset)
		unknown_f = sorted(set(phones)-fset)
		if unknown_g or unknown_f:
			warnings.append('{}: graphemes outside inventory {}; phonemes outside inventory {}.'.format(word,unknown_g,unknown_f))
		#ENDIF
	#ENDFOR
	return warnings
#ENDDEF


def write_tsv(path,header,rows):
	path.parent.mkdir(parents=True,exist_ok=True)
	with path.open('w',encoding='utf-8',newline='') as stream:
		writer = csv.writer(stream,delimiter='\t',lineterminator='\n')
		writer.writerow(header)
		writer.writerows(rows)
	#ENDWITH
#ENDDEF


def write_text(path,lines):
	path.parent.mkdir(parents=True,exist_ok=True)
	path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
#ENDDEF


def write_json(path,obj):
	path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
#ENDDEF


def update_history(path,date,analysis_sha,corpus_sha,word_count,missing_inventory,missing_targeted):
	header = ['timestamp_utc','analysis_sha256','corpus_sha256','words','inventory_items_below_target','targeted_cases_below_target']
	if path.is_file():
		with path.open('r',encoding='utf-8-sig',newline='') as stream:
			rows = list(csv.DictReader(stream,delimiter='\t'))
		#ENDWITH
	else:
		rows = []
	#ENDIF
	if rows and rows[-1].get('analysis_sha256') == analysis_sha:
		return False
	#ENDIF
	rows.append(dict(zip(header,[date,analysis_sha,corpus_sha,word_count,missing_inventory,missing_targeted])))
	write_tsv(path,header,[[row.get(k,'') for k in header] for row in rows])
	return True
#ENDDEF


def prepare_log(path):
	path.mkdir(parents=True,exist_ok=True)
	stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
	filepath = path / ('run_'+stamp+'.log')
	logger = logging.getLogger('corpus_validator_{}'.format(stamp))
	logger.setLevel(logging.INFO)
	logger.propagate = False
	handler = logging.FileHandler(filepath,encoding='utf-8')
	handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
	logger.addHandler(handler)
	return logger, filepath
#ENDDEF


def render_table(header,rows,max_rows=100):
	cells = '<thead><tr>'+''.join('<th>{}</th>'.format(html.escape(str(key))) for key in header)+'</tr></thead>'
	data = []
	for row in rows[:max_rows]:
		data.append('<tr>'+''.join('<td>{}</td>'.format(html.escape(str(value))) for value in row)+'</tr>')
	#ENDFOR
	return '<table>'+cells+'<tbody>'+''.join(data)+'</tbody></table>'
#ENDDEF


def write_html_report(path,project_name,language,summary,inventory,targeted,positions,requests,warnings,links):
	path.parent.mkdir(parents=True,exist_ok=True)
	def link_to(p):
		return html.escape(Path(os.path.relpath(p,path.parent)).as_posix(),quote=True)
	#ENDDEF
	file_links = ''.join('<li><a href="{}">{}</a></li>'.format(link_to(filepath),html.escape(label)) for label,filepath in links)
	facts = ''.join('<li>{}</li>'.format(html.escape(line)) for line in summary if line.strip())
	request_items = ''.join('<li>{}</li>'.format(html.escape(entry[3])) for entry in requests[:30]) or '<li>No configured coverage goals are currently below target.</li>'
	warning_items = ''.join('<li>{}</li>'.format(html.escape(entry)) for entry in warnings[:30]) or '<li>No corpus quality warnings.</li>'
	markup = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Corpus Validation Report</title>
<style>body{font-family:system-ui,-apple-system,sans-serif;max-width:1100px;margin:auto;padding:28px;color:#1d2939;background:#f8fafc}header,section{background:white;border:1px solid #d9e2eb;border-radius:12px;padding:22px;margin-bottom:18px}h1{margin-top:0}h2{font-size:1.25em}table{width:100%;border-collapse:collapse;font-size:.85rem}th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #e6edf3;vertical-align:top}th{background:#f0f4f8}div.table{width:100%;overflow-x:auto}a{color:#1b57a6}ul{line-height:1.65}small{color:#667085}.notice{padding:10px 14px;border-left:3px solid #7293b8;background:#f3f7fc}</style></head>
<body><header><h1>Corpus Validation Report</h1><p><strong>PROJECT_NAME</strong> · PROJECT_LANGUAGE</p>
<p class="notice">Coverage checks are collection targets, not G2P rules. Orthographic and phonemic co-presence does not establish alignment.</p></header>
<section><h2>Summary</h2><ul>SUMMARY</ul></section>
<section><h2>Coverage requests</h2><ul>REQUESTS</ul></section>
<section><h2>Corpus quality</h2><ul>WARNINGS</ul></section>
<section><h2>Inventory coverage</h2><div class="table">INVENTORY_TABLE</div></section>
<section><h2>Targeted coverage cases</h2><div class="table">TARGETED_TABLE</div></section>
<section><h2>Observed orthographic pattern positions</h2><p><small>Informational only. Missing positions are not interpreted as evidence of missing linguistic forms.</small></p><div class="table">POSITIONS_TABLE</div></section>
<section><h2>Generated files</h2><ul>FILE_LINKS</ul></section>
</body></html>'''
	for old,new in [
		('PROJECT_NAME',html.escape(project_name)),('PROJECT_LANGUAGE',html.escape(language)),
		('SUMMARY',facts),('REQUESTS',request_items),('WARNINGS',warning_items),
		('INVENTORY_TABLE',render_table(['Type','Symbol','Words','Target','Missing','Status','Examples'],inventory)),
		('TARGETED_TABLE',render_table(['Case','Graphemes','G position','Phonemes','P position','Words','Target','Missing','Status','Corpus examples','Illustrative examples','Request'],targeted)),
		('POSITIONS_TABLE',render_table(['Pattern','Position','Words','Examples'],positions)),
		('FILE_LINKS',file_links),
	]:
		markup = markup.replace(old,new)
	#ENDFOR
	path.write_text(markup,encoding='utf-8')
#ENDDEF

########################################################################
#MAIN WORKFLOW
########################################################################

def run(project_cfg):
	project_cfg,project,base,paths,cfg,graphemes,phonemes = load_settings(project_cfg)
	out = paths['CORPUS_RESULTS_DIR']
	out.mkdir(parents=True,exist_ok=True)
	log,log_path = prepare_log(paths['LOGS_DIR']/'corpus')
	log.info('Corpus validation started; project=%s',project['PROJECT_NAME'])
	log.info('Corpus input=%s',paths['TRAINING_CORPUS_FILE'])
	try:
		records,duplicate_warnings = read_corpus(paths['TRAINING_CORPUS_FILE'])
		inventory,req_inventory = analyze_coverage(records,cfg,graphemes,phonemes)
		targeted,req_targeted = analyze_targeted(records,cfg)
		positions = analyze_positions(records,cfg)
		warnings = duplicate_warnings + inventory_warnings(records,graphemes,phonemes)
		requests = sorted(req_inventory + req_targeted,key=lambda x:(x[0],x[1],x[3]))
		missing_inventory = sum(row[4] > 0 for row in inventory)
		missing_targeted = sum(row[7] > 0 for row in targeted)
		sha_corpus = hashlib.sha256(paths['TRAINING_CORPUS_FILE'].read_bytes()).hexdigest()
		digest = hashlib.sha256()
		for p in (paths['TRAINING_CORPUS_FILE'],paths['GRAPHEMES_FILE'],paths['PHONEMES_FILE'],paths['CORPUS_CONFIG_FILE']):
			digest.update(p.name.encode('utf-8')+b'\0'+p.read_bytes()+b'\0')
		#ENDFOR
		sha_analysis = digest.hexdigest()
		date = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
		previous_path = out/'previous_state.json'
		previous = json.loads(previous_path.read_text(encoding='utf-8')) if previous_path.is_file() else None
		current = {word:' '.join(phones) for word,phones in records.items()}
		older = previous.get('records',{}) if previous else {}
		added = sorted(set(current)-set(older))
		removed = sorted(set(older)-set(current))
		changed = sorted(word for word in set(current)&set(older) if current[word] != older[word])
		changed_lines = ['CORPUS CHANGES','==============','']
		if previous is None:
			changed_lines.append('First analysis: {} words; no previous version to compare.'.format(len(records)))
		else:
			changed_lines += [
				'New words ({}): {}'.format(len(added),', '.join(added) or '(none)'),
				'Removed words ({}): {}'.format(len(removed),', '.join(removed) or '(none)'),
				'Changed transcriptions ({}): {}'.format(len(changed),', '.join(changed) or '(none)'),
			]
			changed_lines += ['{}: BEFORE [{}] / NOW [{}]'.format(w,older[w],current[w]) for w in changed]
		#ENDIF
		write_tsv(out/'inventory_coverage.tsv',['type','symbol','words','target','missing','status','corpus_examples'],inventory)
		write_tsv(out/'targeted_coverage.tsv',['name','graphemes','grapheme_position','phonemes','phoneme_position','words','target','missing','status','corpus_examples','illustrative_examples','request'],targeted)
		write_tsv(out/'pattern_positions.tsv',['pattern','position','words','corpus_examples'],positions)
		write_text(out/'coverage_requests.txt',[
			'COVERAGE REQUESTS','=================',
			'No words or pronunciations were generated automatically.',
			'All counts represent DIFFERENT WORDS, not occurrences.',
			'Targeted cases measure co-presence; they do NOT establish G2P alignment.',
			'No unattested word positions are proposed automatically.','',
		]+['{}. [{}] {}'.format(i,item[2],item[3]) for i,item in enumerate(requests,1)] if requests else [
			'COVERAGE REQUESTS','=================',
			'No words or pronunciations were generated automatically.',
			'All counts represent DIFFERENT WORDS, not occurrences.',
			'Targeted cases measure co-presence; they do NOT establish G2P alignment.',
			'No configured coverage goals are currently below target.',
		])
		write_text(out/'quality_warnings.txt',['CORPUS QUALITY','==============','']+warnings if warnings else ['CORPUS QUALITY','==============','','No duplicates or out-of-inventory symbols.'])
		write_text(out/'corpus_changes.txt',changed_lines)
		new_history = update_history(out/'coverage_history.tsv',date,sha_analysis,sha_corpus,len(records),missing_inventory,missing_targeted)
		summary = [
			'Corpus: {}'.format(paths['TRAINING_CORPUS_FILE']),
			'Distinct words: {}'.format(len(records)),
			'Corpus SHA-256: {}'.format(sha_corpus),
			'Graphemes: {}; phonemes: {}; orthographic patterns: {}'.format(len(graphemes),len(phonemes),len(cfg['ORTHOGRAPHIC_PATTERNS'])),
			'Inventory elements below target: {}'.format(missing_inventory),
			'Targeted cases below target: {} / {}'.format(missing_targeted,len(targeted)),
			'Quality warnings: {}'.format(len(warnings)),
			'New history entry: {}'.format('yes' if new_history else 'no (unchanged analysis)'),
			'No partitions were created. The input corpus was not modified.',
		]
		write_text(out/'summary.txt',['CORPUS VALIDATION SUMMARY','=========================']+summary)
		write_json(previous_path,{'corpus_sha256':sha_corpus,'analysis_sha256':sha_analysis,'timestamp_utc':date,'records':current})
		for message in summary:
			log.info('%s',message)
		#ENDFOR
		for warning in warnings:
			log.warning('%s',warning)
		#ENDFOR
		log.info('Reports saved in %s',out)
		report = paths['REPORTS_DIR']/'corpus'/'index.html'
		links = [(name,out/name) for name in [
			'summary.txt','inventory_coverage.tsv','targeted_coverage.tsv','pattern_positions.tsv',
			'coverage_requests.txt','quality_warnings.txt','corpus_changes.txt','coverage_history.tsv',
		]]
		links.append((log_path.name,log_path))
		write_html_report(report,project['PROJECT_NAME'],project['PROJECT_LANGUAGE'],summary,inventory,targeted,positions,requests,warnings,links)
		print('\n'.join(summary))
		print('\nHTML report:',report)
		print('Results directory:',out)
		return {'word_count':len(records),'inventory_below':missing_inventory,'targeted_below':missing_targeted,'warnings':len(warnings),'report':report}
	except Exception as error:
		log.exception('Corpus validation failed: %s',error)
		raise
	#ENDTRY
#ENDDEF


def main():
	cli = argparse.ArgumentParser(description='Language-independent G2P corpus coverage validator.')
	cli.add_argument('--project',default=str(Path(__file__).resolve().parent.parent/'Project_Files'/'Project.cfg'),help='Path to the project root configuration file.')
	args = cli.parse_args()
	try:
		run(args.project)
	except (ConfigurationError, ValueError, OSError, UnicodeError) as error:
		print('ERROR:',error,file=sys.stderr)
		return 1
	#ENDTRY
	return 0
#ENDDEF

########################################################################
#RUN PROGRAM
########################################################################
if __name__ == '__main__':
	sys.exit(main())
#ENDIF
