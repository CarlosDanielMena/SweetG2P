#-*- coding: utf-8 -*- 
########################################################################
#Rule_Parser.py
#Author: Carlos Daniel Hernández Mena
#Date: 2 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage:
#    $ python3 Rule_Parser.py --project ../Project_Files/Project.cfg
#Purpose: Validate the .rls language; DO NOT transcribe words (stage 004).
#Requires: Python 3 standard library and stage 001 shared config loader.
########################################################################
#IMPORTS
########################################################################
import argparse
import datetime
import hashlib
import html
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / '001_Corpus_Validation'))
from config_loader import (ConfigurationError, load_declarative_config,
						   project_path, read_inventory, resolve_base)

PROJECT_NAMES = {
	'PROJECT_NAME','PROJECT_LANGUAGE','PROJECT_BASE_DIR',
	'TRAINING_CORPUS_FILE','GRAPHEMES_FILE','PHONEMES_FILE',
	'CORPUS_CONFIG_FILE','EM_CONFIG_FILE','G2P_CONFIG_FILE',
	'G2P_RULES_FILE','LEXICAL_EXCEPTIONS_FILE',
	'CORPUS_RESULTS_DIR','EM_RESULTS_DIR','G2P_RESULTS_DIR',
	'LOGS_DIR','REPORTS_DIR','EMPTY_SYMBOL',
}
CATEGORY_NAME = re.compile(r'^[A-Z][A-Z0-9_]*$')
CATEGORY_DEF = re.compile(r'^([A-Z][A-Z0-9_]*)\s*=\s*\{(.*)\}$')
CONTEXT_TOKEN = re.compile(r'^\{([A-Z][A-Z0-9_]*)\}$')
RULE_LINE = re.compile(r'^(.+?)\s*->\s*(.+?)(?:\s*/\s*(.+))?$')
RESERVED_INPUT = set('[]{}_/,#') | {'-', '>'}
RESERVED_OUTPUT = {'->', '/', '#', '[', ']', '{', '}', '_'}

########################################################################
#DIAGNOSTIC AND PARSER DATA
########################################################################
@dataclass
class Diagnostic:
	severity: str
	code: str
	line: int
	message: str
	advice: str = ''
	source: str = ''
#ENDCLASS


class RLSValidator:
	def __init__(self, source_text, graphemes, phonemes, empty_symbol='∅'):
		self.source_text = unicodedata.normalize('NFC', source_text)
		self._source_lines = self.source_text.splitlines()
		self.graphemes = set(graphemes)
		self.phonemes = set(phonemes)
		self.empty_symbol = empty_symbol
		self.categories = {}
		self.rules = []
		self.diagnostics = []
		self._definitions = []
		self._raw_rules = []
	#ENDDEF

	def note(self, severity, code, line, message, advice=''):
		# Preserve the original offending instruction for actionable diagnostics.
		source = self._source_lines[line - 1].strip() if 1 <= line <= len(self._source_lines) else ''
		self.diagnostics.append(Diagnostic(severity, code, line, message, advice, source))
	#ENDDEF

	def valid_input(self, spelling, line, role):
		if not spelling or any(char.isspace() for char in spelling):
			self.note('ERROR', 'RLS-E003', line, '{} must be a nonempty orthographic sequence without spaces: {!r}'.format(role, spelling))
			return False
		#ENDIF
		if any(char in RESERVED_INPUT for char in spelling):
			self.note('ERROR', 'RLS-E003', line, '{} contains a reserved syntax character: {!r}'.format(role, spelling))
			return False
		#ENDIF
		unknown = sorted(set(spelling) - self.graphemes)
		if unknown:
			self.note('ERROR', 'RLS-E003', line, '{} contains characters absent from Graphemes.grp: {}'.format(role, ', '.join(unknown)))
			return False
		#ENDIF
		return True
	#ENDDEF

	def parse_category(self, lineno, content):
		match = CATEGORY_DEF.fullmatch(content)
		if not match:
			self.note('ERROR', 'RLS-E001', lineno, 'Invalid category declaration.', 'Expected NAME = {a, b, rr}; use uppercase category names and no quotes.')
			return
		#ENDIF
		name = match.group(1)
		if name in self.categories:
			self.note('ERROR', 'RLS-E005', lineno, 'Category {!r} is declared more than once.'.format(name))
			return
		#ENDIF
		body = match.group(2).strip()
		entries = [part.strip() for part in body.split(',')] if body else []
		seen = set()
		valid = True
		for entry in entries:
			if not entry:
				self.note('ERROR', 'RLS-E001', lineno, 'Empty element in category {!r}.'.format(name))
				valid = False
				continue
			#ENDIF
			if entry in seen:
				self.note('ERROR', 'RLS-E004', lineno, 'Duplicate element {!r} in category {!r}.'.format(entry, name))
				valid = False
			#ENDIF
			seen.add(entry)
			if not self.valid_input(entry, lineno, 'Category element'):
				valid = False
			#ENDIF
		#ENDFOR
		if not entries:
			self.note('WARNING', 'RLS-W002', lineno, 'Category {!r} is empty and cannot match any context.'.format(name))
		#ENDIF
		if valid:
			self.categories[name] = {'elements': entries, 'line': lineno}
		#ENDIF
	#ENDDEF

	def parse_context_side(self, tokens, lineno, side):
		parsed = []
		for index, token in enumerate(tokens):
			if token in ('[', ']'):
				if (token == '[' and (side != 'left' or index != 0)) or (token == ']' and (side != 'right' or index != len(tokens)-1)):
					self.note('ERROR', 'RLS-E007', lineno, 'Word boundary {!r} occurs in an invalid context position.'.format(token), 'Use [ only at the start of left context and ] only at the end of right context.')
					return None
				#ENDIF
				parsed.append({'type': 'boundary', 'value': 'START' if token == '[' else 'END'})
				continue
			#ENDIF
			match = CONTEXT_TOKEN.fullmatch(token)
			if match:
				name = match.group(1)
				if name not in self.categories:
					self.note('ERROR', 'RLS-E002', lineno, 'Undefined orthographic category {!r}.'.format(name), 'Declare it using NAME = {a, b, rr}.')
					return None
				#ENDIF
				parsed.append({'type':'category', 'value':name})
				continue
			#ENDIF
			if token.startswith('{') or token.endswith('}') or token == '_' or token in ('/', '->'):
				self.note('ERROR', 'RLS-E007', lineno, 'Invalid context token {!r}.'.format(token))
				return None
			#ENDIF
			if not self.valid_input(token, lineno, 'Literal context'):
				return None
			#ENDIF
			parsed.append({'type':'literal', 'value':token})
		#ENDFOR
		return parsed
	#ENDDEF

	def parse_rule(self, lineno, content):
		forbidden = content.startswith('FORBID ')
		body = content[len('FORBID '):].strip() if forbidden else content
		match = RULE_LINE.fullmatch(body)
		if not match:
			self.note('ERROR', 'RLS-E001', lineno, 'Invalid mapping syntax.', 'Use input -> phoneme tokens / left _ right, or FORBID input -> phoneme tokens.')
			return
		#ENDIF
		spelling = match.group(1).strip()
		output_raw = match.group(2).strip()
		context_raw = match.group(3)
		if not self.valid_input(spelling, lineno, 'Rule input'):
			return
		#ENDIF
		outputs = output_raw.split()
		if outputs == [self.empty_symbol]:
			outputs = []
		elif not outputs or self.empty_symbol in outputs or any(token not in self.phonemes or token in RESERVED_OUTPUT for token in outputs):
			self.note('ERROR', 'RLS-E003', lineno, 'Invalid phoneme output {!r}.'.format(output_raw), 'Use whitespace-separated tokens in Phonemes.phn; use {} alone for deletion.'.format(self.empty_symbol))
			return
		#ENDIF
		left = []
		right = []
		if context_raw is not None:
			tokens = context_raw.split()
			if tokens.count('_') != 1:
				self.note('ERROR', 'RLS-E006', lineno, 'Context must contain exactly one standalone _ marker.', 'Separate the marker and context atoms with spaces.')
				return
			#ENDIF
			marker = tokens.index('_')
			if not tokens[:marker] and not tokens[marker + 1:]:
				self.note('ERROR', 'RLS-E006', lineno, 'An empty context is redundant: omit the / clause.')
				return
			#ENDIF
			left = self.parse_context_side(tokens[:marker], lineno, 'left')
			right = self.parse_context_side(tokens[marker + 1:], lineno, 'right')
			if left is None or right is None:
				return
			#ENDIF
		#ENDIF
		self.rules.append({'kind':'FORBID' if forbidden else 'MAP', 'input':spelling,
			'output':outputs, 'left':left, 'right':right, 'line':lineno})
	#ENDDEF

	def analyze_duplicates(self):
		seen = {}
		for rule in self.rules:
			key = (rule['kind'],rule['input'],
				tuple((x['type'], x['value']) for x in rule['left']),
				tuple((x['type'], x['value']) for x in rule['right']))
			output = tuple(rule['output'])
			if key in seen:
				prior = seen[key]
				if prior['output'] == rule['output']:
					# Repeated identical instructions are a structural error, not a
					# harmless warning: each rule must have one authoritative source.
					self.note('ERROR', 'RLS-E009', rule['line'],
						'Duplicate {} rule; first occurrence at line {}.'.format(rule['kind'], prior['line']),
						'Remove one of the identical instructions; contextual variants with different contexts remain allowed.')
				elif rule['kind'] == 'MAP':
					self.note('ERROR', 'RLS-E008', rule['line'],
						'Conflicting mappings for the same input and context; prior rule at line {}.'.format(prior['line']),
						'Refine one context or remove the contradictory mapping.')
				else:
					# Multiple FORBID outputs are legitimate constraints on same input/context.
					pass
				#ENDIF
			else:
				seen[key] = rule
			#ENDIF
		#ENDFOR
	#ENDDEF

	def validate(self):
		# Two passes permit category declarations after the rules that reference them.
		for lineno, original in enumerate(self.source_text.splitlines(), 1):
			line = original.split('#', 1)[0].strip()
			if not line:
				continue
			#ENDIF
			if '=' in line and '->' not in line:
				self._definitions.append((lineno,line))
			else:
				self._raw_rules.append((lineno,line))
			#ENDIF
		#ENDFOR
		for lineno, line in self._definitions:
			self.parse_category(lineno,line)
		#ENDFOR
		for lineno, line in self._raw_rules:
			self.parse_rule(lineno,line)
		#ENDFOR
		self.analyze_duplicates()
		self.diagnostics.sort(key=lambda d: (d.line, {'ERROR':0, 'WARNING':1, 'INFO':2}[d.severity], d.code))
		return not any(item.severity == 'ERROR' for item in self.diagnostics)
	#ENDDEF
#ENDCLASS


########################################################################
#PROJECT CONFIGURATION AND REPORTING
########################################################################
def load_project(project_file):
	project_file = Path(project_file).expanduser().resolve()
	settings = load_declarative_config(project_file, PROJECT_NAMES,
		required_names={'PROJECT_BASE_DIR','G2P_RULES_FILE','GRAPHEMES_FILE','PHONEMES_FILE','G2P_RESULTS_DIR','LOGS_DIR','REPORTS_DIR','EMPTY_SYMBOL'})
	base = resolve_base(project_file, settings['PROJECT_BASE_DIR'])
	paths = {}
	for name in ('G2P_RULES_FILE','GRAPHEMES_FILE','PHONEMES_FILE','G2P_RESULTS_DIR','LOGS_DIR','REPORTS_DIR'):
		paths[name] = project_path(base, settings[name], name)
	#ENDFOR
	return settings, paths
#ENDDEF


def display_path(path, start):
	from os.path import relpath
	return relpath(str(path), str(start)).replace('\\', '/')
#ENDDEF


def render_html(project_name, source, valid, validator, json_path, compiled_path, log_path, report_path):
	counts = Counter(d.severity for d in validator.diagnostics)
	def esc(value):
		return html.escape(str(value), quote=True)
	#ENDDEF
	def table_row(item):
		return ('<tr><td><span class="sev {}">{}</span></td><td><code>{}</code></td><td>{}</td><td>{}</td></tr>'.format(
			item.severity.lower(),esc(item.severity),esc(item.code),item.line,
			esc(item.message + ('  ' + item.advice if item.advice else ''))))
	#ENDDEF
	diagnostics = ''.join(table_row(d) for d in validator.diagnostics) or '<tr><td colspan="4">No diagnostic issues.</td></tr>'
	categories = ''.join('<tr><td><code>{}</code></td><td>{}</td><td>{}</td></tr>'.format(
		esc(name), esc(', '.join(detail['elements']) or '(empty)'), detail['line'])
		for name, detail in sorted(validator.categories.items())) or '<tr><td colspan="3">No categories defined.</td></tr>'
	rules = ''.join('<tr><td><code>{}</code></td><td><code>{}</code></td><td><code>{}</code></td><td>{}</td></tr>'.format(
		esc(rule['kind']),esc(rule['input'] + ' → ' + (' '.join(rule['output']) or validator.empty_symbol)),
		esc(' '.join([atom['value'] if atom['type'] != 'category' else '{'+atom['value']+'}' for atom in rule['left']] + ['_'] + [atom['value'] if atom['type'] != 'category' else '{'+atom['value']+'}' for atom in rule['right']]) if (rule['left'] or rule['right']) else '(general)'), rule['line'])
		for rule in validator.rules) or '<tr><td colspan="4">No rules defined.</td></tr>'
	status = 'VALID' if valid else 'FAILED'
	def relative_link(path):
		return esc(quote(display_path(path, report_path.parent), safe='/.-_'))
	#ENDDEF
	links = '<a href="{}">diagnostics.json</a>'.format(relative_link(json_path))
	if valid:
		links += ' · <a href="{}">parsed_rules.json</a>'.format(relative_link(compiled_path))
	#ENDIF
	links += ' · <a href="{}">execution log</a>'.format(relative_link(log_path))
	template = '''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>G2P Rule Format · Validation</title>
<style>
:root { color-scheme:light; } * {box-sizing:border-box} body{margin:0;font:15px/1.58 system-ui,-apple-system,Segoe UI,Arial,sans-serif;color:#23324a;background:#f7f9fc}
header{background:#162a46;color:#fff;padding:36px max(20px,calc((100vw - 1150px)/2));}header h1{margin:0;font-size:30px}header p{color:#d5e2f4;margin:.4rem 0 0}
main{max-width:1150px;margin:0 auto;padding:24px 20px 65px}nav{display:flex;gap:14px;flex-wrap:wrap;margin:0 0 22px}nav a,a{color:#145da0}section{background:#fff;border:1px solid #e0e7ee;border-radius:12px;padding:23px;margin:0 0 20px;box-shadow:0 1px 2px #b5c2d222}
h2{font-size:20px;margin:0 0 14px}p{margin:.5rem 0} .metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:10px;margin:16px 0}.metric{border:1px solid #e1e9f2;border-radius:10px;padding:15px;background:#f7faff}.metric b{display:block;font-size:24px}
.status{font-weight:750;color:#146d40}.status.bad{color:#b02b2b}.sev{font-weight:700}.sev.error{color:#a72231}.sev.warning{color:#9b6300}.sev.info{color:#155c9c}
.table-wrap{overflow-x:auto;overflow-y:visible}table{width:100%;border-collapse:collapse;text-align:left;min-width:590px}th,td{border-bottom:1px solid #e6ecf3;padding:10px 12px;vertical-align:top}th{background:#f0f5fa;font-weight:650}code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}footer{color:#6b7689;font-size:13px;margin:20px 0}
</style></head><body><header><h1>G2P · Rule Format Validation</h1><p>Project: {project}</p></header>
<main><nav><a href="#summary">Summary</a><a href="#diagnostics">Diagnostics</a><a href="#categories">Categories</a><a href="#rules">Rules</a><a href="#exports">Files</a></nav>
<section id="summary"><h2>Validation summary</h2><p class="status {bad}">{status}</p>
<div class="metrics"><div class="metric"><b>{nc}</b>Categories</div><div class="metric"><b>{nr}</b>Parsed instructions</div><div class="metric"><b>{ne}</b>Errors</div><div class="metric"><b>{nw}</b>Warnings</div></div>
<p>This stage validates the formal rule language. It does not transcribe or evaluate pronunciations.</p></section>
<section id="diagnostics"><h2>Actionable diagnostics</h2><div class="table-wrap"><table><thead><tr><th>Level</th><th>Code</th><th>Line</th><th>Explanation and suggested action</th></tr></thead><tbody>{diagnostics}</tbody></table></div></section>
<section id="categories"><h2>Orthographic categories</h2><div class="table-wrap"><table><thead><tr><th>Name</th><th>Elements</th><th>Source line</th></tr></thead><tbody>{categories}</tbody></table></div></section>
<section id="rules"><h2>Parsed instructions</h2><div class="table-wrap"><table><thead><tr><th>Type</th><th>Correspondence</th><th>Context</th><th>Source line</th></tr></thead><tbody>{rules}</tbody></table></div></section>
<section id="exports"><h2>Structured results</h2><p>{links}</p><p>The compiled rule model is exported only after successful validation. Execution logs are always preserved.</p></section>
<footer>Static offline HTML · One continuous vertically scrolling page · No internal vertical scroll areas</footer></main></body></html>'''
	fields = {'project':esc(project_name), 'bad':'' if valid else 'bad', 'status':status,
		'nc':len(validator.categories),'nr':len(validator.rules),'ne':counts['ERROR'],'nw':counts['WARNING'],
		'diagnostics':diagnostics,'categories':categories,'rules':rules,'links':links}
	for key, value in fields.items():
		template = template.replace('{' + key + '}', str(value))
	#ENDFOR
	return template
#ENDDEF


def compile_project(project_file):
	settings, paths = load_project(project_file)
	graphemes = read_inventory(paths['GRAPHEMES_FILE'], 'Graphemes.grp', single_character=True)
	phonemes = read_inventory(paths['PHONEMES_FILE'], 'Phonemes.phn')
	path = paths['G2P_RULES_FILE']
	if not path.is_file():
		raise ConfigurationError('Rule file not found: {}'.format(path))
	#ENDIF
	text = path.read_text(encoding='utf-8-sig')
	if settings['EMPTY_SYMBOL'] in phonemes:
		raise ConfigurationError('EMPTY_SYMBOL must not be listed in Phonemes.phn.')
	#ENDIF
	validator = RLSValidator(text, graphemes, phonemes, settings['EMPTY_SYMBOL'])
	valid = validator.validate()
	if valid:
		validator.note('INFO', 'RLS-I001', 0, 'Rule source parsed successfully; ready for stage 004 engine integration.')
	#ENDIF
	result_dir = paths['G2P_RESULTS_DIR'] / 'rule_format'
	report_dir = paths['REPORTS_DIR'] / 'g2p' / 'rule_format'
	logs_dir = paths['LOGS_DIR'] / 'g2p'
	for folder in (result_dir,report_dir,logs_dir):
		folder.mkdir(parents=True, exist_ok=True)
	#ENDFOR
	stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
	diagnostic_path = result_dir / 'diagnostics.json'
	compiled_path = result_dir / 'parsed_rules.json'
	report_path = report_dir / 'index.html'
	log_path = logs_dir / ('rules_' + stamp + '.log')
	metadata = {'format_version':1,'valid':valid, 'source':str(path),
		'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
		'category_count':len(validator.categories),'instruction_count':len(validator.rules),
		'diagnostics':[asdict(item) for item in validator.diagnostics]}
	diagnostic_path.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
	if valid:
		compiled = {'format_version':1,'project_name':settings.get('PROJECT_NAME','Unnamed project'),
			'source_sha256':metadata['source_sha256'],
			'categories':validator.categories,'rules':validator.rules,
			'grapheme_inventory':graphemes,'phoneme_inventory':phonemes,
			'empty_symbol':settings['EMPTY_SYMBOL']}
		compiled_path.write_text(json.dumps(compiled,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
	elif compiled_path.exists():
		# An old successful compilation must never look current after a failed validation.
		compiled_path.unlink()
	#ENDIF
	report_path.write_text(render_html(settings.get('PROJECT_NAME','Unnamed project'), path,valid,validator,diagnostic_path,compiled_path,log_path,report_path),encoding='utf-8')
	counts = Counter(d.severity for d in validator.diagnostics)
	log_lines = ['Rule format validation: {}'.format('PASS' if valid else 'FAILED'),
		'Rule source: {}'.format(path),'SHA-256: {}'.format(metadata['source_sha256']),
		'Categories: {}; parsed instructions: {}'.format(len(validator.categories),len(validator.rules)),
		'Errors: {}; warnings: {}'.format(counts['ERROR'],counts['WARNING'])]
	for d in validator.diagnostics:
		log_lines.append('{} [{}:{}] {}: {}'.format(d.severity,path.name,d.line,d.code,d.message))
	#ENDFOR
	log_lines.extend(['HTML report: {}'.format(report_path),'Results: {}'.format(result_dir)])
	log_path.write_text('\n'.join(log_lines)+'\n',encoding='utf-8')
	return valid,log_lines,report_path,compiled_path,metadata
#ENDDEF


def main():
	parser = argparse.ArgumentParser(description='Validate G2P_Rules.rls without executing arbitrary code or transcribing words.')
	parser.add_argument('--project',default=str(ROOT / 'Project_Files' / 'Project.cfg'))
	args = parser.parse_args()
	try:
		valid, lines, report, compiled, metadata = compile_project(args.project)
	except (ConfigurationError, OSError, UnicodeError) as error:
		print('ERROR: {}'.format(error),file=sys.stderr)
		return 2
	#ENDTRY
	for line in lines:
		print(line)
	#ENDFOR
	return 0 if valid else 1
#ENDDEF


if __name__ == '__main__':
	sys.exit(main())
#ENDIF
