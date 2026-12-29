#-*- coding: utf-8 -*- 
########################################################################
#transcribe.py (installed in a standalone G2P export)
#Author: Carlos Daniel Hernández Mena
#Date: 2 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage: $ python3 transcribe.py --word méxico
#       $ python3 transcribe.py --sentence "hola mundo"
#       $ python3 transcribe.py --sentence "hola mundo" --sentence-mode joined
#       $ python3 transcribe.py --input words.txt --format tsv
#       $ python3 transcribe.py --verify-only
#Purpose: Standalone deterministic G2P; no training corpus and no EM.
########################################################################
#IMPORTS
########################################################################
import argparse
from bisect import bisect_right
import csv
import hashlib
import io
import json
import sys
import unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / 'runtime' / '004_G2P_Rule_Engine'))
sys.path.insert(0, str(BASE / 'runtime' / '003_G2P_Rule_Format'))
sys.path.insert(0, str(BASE / 'runtime' / '001_Corpus_Validation'))

from config_loader import ConfigurationError, read_inventory, validate_empty_symbol
from Rule_Parser import RLSValidator
from G2P_Engine import RuleEngine, load_lexicon


class BundleError(ValueError):
	pass
#ENDCLASS


def verify_manifest():
	manifest_path = BASE / 'manifest.json'
	if not manifest_path.is_file():
		raise BundleError('manifest.json is missing from the standalone bundle.')
	#ENDIF
	manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
	if manifest.get('format_version') != 1 or not isinstance(manifest.get('files'), dict):
		raise BundleError('Unsupported or invalid manifest format.')
	#ENDIF
	validate_empty_symbol(manifest.get('empty_symbol', '∅'))
	for name, expected in sorted(manifest['files'].items()):
		if name.startswith('/') or '..' in Path(name).parts or '\\' in name:
			raise BundleError('Unsafe manifest entry: {}'.format(name))
		#ENDIF
		path = (BASE / name).resolve()
		try:
			path.relative_to(BASE)
		except ValueError:
			raise BundleError('Manifest entry outside the bundle: {}'.format(name)) from None
		#ENDTRY
		if not path.is_file():
			raise BundleError('Missing bundle file: {}'.format(name))
		#ENDIF
		actual = hashlib.sha256(path.read_bytes()).hexdigest()
		if actual != expected:
			raise BundleError('Bundle file changed: {}. Re-export the G2P to update it.'.format(name))
		#ENDIF
	#ENDFOR
	return manifest
#ENDDEF


def load_engine(manifest=None):
	data = BASE / 'linguistic'
	graphemes = read_inventory(data / 'Graphemes.grp', 'Graphemes.grp', single_character=True)
	phonemes = read_inventory(data / 'Phonemes.phn', 'Phonemes.phn')
	if manifest is None:
		manifest = verify_manifest()
	empty_symbol = validate_empty_symbol(manifest.get('empty_symbol', '∅'), phonemes)
	rules_path = data / 'G2P_Rules.rls'
	validator = RLSValidator(rules_path.read_text(encoding='utf-8-sig'),graphemes,phonemes,empty_symbol)
	if not validator.validate():
		messages = ['{} (line {}): {}'.format(d.code,d.line,d.message) for d in validator.diagnostics if d.severity=='ERROR']
		raise BundleError('Invalid G2P rules: {}'.format(' | '.join(messages)))
	#ENDIF
	lexicon, locations, diagnostics = load_lexicon(data / 'Lexical_Exceptions.lst',graphemes,phonemes,empty_symbol)
	problems = [d for d in diagnostics if d['severity']=='ERROR']
	if problems:
		raise BundleError('Invalid lexical exceptions: {}'.format(' | '.join(d['message'] for d in problems)))
	#ENDIF
	compiled = {'categories':validator.categories,'rules':validator.rules,
		'grapheme_inventory':graphemes,'phoneme_inventory':phonemes,'empty_symbol':empty_symbol}
	return RuleEngine(compiled, lexicon, locations)
#ENDDEF


def get_words(args):
	words = list(args.words) + list(args.word or [])
	if args.input:
		path = Path(args.input).expanduser()
		if not path.is_file():
			raise BundleError('Input word file not found: {}'.format(path))
		#ENDIF
		for number,raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(),1):
			item=raw.strip()
			if not item or item.startswith('#'):
				continue
			#ENDIF
			if len(item.split()) != 1:
				raise BundleError('{}:{}: expected one orthographic word per line.'.format(path,number))
			#ENDIF
			words.append(item)
		#ENDFOR
	#ENDIF
	return words
#ENDDEF


def serialize(rows, output_format, empty_symbol='∅'):
	if output_format == 'jsonl':
		return ''.join(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n' for row in rows)
	#ENDIF
	if output_format == 'tsv':
		stream = io.StringIO()
		writer = csv.writer(stream,delimiter='\t',lineterminator='\n')
		writer.writerow(['word','status','phonemes','source','diagnostic_codes'])
		for row in rows:
			writer.writerow([row['word'],row['status'],' '.join(row['phonemes']) if row['status']=='OK' else '',
				row['source'],'; '.join(d['code'] for d in row['diagnostics'])])
		#ENDFOR
		return stream.getvalue()
	#ENDIF
	return ''.join('{} -> {} [{}]{}\n'.format(row['word'],
		(' '.join(row['phonemes']) or empty_symbol) if row['status']=='OK' else '—',row['status'],
		' ({})'.format('; '.join(d['code'] for d in row['diagnostics'] if d['severity']!='INFO')) if any(d['severity']!='INFO' for d in row['diagnostics']) else '') for row in rows)
#ENDDEF



def read_sentences(args):
	"""Collect normalized, unpunctuated sentences; one sentence per line."""
	collected = [(value, '--sentence') for value in (args.sentence or [])]
	if args.sentence_input:
		path = Path(args.sentence_input).expanduser()
		if not path.is_file():
			raise BundleError('Sentence input file not found: {}'.format(path))
		#ENDIF
		for number, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
			if not raw.strip() or raw.lstrip().startswith('#'):
				continue
			#ENDIF
			collected.append((raw, '{}:{}'.format(path, number)))
		#ENDFOR
	#ENDIF
	if not collected:
		raise BundleError('No sentences provided. Use --sentence or --sentence-input.')
	#ENDIF
	sentences = []
	for raw, origin in collected:
		text = unicodedata.normalize('NFC', raw.strip())
		if not text:
			raise BundleError('{}: sentence must not be empty.'.format(origin))
		#ENDIF
		if text != text.lower():
			raise BundleError('{}: sentences must be lowercase (do not silently lowercase input).'.format(origin))
		#ENDIF
		if any(unicodedata.category(char).startswith('P') for char in text):
			raise BundleError('{}: sentences must not contain punctuation; normalize the input first.'.format(origin))
		#ENDIF
		sentences.append(' '.join(text.split()))
	#ENDFOR
	return sentences
#ENDDEF


def joined_word_boundaries(result, words, empty_symbol='∅'):
	"""Align original orthographic word boundaries using the CHOSEN rule trace.

	This is a display aid, NOT independent word transcriptions. A rule whose
	orthographic input spans a removed space cannot have its output phonemes
	assigned to either side without inventing an internal grapheme alignment.
	Likewise, whole-string lexical exceptions contain no rule trace.
	"""
	if result.get('status') != 'OK':
		return None, 'The joined transcription is incomplete.'
	#ENDIF
	if len(words) == 1:
		return [list(result['phonemes'])], ''
	#ENDIF
	if result.get('source') != 'rules':
		return None, 'Whole-string lexical exceptions do not provide a word-level alignment.'
	#ENDIF
	boundaries = []
	position = 0
	for word in words[:-1]:
		position += len(word)
		boundaries.append(position)
	#ENDFOR
	groups = [[] for _ in words]
	last_end = 0
	for step in result.get('trace', []):
		start = step.get('position')
		spelling = step.get('input', '')
		phonemes = step.get('output', [])
		if not isinstance(start, int) or not isinstance(spelling, str) or not spelling or start != last_end or not isinstance(phonemes, list):
			return None, 'No usable complete rule alignment is available.'
		#ENDIF
		end = start + len(spelling)
		if any(start < boundary < end for boundary in boundaries):
			return None, 'A rule on line {} spans an original word boundary.'.format(step.get('line', '?'))
		#ENDIF
		groups[bisect_right(boundaries, start)].extend(phonemes)
		last_end = end
	#ENDFOR
	if last_end != len(''.join(words)) or [phoneme for group in groups for phoneme in group] != result.get('phonemes'):
		return None, 'The rule trace does not match the joined transcription.'
	#ENDIF
	return groups, ''
#ENDDEF


def transcribe_sentence(engine, sentence, mode='words', show_word_boundaries=False, empty_symbol='∅'):
	"""Either transcribe words individually or concatenate spelling before a SINGLE rule pass.

	Joined mode deliberately removes every inter-word boundary: word-edge rules
	then see the entire string, and lexical exceptions match the entire string
	only. Neither mode adds TTS prosody or phonology not expressed by the rules.
	"""
	if mode == 'joined':
		original_words = sentence.split(' ')
		joined = ''.join(original_words)
		result = engine.transcribe(joined)
		row = {'sentence': sentence, 'mode': 'joined', 'joined_input': joined,
			'status': 'OK' if result['status'] == 'OK' else 'INCOMPLETE',
			'transcription': result}
		if show_word_boundaries:
			groups, note = joined_word_boundaries(result, original_words, empty_symbol)
			row['boundary_status'] = 'ALIGNED' if groups is not None else 'UNAVAILABLE'
			row['boundary_note'] = note
			row['phonemes_by_original_word'] = groups
			row['boundary_display'] = ' | '.join(' '.join(group) or empty_symbol for group in groups) if groups is not None else None
		#ENDIF
		return row
	#ENDIF
	words = [engine.transcribe(token) for token in sentence.split(' ')]
	return {'sentence': sentence,
		'status': 'OK' if all(word['status'] == 'OK' for word in words) else 'INCOMPLETE',
		'words': words}
#ENDDEF


def serialize_sentences(rows, output_format, empty_symbol='∅'):
	"""Separate phoneme groups by |. Never pretend uncovered words are OK."""
	if output_format == 'jsonl':
		return ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows)
	#ENDIF
	# This branch is deliberately separate: existing word-boundary formats
	# must remain byte-for-byte compatible with Preview 0.2.42.
	if rows and rows[0].get('mode') == 'joined':
		def single_phonemes(row):
			word = row['transcription']
			return (' '.join(word['phonemes']) or empty_symbol) if word['status'] == 'OK' else '—'
		#ENDDEF
		def problem_codes(row):
			return '; '.join(d['code'] for d in row['transcription']['diagnostics'] if d['severity'] != 'INFO')
		#ENDDEF
		with_boundaries = any('boundary_status' in row for row in rows)
		if output_format == 'tsv':
			stream = io.StringIO()
			writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
			header = ['sentence', 'joined_input', 'status', 'phonemes', 'source', 'diagnostic_codes']
			if with_boundaries:
				header += ['phonemes_by_original_word', 'boundary_status', 'boundary_note']
			#ENDIF
			writer.writerow(header)
			for row in rows:
				fields = [row['sentence'], row['joined_input'], row['status'],
					single_phonemes(row), row['transcription']['source'], problem_codes(row)]
				if with_boundaries:
					fields += [row.get('boundary_display') or '', row.get('boundary_status', ''), row.get('boundary_note', '')]
				#ENDIF
				writer.writerow(fields)
			#ENDFOR
			return stream.getvalue()
		#ENDIF
		def display(row):
			if row.get('boundary_status') == 'ALIGNED':
				return row['boundary_display']
			return single_phonemes(row)
		#ENDDEF
		def boundary_note(row):
			return ' (Word boundaries unavailable: {})'.format(row['boundary_note']) if row.get('boundary_status') == 'UNAVAILABLE' else ''
		#ENDDEF
		return ''.join('{} -> {} -> {} [{}]{}{}\n'.format(row['sentence'], row['joined_input'],
			display(row), row['status'],
			' ({})'.format(problem_codes(row)) if problem_codes(row) else '', boundary_note(row)) for row in rows)
	#ENDIF
	def groups(row):
		return ' | '.join(((' '.join(word['phonemes']) or empty_symbol) if word['status'] == 'OK' else '—')
			for word in row['words'])
	#ENDDEF
	if output_format == 'tsv':
		stream = io.StringIO()
		writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
		writer.writerow(['sentence', 'status', 'phonemes_by_word', 'word_statuses', 'diagnostic_codes'])
		for row in rows:
			writer.writerow([row['sentence'], row['status'], groups(row),
				' | '.join(word['status'] for word in row['words']),
				'; '.join('{}:{}'.format(word['word'], d['code'])
					for word in row['words'] for d in word['diagnostics'] if d['severity'] != 'INFO')])
		#ENDFOR
		return stream.getvalue()
	#ENDIF
	return ''.join('{} -> {} [{}]{}\n'.format(row['sentence'], groups(row), row['status'],
		' ({})'.format('; '.join('{}:{}'.format(word['word'], d['code'])
			for word in row['words'] for d in word['diagnostics'] if d['severity'] != 'INFO'))
		if row['status'] != 'OK' else '') for row in rows)
#ENDDEF


def main(argv=None):
	parser=argparse.ArgumentParser(description='Standalone deterministic G2P. No training corpus, EM, or installation required.')
	parser.add_argument('words',nargs='*',help='Orthographic words to transcribe')
	parser.add_argument('--word',action='append',help='Additional word (repeatable)')
	parser.add_argument('--input',help='UTF-8 text file, one word per line')
	parser.add_argument('--sentence',action='append',help='Normalized lowercase sentence without punctuation (repeatable)')
	parser.add_argument('--sentence-input',help='UTF-8 text file, one normalized sentence per line')
	parser.add_argument('--sentence-mode', choices=['words', 'joined'], default='words',
		help='words (default): transcribe each word separately; joined: concatenate spelling and transcribe once')
	parser.add_argument('--show-word-boundaries', action='store_true',
		help='joined mode only: display original word boundaries when the chosen rule trace supports unambiguous alignment')
	parser.add_argument('--format',choices=['plain','tsv','jsonl'],default='plain')
	parser.add_argument('--output',help='Output file (stdout if omitted)')
	parser.add_argument('--verify-only',action='store_true',help='Verify checksum manifest and linguistic rule validity')
	args=parser.parse_args(argv)
	try:
		manifest=verify_manifest()
		engine=load_engine(manifest)
		if args.verify_only:
			print('PASS: standalone bundle integrity, rules and lexicon. {} mapping rules, {} lexical exceptions.'.format(
				sum(r['kind']=='MAP' for r in engine.rules),len(engine.lexicon)))
			return 0
		#ENDIF
		sentence_mode = bool(args.sentence or args.sentence_input)
		if args.sentence_mode != 'words' and not sentence_mode:
			raise BundleError('--sentence-mode joined requires --sentence or --sentence-input.')
		#ENDIF
		if args.show_word_boundaries and (not sentence_mode or args.sentence_mode != 'joined'):
			raise BundleError('--show-word-boundaries requires --sentence-mode joined with sentence input.')
		#ENDIF
		if sentence_mode and (args.words or args.word or args.input):
			raise BundleError('Sentence and word inputs cannot be mixed. Run them separately.')
		#ENDIF
		if sentence_mode:
			results = [transcribe_sentence(engine, sentence, args.sentence_mode,
				args.show_word_boundaries, manifest.get('empty_symbol', '∅')) for sentence in read_sentences(args)]
			output = serialize_sentences(results, args.format, manifest.get('empty_symbol', '∅'))
		else:
			words = get_words(args)
			if not words:
				parser.error('Specify a word, --word, --input, --sentence, or --sentence-input; use --verify-only to test this bundle.')
			#ENDIF
			results = [engine.transcribe(word) for word in words]
			output = serialize(results, args.format, manifest.get('empty_symbol', '∅'))
		#ENDIF
		if args.output:
			path=Path(args.output).expanduser()
			path.parent.mkdir(parents=True,exist_ok=True)
			path.write_text(output,encoding='utf-8')
			print('Wrote {} rows to {}'.format(len(results),path),file=sys.stderr)
		else:
			sys.stdout.write(output)
		#ENDIF
		return 0 if all(r['status']=='OK' for r in results) else 1
	except (BundleError, ConfigurationError, OSError, UnicodeError, ValueError) as error:
		print('ERROR: {}'.format(error),file=sys.stderr)
		return 2
	#ENDTRY
#ENDDEF


if __name__=='__main__':
	sys.exit(main())
#ENDIF
