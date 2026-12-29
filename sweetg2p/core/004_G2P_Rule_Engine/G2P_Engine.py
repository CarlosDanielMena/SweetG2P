#-*- coding: utf-8 -*- 
########################################################################
#G2P_Engine.py
#Author: Carlos Daniel Hernández Mena
#Date: 2 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage: $ python3 G2P_Engine.py --project ../Project_Files/Project.cfg
#       $ python3 G2P_Engine.py --word chico --word mexico
#Purpose: Deterministic, language-independent rule G2P engine (stage 004).
#Dependencies: Python 3 standard library and stages 001 + 003.
########################################################################
#IMPORTS
########################################################################
import argparse
import csv
import datetime
import hashlib
import html
import json
import sys
import unicodedata
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / '001_Corpus_Validation'))
sys.path.insert(0, str(ROOT / '003_G2P_Rule_Format'))
from config_loader import ConfigurationError, project_path, read_inventory, resolve_base
from Rule_Parser import load_project, RLSValidator

########################################################################
#LEXICAL EXCEPTIONS: CANONICAL PRONUNCIATION PER WORD, FOR NOW
########################################################################
class LexiconError(ConfigurationError):
	pass
#ENDCLASS


def load_lexicon(path, graphemes, phonemes, empty_symbol='∅'):
	"""Read TSV word<TAB>phoneme tokens. One pronunciation per word.
	Lexical variants are reserved for a future, separately designed extension.
	"""
	if not path.is_file():
		raise LexiconError('Lexical exception file is missing: {}'.format(path))
	#ENDIF
	lexicon = {}
	locations = {}
	grapheme_set = set(graphemes)
	phoneme_set = set(phonemes)
	diagnostics = []
	for line, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
		text = unicodedata.normalize('NFC', raw)
		if not text.strip() or text.lstrip().startswith('#'):
			continue
		#ENDIF
		if text.count('\t') != 1:
			diagnostics.append(diag('ERROR','LEX-E001',line,'Expected exactly two TAB-separated columns: word<TAB>phoneme tokens.'))
			continue
		#ENDIF
		word, spelling = (part.strip() for part in text.split('\t'))
		if not word or any(ch.isspace() for ch in word) or set(word) - grapheme_set:
			diagnostics.append(diag('ERROR','LEX-E002',line,'Exception word {!r} contains unknown orthographic characters or whitespace.'.format(word)))
			continue
		#ENDIF
		pron = spelling.split()
		if not pron or any(p not in phoneme_set or p == empty_symbol for p in pron):
			diagnostics.append(diag('ERROR','LEX-E003',line,'Invalid phoneme tokens for {!r}: {!r}.'.format(word, spelling)))
			continue
		#ENDIF
		if word in lexicon:
			if lexicon[word] != pron:
				diagnostics.append(diag('ERROR','LEX-E004',line,'Two different readings for {!r} (first on line {}). Explicit alternatives are not enabled yet.'.format(word,locations[word]),'Keep one canonical reading until lexical variants are implemented.'))
			else:
				diagnostics.append(diag('WARNING','LEX-W001',line,'Repeated identical lexical exception for {!r}; first on line {}.'.format(word,locations[word])))
			#ENDIF
			continue
		#ENDIF
		lexicon[word] = pron
		locations[word] = line
	#ENDFOR
	return lexicon, locations, diagnostics
#ENDDEF


def diag(level, code, line, message, advice='', word='', position=None):
	return {'severity':level,'code':code,'file':'Lexical_Exceptions.lst' if code.startswith('LEX-') else 'G2P_Rules.rls',
		'line':line,'message':message,'advice':advice,'word':word,'position':position}
#ENDDEF

########################################################################
#CONTEXT MATCHING ON ORIGINAL ORTHOGRAPHIC WORD
########################################################################
def atom_alternatives(atom, categories):
	if atom['type'] == 'literal':
		return (atom['value'],)
	if atom['type'] == 'category':
		return tuple(categories[atom['value']]['elements'])
	raise ValueError('Boundary is not a contextual string atom.')
#ENDDEF


def context_matches(word, start, end, rule, categories):
	"""Check left suffix and right prefix; anchors apply to full word."""
	left = rule['left']
	right = rule['right']
	left_anchor = bool(left and left[0]['type'] == 'boundary')
	right_anchor = bool(right and right[-1]['type'] == 'boundary')
	left = left[1:] if left_anchor else left
	right = right[:-1] if right_anchor else right
	positions = {start}
	for atom in reversed(left):
		positions = {p-len(s) for p in positions for s in atom_alternatives(atom,categories)
			if p >= len(s) and word[p-len(s):p] == s}
		if not positions:
			return False
		#ENDIF
	#ENDFOR
	if left_anchor and 0 not in positions:
		return False
	#ENDIF
	positions = {end}
	for atom in right:
		positions = {p+len(s) for p in positions for s in atom_alternatives(atom,categories)
			if word.startswith(s,p)}
		if not positions:
			return False
		#ENDIF
	#ENDFOR
	return not right_anchor or len(word) in positions
#ENDDEF

def _resolved_side(side, atoms, categories):
	"""Immutable context semantics: category names and line numbers are not keys."""
	anchored = bool(atoms and atoms[0]['type']=='boundary') if side=='left' else bool(atoms and atoms[-1]['type']=='boundary')
	pieces = atoms[1:] if side=='left' and anchored else atoms[:-1] if side=='right' and anchored else atoms
	return anchored, tuple(atom_alternatives(atom, categories) for atom in pieces)
#ENDDEF


def _match_plan(spec):
	anchored, pieces = spec
	# Literal chains (including single-element categories) need no sets or DP.
	literal = ''.join(p[0] for p in pieces) if all(len(p)==1 for p in pieces) else None
	return anchored, pieces, literal
#ENDDEF


def _matches_plans(word, start, end, left, right):
	"""Match the original word, using pre-expanded immutable contextual atoms."""
	anchor, pieces, literal = left
	if literal is not None:
		pos = start-len(literal)
		if pos < 0 or (anchor and pos != 0) or (literal and not word.startswith(literal,pos)):
			return False
	else:
		positions = {start}
		for alternatives in reversed(pieces):
			positions = {p-len(s) for p in positions for s in alternatives
				if p >= len(s) and word[p-len(s):p] == s}
			if not positions:return False
		if anchor and 0 not in positions:return False
	anchor, pieces, literal = right
	if literal is not None:
		return (not anchor or end+len(literal)==len(word)) and (not literal or word.startswith(literal,end))
	positions = {end}
	for alternatives in pieces:
		positions = {p+len(s) for p in positions for s in alternatives if word.startswith(s,p)}
		if not positions:return False
	return not anchor or len(word) in positions
#ENDDEF


########################################################################
#REGULAR LANGUAGE INCLUSION FOR CONTEXTUAL SPECIFICITY
########################################################################
class ContextAutomaton:
	"""Finite automaton for exact/suffix/prefix contexts, no regex input.
	The only wildcard is the orthographic inventory alphabet used internally.
	"""
	def __init__(self, side, atoms, categories, alphabet, *, resolved=None):
		self.transitions = defaultdict(list)
		self.next_id = 1
		self.accept = None
		self.alphabet = tuple(alphabet)
		anchored, pieces = _resolved_side(side, atoms, categories) if resolved is None else resolved
		current = 0
		if side == 'left' and not anchored:
			self.transitions[0].append(('ANY',0))
		#ENDIF
		for alternatives in pieces:
			finish = self.new_state()
			for spelling in alternatives:
				pos = current
				for i, char in enumerate(spelling):
					nxt = finish if i==len(spelling)-1 else self.new_state()
					self.transitions[pos].append((char,nxt))
					pos = nxt
				#ENDFOR
			#ENDFOR
			current = finish
		#ENDFOR
		if side == 'right' and not anchored:
			self.transitions[current].append(('ANY',current))
		#ENDIF
		self.accept = current
	#ENDDEF

	def new_state(self):
		value = self.next_id
		self.next_id += 1
		return value
	#ENDDEF

	def move(self, states, char):
		return frozenset(to for source in states for label,to in self.transitions[source] if label=='ANY' or label==char)
	#ENDDEF
#ENDCLASS


def is_subset(a, b):
	"""Exact language inclusion L(a) ⊆ L(b) for finite orthographic alphabets.
	No exponential expansion of category Cartesian products is needed.
	"""
	start=(frozenset((0,)),frozenset((0,)))
	visited={start}
	queue=deque([start])
	while queue:
		state_a,state_b=queue.popleft()
		if a.accept in state_a and b.accept not in state_b:
			return False
		#ENDIF
		for char in a.alphabet:
			na=a.move(state_a,char)
			if not na:
				continue
			#ENDIF
			nb=b.move(state_b,char)
			pair=(na,nb)
			if pair not in visited:
				visited.add(pair)
				queue.append(pair)
			#ENDIF
		#ENDFOR
	#ENDWHILE
	return True
#ENDDEF


@lru_cache(maxsize=8192)
def _context_subset(alphabet, side, first, second):
	"""Reuse only pure language-inclusion booleans, not engines or mutable results.
	The complete alphabet and resolved atoms (including anchors) are in the key.
	A fresh Rulipop snapshot can therefore reuse unchanged context semantics safely.
	Each process has its own bounded cache; no file or IPC is involved.
	"""
	if first == second:
		return True
	return is_subset(ContextAutomaton(side, None, None, alphabet, resolved=first),
	                 ContextAutomaton(side, None, None, alphabet, resolved=second))
#ENDDEF


class RuleEngine:
	def __init__(self, compiled, lexicon=None, lexicon_lines=None):
		self.categories=compiled['categories']
		self.rules=compiled['rules']
		self.alphabet=tuple(compiled['grapheme_inventory'])
		self.alphabet_set=set(self.alphabet)
		self.phonemes=set(compiled['phoneme_inventory'])
		self.lexicon=lexicon or {}
		self.lexicon_lines=lexicon_lines or {}
		self.mapping_rules=[r for r in self.rules if r['kind']=='MAP']
		self.forbid_rules=[r for r in self.rules if r['kind']=='FORBID']
		self.compiled=compiled
		# Index only impossible-to-match rules out; preserve original rule order.
		self._mapping_by_spelling=defaultdict(list)
		lengths=defaultdict(set)
		self._mapping_order={}
		for ordinal,rule in enumerate(self.mapping_rules):
			spelling=rule['input']
			self._mapping_by_spelling[spelling].append(rule)
			lengths[spelling[0]].add(len(spelling))
			self._mapping_order[id(rule)]=ordinal
		self._mapping_lengths={ch:tuple(sorted(sizes)) for ch,sizes in lengths.items()}
		self._forbid_by_mapping=defaultdict(list)
		for rule in self.forbid_rules:
			self._forbid_by_mapping[(rule['input'],tuple(rule['output']))].append(rule)
		self._inclusion_cache={}
		self._automata={}
		# A RuleEngine represents one validated, read-only compilation snapshot.
		self._rules_by_line={r['line']:r for r in self.rules}
		self._resolved_contexts={}
		self._match_plans={}
		# Lazily index static FORBID/longer-MAP pairs once per immutable engine.
		self._overlap_pairs=None
	#ENDDEF

	def _contexts(self, rule):
		line=rule['line']
		# Assistants also compare synthetic rules (line=-1). Never identify those
		# by their line number: they need their actual semantic content.
		if self._rules_by_line.get(line) is not rule:
			return tuple(_resolved_side(side,rule[side],self.categories) for side in ('left','right'))
		if line not in self._resolved_contexts:
			self._resolved_contexts[line]=tuple(_resolved_side(side,rule[side],self.categories) for side in ('left','right'))
		return self._resolved_contexts[line]
	#ENDDEF

	def _matches(self, word, start, end, rule):
		# Only internal, snapshot-owned rules use this hot path. No prediction,
		# word, trace or diagnostic is cached. Standalone context_matches remains
		# available for synthetic and ad-hoc contexts used by other assistants.
		if not rule['left'] and not rule['right']:
			return True
		line=rule['line']
		plans=self._match_plans.get(line)
		if plans is None:
			plans=tuple(_match_plan(spec) for spec in self._contexts(rule))
			self._match_plans[line]=plans
		return _matches_plans(word,start,end,*plans)
	#ENDDEF

	def automaton(self, rule, side):
		spec=self._contexts(rule)[0 if side=='left' else 1]
		key=(side,spec)
		if key not in self._automata:
			self._automata[key]=ContextAutomaton(side,None,None,self.alphabet,resolved=spec)
		return self._automata[key]
	#ENDDEF

	def more_specific(self, first, second):
		"""Strict logical subset of the Cartesian context conditions."""
		key=(first['line'],second['line'])
		owned=(self._rules_by_line.get(key[0]) is first and self._rules_by_line.get(key[1]) is second)
		if owned and key in self._inclusion_cache:
			return self._inclusion_cache[key]
		fl,fr=self._contexts(first)
		sl,sr=self._contexts(second)
		alphabet=self.alphabet
		ab=_context_subset(alphabet,'left',fl,sl) and _context_subset(alphabet,'right',fr,sr)
		ba=ab and _context_subset(alphabet,'left',sl,fl) and _context_subset(alphabet,'right',sr,fr)
		value=ab and not ba
		if owned:self._inclusion_cache[key]=value
		return value
	#ENDDEF

	def applicable_rules(self, word):
		"""Build word-position mapping graph, discarding exact prohibitions."""
		available=[[] for _ in word]
		overlaps=[]
		for pos in range(len(word)):
			# Find exact spelling groups first; no context check for impossible
			# inputs. Restore original mapping order across matching lengths.
			groups=[]
			for size in self._mapping_lengths.get(word[pos], ()):
				if pos+size>len(word):break
				group=self._mapping_by_spelling.get(word[pos:pos+size])
				if group:groups.append(group)
			if not groups:continue
			selected=groups[0] if len(groups)==1 else sorted(
				(rule for group in groups for rule in group),key=lambda rule:self._mapping_order[id(rule)])
			for rule in selected:
				spelling=rule['input']
				end=pos+len(spelling)
				if not self._matches(word,pos,end,rule):
					continue
				#ENDIF
				banned=False
				for forb in self._forbid_by_mapping.get((spelling,tuple(rule['output'])), ()):
					if self._matches(word,pos,end,forb):
						banned=True
						break
					#ENDIF
				#ENDFOR
				if not banned:
					available[pos].append(rule)
				#ENDIF
			#ENDFOR
		#ENDFOR
		return available
	#ENDDEF

	def _potential_overlap_pairs(self):
		"""Static eligibility and offsets; preserve FORBID/MAP source order."""
		if self._overlap_pairs is None:
			pairs=[]
			for forb in self.forbid_rules:
				out=tuple(forb['output'])
				if not out:continue
				short=forb['input']
				for large in self.mapping_rules:
					long=large['input']
					if len(long)<=len(short) or short not in long:continue
					whole=tuple(large['output'])
					if not any(whole[i:i+len(out)]==out for i in range(len(whole)-len(out)+1)):continue
					offsets=tuple(i for i in range(len(long)-len(short)+1) if long.startswith(short,i))
					pairs.append((forb,large,offsets))
			self._overlap_pairs=pairs
		return self._overlap_pairs
	#ENDDEF

	def overlap_warnings(self, word):
		"""Potential (not inferred) mapping overlaps that might evade an exact FORBID."""
		warnings=[]
		seen=set()
		for forb,large,offsets in self._potential_overlap_pairs():
			long=large['input']
			pos=word.find(long)
			while pos!=-1:
				if self._matches(word,pos,pos+len(long),large):
					for offset in offsets:
						start=pos+offset
						if not self._matches(word,start,start+len(forb['input']),forb):continue
						key=(forb['line'],large['line'],pos)
						if key not in seen:
							seen.add(key)
							warnings.append(diag('WARNING','G2P-W003',large['line'],
								'Potential overlap: longer mapping {!r} may bypass exact prohibition {!r} at line {}. No mapping was automatically blocked.'.format(large['input'],forb['input'],forb['line']),
								'Inspect both rules and add an explicit FORBID for the longer mapping if required.',word,pos))
				pos=word.find(long,pos+1)
		return warnings
	#ENDDEF

	def transcribe(self, spelling):
		word=unicodedata.normalize('NFC',spelling)
		result={'word':word,'phonemes':[],'status':'UNCOVERED','trace':[],'diagnostics':[],'source':'rules'}
		if not word or any(ch not in self.alphabet_set for ch in word):
			invalid=''.join(sorted(set(word)-self.alphabet_set))
			result['diagnostics'].append(diag('WARNING','G2P-W002',0,'Input is empty or contains graphemes outside Graphemes.grp: {!r}.'.format(invalid),'Correct the spelling or extend Graphemes.grp.',word,0))
			return result
		#ENDIF
		if word in self.lexicon:
			result['phonemes']=list(self.lexicon[word])
			result['status']='OK'
			result['source']='lexicon'
			result['diagnostics'].append(diag('INFO','G2P-I002',self.lexicon_lines.get(word,0),'Lexical exception takes precedence over mapping rules.','',word,0))
			return result
		#ENDIF
		available=self.applicable_rules(word)
		n=len(word)
		viable=[False]*(n+1)
		viable[n]=True
		for pos in range(n-1,-1,-1):
			viable[pos]=any(viable[pos+len(r['input'])] for r in available[pos])
		#ENDFOR
		if not viable[0]:
			# Reveal the earliest reachable dead end rather than reporting an arbitrary letter.
			reachable={0}
			for pos in range(n):
				if pos in reachable:
					for r in available[pos]:
						reachable.add(pos+len(r['input']))
					#ENDFOR
				#ENDIF
			#ENDFOR
			dead=[p for p in reachable if p<n and not available[p]]
			pos=min(dead) if dead else max(p for p in reachable if p<n)
			result['diagnostics'].append(diag('WARNING','G2P-W001',0,'No complete rule path; transcription is not emitted. First reachable uncovered position (1-based): {} ({!r}).'.format(pos+1,word[pos:pos+1]),'Add or refine a G2P rule, context, or lexical exception.',word,pos))
			return result
		#ENDIF
		pos=0
		while pos<n:
			candidates=[r for r in available[pos] if viable[pos+len(r['input'])]]
			max_length=max(len(r['input']) for r in candidates)
			best=[r for r in candidates if len(r['input'])==max_length]
			maximal=[r for r in best if not any(self.more_specific(other,r) for other in best if other is not r)]
			pronunciations={tuple(r['output']) for r in maximal}
			if len(pronunciations)>1:
				lines=sorted({r['line'] for r in maximal})
				result['status']='CONFLICT'
				result['phonemes']=[]
				result['diagnostics'].append(diag('ERROR','G2P-E001',lines[0],
					'Conflicting applicable rules at position {} (1-based): lines {} yield different outputs without a unique most-specific context.'.format(pos+1,lines),
					'Refine contexts or add an explicit prohibition; rule file order is not a priority.',word,pos))
				return result
			#ENDIF
			chosen=min(maximal,key=lambda r:r['line'])
			if any(len(r['input'])>max_length for r in available[pos]):
				result['diagnostics'].append(diag('INFO','G2P-I001',chosen['line'],
					'Automatic backtracking: a longer mapping at position {} (1-based) cannot complete the word; chose {!r}.'.format(pos+1,chosen['input']),'',word,pos))
			#ENDIF
			result['phonemes'].extend(chosen['output'])
			result['trace'].append({'position':pos,'input':chosen['input'],'output':chosen['output'],'line':chosen['line']})
			pos+=len(chosen['input'])
		#ENDWHILE
		result['status']='OK'
		result['diagnostics'].extend(self.overlap_warnings(word))
		return result
	#ENDDEF
#ENDCLASS

########################################################################
#CORPUS EVALUATION AND HTML / STRUCTURED EXPORTS
########################################################################
def read_words(source_file, graphemes):
	if not source_file.is_file():
		raise ConfigurationError('Word/corpus file not found: {}'.format(source_file))
	#ENDIF
	entries=[]
	for number, raw in enumerate(source_file.read_text(encoding='utf-8-sig').splitlines(),1):
		row=unicodedata.normalize('NFC',raw.strip())
		if not row or row.startswith('#'):
			continue
		#ENDIF
		parts=row.split('\t')
		if len(parts)>2:
			raise ConfigurationError('{}:{}: expected one word, or word<TAB>reference tokens.'.format(source_file,number))
		#ENDIF
		word=parts[0].strip()
		reference=parts[1].split() if len(parts)==2 else None
		entries.append((word,reference,number))
	#ENDFOR
	return entries
#ENDDEF


def edit_distance(a,b):
	previous=list(range(len(b)+1))
	for i,x in enumerate(a,1):
		current=[i]+[0]*len(b)
		for j,y in enumerate(b,1):
			current[j]=min(current[j-1]+1, previous[j]+1, previous[j-1]+(x!=y))
		#ENDFOR
		previous=current
	#ENDFOR
	return previous[-1]
#ENDDEF


def safe_html(value):
	return html.escape(str(value),quote=True)
#ENDDEF


def relative_link(from_dir,to_file):
	from os.path import relpath
	return quote(relpath(str(to_file),str(from_dir)).replace('\\','/'),safe='/.-_')
#ENDDEF


def result_assessment(row):
	"""Classify coverage and gold accuracy without conflating the two."""
	if row['status']=='UNCOVERED':
		return 'UNCOVERED'
	if row['status']=='CONFLICT':
		return 'CONFLICT'
	if row['status']!='OK':
		return 'FAILED'
	if row['edits'] is not None:
		return 'CORRECT' if row['edits']==0 else 'INCORRECT'
	return 'NO_REFERENCE'
#ENDDEF


def attention_details(row):
	"""Give the user an actionable, per-word reason with stable source metadata."""
	assessment=result_assessment(row)
	warnings=[d for d in row['diagnostics'] if d['severity'] in ('WARNING','ERROR')]
	attention=(row['status']!='OK' or assessment=='INCORRECT' or bool(warnings))
	if not attention:
		return None
	#ENDIF
	if warnings:
		primary=warnings[0]
		reason=primary['message']
		if assessment=='INCORRECT':
			reason='Reference mismatch (edit distance {}). '.format(row['edits'])+reason
		#ENDIF
		advice=primary.get('advice','')
		position=primary.get('position')
	else:
		primary={}
		reason='Generated pronunciation differs from the corpus reference.' if assessment=='INCORRECT' else 'Review this word.'
		advice='Compare the predicted and reference phoneme sequences; revise rules or the reference after linguistic review.'
		position=None
	#ENDIF
	return {'assessment':assessment,'reason':reason,'advice':advice,'position':position,
		'diagnostic_codes':'; '.join(d['code'] for d in warnings),
		'related_rules':'; '.join(sorted(set('{}:{}'.format(d['file'],d['line']) for d in warnings if d.get('line')))),
		'severity':'ERROR' if any(d['severity']=='ERROR' for d in warnings) else 'WARNING' if warnings else 'REVIEW'}
#ENDDEF


def render_html_report(report_path,project,metadata,rows,diagnostics,files,usage):
	metrics=metadata['metrics']
	def e(x): return safe_html(x)
	def table_body(data,fields):
		res=[]
		for row in data:
			res.append('<tr>'+''.join('<td>{}</td>'.format(e(row.get(col,''))) for col in fields)+'</tr>')
		return '\n'.join(res) or '<tr><td colspan="{}">No entries.</td></tr>'.format(len(fields))
	#ENDDEF
	linklist=' · '.join('<a href="{}">{}</a>'.format(relative_link(report_path.parent,path),e(label)) for label,path in files.items())
	word_rows=[]
	attention_rows=[]
	filter_counts=Counter()
	for index,row in enumerate(rows,1):
		assessment=result_assessment(row)
		detail=attention_details(row)
		has_warning=any(d['severity']=='WARNING' for d in row['diagnostics'])
		failed=row['status']!='OK'
		flags=['all']
		if failed: flags.append('failed')
		if assessment=='INCORRECT': flags.append('incorrect')
		if has_warning: flags.append('warnings')
		if assessment=='CORRECT': flags.append('correct')
		if assessment=='NO_REFERENCE': flags.append('no-reference')
		for flag in flags:
			filter_counts[flag]+=1
		#ENDFOR
		word_rows.append('<tr id="word-{}" data-flags="{}" data-search="{}"><td><strong>{}</strong></td><td>{}</td><td><span class="status {}">{}</span></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
			index,' '.join(flags),e(row['word']).lower(),e(row['word']),e(row['source']),
			'bad' if failed else 'warn' if assessment=='INCORRECT' else 'good' if assessment=='CORRECT' else 'neutral',e(row['status']),
			e(assessment),e(' '.join(row['reference'] or [])),e(' '.join(row['phonemes'])),
			e(row['edits'] if row['edits'] is not None else '—'),
			e('; '.join('{}: {}'.format(d['code'],d['message']) for d in row['diagnostics']))))
		if detail is not None:
			position=detail['position']
			location='—' if position is None else '{} (character {!r})'.format(position+1,row['word'][position:position+1])
			attention_rows.append('<tr><td><a href="#word-{}"><strong>{}</strong></a></td><td><span class="status {}">{}</span></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
				index,e(row['word']),'bad' if failed else 'warn',e(assessment),e(location),e(detail['reason']),
				e(detail['related_rules'] or '—'),e(detail['advice'] or '—'),e(' '.join(row['reference'] or []))+' → '+e(' '.join(row['phonemes']) or '—')))
		#ENDIF
	#ENDFOR
	message_rows=[{'severity':d['severity'],'code':d['code'],'word':d.get('word',''),'location':'{}:{}'.format(d['file'],d['line']),
		'message':d['message']+(' — '+d['advice'] if d.get('advice') else '')} for d in diagnostics]
	total=metrics['words']
	pct=lambda key:'{:.1f}%'.format(100*metrics[key]/total) if total else 'n/a'
	filters=[('all','All'),('failed','Failed'),('incorrect','Incorrect'),('warnings','Warnings'),('correct','Correct'),('no-reference','No gold reference')]
	buttons=' '.join('<button type="button" class="filter-button{}" data-filter="{}" aria-pressed="{}">{} ({})</button>'.format(
		' active' if key=='all' else '',key,'true' if key=='all' else 'false',e(label),filter_counts[key]) for key,label in filters)
	content="""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>G2P Rule Engine — Stage 004</title>
<style>:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#f7f9fc;color:#23324a;font:15px/1.58 system-ui,Arial,sans-serif}header{background:#162a46;color:white;padding:35px max(20px,calc((100vw - 1150px)/2))}header h1{margin:0;font-size:29px}header p{color:#d5e2f4;margin:5px 0}main{max-width:1150px;margin:auto;padding:24px 20px 65px}nav{display:flex;flex-wrap:wrap;gap:16px;margin-bottom:23px}a{color:#145da0}section{background:#fff;border:1px solid #e0e7ee;border-radius:12px;padding:23px;margin-bottom:20px;box-shadow:0 1px 2px #b5c2d222}h2{font-size:20px;margin:0 0 13px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:16px 0}.metric{background:#f7faff;border:1px solid #e1e9f2;border-radius:10px;padding:14px}.metric b{display:block;font-size:24px}.table-wrap{overflow-x:auto;overflow-y:visible}table{width:100%;min-width:720px;border-collapse:collapse;text-align:left}th,td{border-bottom:1px solid #e6ecf3;padding:9px 12px;vertical-align:top}th{background:#f0f5fa}code{font-family:ui-monospace,Consolas,monospace}.error,.bad{color:#ae2734}.warning,.warn{color:#996300}.info{color:#155c9c}.good{color:#167344}.neutral{color:#68788a}.status{font-weight:700;font-size:12px;letter-spacing:.025em}footer{color:#657587;font-size:13px;margin-top:22px}.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:12px 0}.filter-button{border:1px solid #cbd8e6;background:#fff;color:#23324a;border-radius:7px;padding:6px 11px;cursor:pointer;font:inherit;font-size:13px}.filter-button.active{background:#162a46;color:white;border-color:#162a46}.search-input{width:min(100%,390px);padding:8px 11px;border:1px solid #bdcadb;border-radius:7px;font:inherit}.focus-note{background:#fff8ed;border-left:4px solid #be790d;padding:10px 13px;margin:12px 0}tr:target{background:#fff2d6}[hidden]{display:none!important}.muted{color:#69798b}</style></head><body>
<header><h1>G2P · Rule Engine</h1><p>Stage 004 · {project}</p></header><main><nav><a href="#summary">Summary</a><a href="#attention">Words requiring attention</a><a href="#words">All words</a><a href="#diagnostics">Diagnostics</a><a href="#usage">Rule usage</a><a href="#exports">Files</a></nav>
<section id="summary"><h2>Transcription and linguistic evaluation</h2><div class="metrics">
<div class="metric"><b>{words}</b>Input words</div><div class="metric"><b>{covered}</b>Completely transcribed ({covered_pct})</div><div class="metric"><b>{correct}</b>Exact gold matches</div><div class="metric"><b>{uncovered}</b>Uncovered words</div><div class="metric"><b>{conflicts}</b>Conflicting words</div><div class="metric"><b>{lexicon}</b>Lexical exceptions used</div></div>
<p><strong>Coverage ≠ pronunciation accuracy.</strong> Exact matches: {correct}/{evaluated} fully transcribed words with a gold reference. Token-level phoneme error rate (on complete predictions with gold only): {per}. Missing words are excluded from PER and counted separately.</p>
<p>Only the four linguistic files are used to transcribe. EM and learned mapping probabilities are NOT used. Incomplete transcriptions are not silently guessed.</p></section>
<section id="attention"><h2>Words requiring attention <span class="muted">({attention_count})</span></h2><p>Failed transcriptions, mismatches against gold references, and words with warnings appear first. Select a word to jump to its full record below.</p><div class="focus-note"><strong>Start here:</strong> Review the reason, the character position (1-based), and any associated rule lines. The <a href="{attention_href}">attention CSV</a> contains the same cases for analysis outside this report.</div><div class="table-wrap"><table><thead><tr><th>Word</th><th>Assessment</th><th>Position</th><th>Reason</th><th>Relevant rule</th><th>Suggested action</th><th>Gold → Prediction</th></tr></thead><tbody>{attention_rows}</tbody></table></div></section>
<section id="words"><h2>All input words</h2><p>Search and filter without scrolling inside cards. <strong>Correct</strong> means an exact match to an available reference; <strong>No gold reference</strong> is not graded.</p><div class="toolbar">{filters}</div><div class="toolbar"><label for="word-search">Search word:</label><input class="search-input" id="word-search" type="search" placeholder="Type a word…" autocomplete="off"><span class="muted" id="visible-counter" aria-live="polite">{words} of {words} shown</span></div><div class="table-wrap"><table><thead><tr><th>Word</th><th>Source</th><th>Status</th><th>Assessment</th><th>Reference</th><th>Prediction</th><th>Edit distance</th><th>Diagnostics</th></tr></thead><tbody id="words-body">{rows}</tbody></table></div></section>
<section id="diagnostics"><h2>Actionable INFO / WARNING / ERROR messages</h2><div class="table-wrap"><table><thead><tr><th>Level</th><th>Code</th><th>Word</th><th>File:line</th><th>Explanation and action</th></tr></thead><tbody>{diagnostics}</tbody></table></div></section>
<section id="usage"><h2>Mapping rule usage</h2><div class="table-wrap"><table><thead><tr><th>Source line</th><th>Mapping</th><th>Times used</th></tr></thead><tbody>{usage}</tbody></table></div></section>
<section id="exports"><h2>Files</h2><p>{links}</p><p>Saved as offline HTML with relative links; no external services.</p></section><footer>Rule engine · deterministic and language independent · full vertical document scrolling</footer></main>
<script>(function(){"use strict";var buttons=Array.prototype.slice.call(document.querySelectorAll(".filter-button"));var entries=Array.prototype.slice.call(document.querySelectorAll("#words-body tr"));var search=document.getElementById("word-search");var counter=document.getElementById("visible-counter");var selected="all";function refresh(){var query=search.value.trim().toLocaleLowerCase();var shown=0;entries.forEach(function(row){var tags=(row.getAttribute("data-flags")||"").split(" ");var word=row.getAttribute("data-search")||"";var visible=tags.indexOf(selected)!==-1&&word.indexOf(query)!==-1;row.hidden=!visible;if(visible)shown++;});counter.textContent=shown+" of "+entries.length+" shown";}buttons.forEach(function(button){button.addEventListener("click",function(){selected=button.getAttribute("data-filter");buttons.forEach(function(b){var on=b===button;b.classList.toggle("active",on);b.setAttribute("aria-pressed",String(on));});refresh();});});search.addEventListener("input",refresh);refresh();})();</script></body></html>"""
	values={'project':e(project),'words':total,'covered':metrics['complete'],'covered_pct':pct('complete'),
		'correct':metrics['exact'],'uncovered':metrics['uncovered'],'conflicts':metrics['conflicts'],
		'lexicon':metrics['lexicon'],'evaluated':metrics['evaluated'],
		'per':'{:.2%}'.format(metrics['phoneme_edits']/metrics['reference_phoneme_count']) if metrics['reference_phoneme_count'] else 'n/a',
		'diagnostics':table_body(message_rows,['severity','code','word','location','message']),
		'rows':'\n'.join(word_rows) or '<tr><td colspan="8">No input words.</td></tr>',
		'attention_rows':'\n'.join(attention_rows) or '<tr><td colspan="7">No words currently require attention.</td></tr>',
		'attention_count':len(attention_rows),'attention_href':relative_link(report_path.parent,files['Attention CSV']),
		'usage':table_body(usage,['line','mapping','count']), 'filters':buttons,'links':linklist}
	for key,value in values.items():
		content=content.replace('{'+key+'}',str(value))
	#ENDFOR
	return content
#ENDDEF


def run_project(project_file, words=None, word_file=None, *, transcription_runner=None):
	project_file=Path(project_file).expanduser().resolve()
	settings,paths=load_project(project_file)
	base=resolve_base(project_file,settings['PROJECT_BASE_DIR'])
	for name in ('LEXICAL_EXCEPTIONS_FILE',):
		if name not in settings:
			raise ConfigurationError('{} is required in Project.cfg'.format(name))
		#ENDIF
		paths[name]=project_path(base,settings[name],name)
	#ENDFOR
	if word_file is not None:
		# User-chosen input file, not a path taken from unsafe Project.cfg.
		entries=read_words(Path(word_file).expanduser().resolve(),None)
	elif words:
		entries=[(unicodedata.normalize('NFC',word),None,i+1) for i,word in enumerate(words)]
	else:
		if 'TRAINING_CORPUS_FILE' not in settings:
			raise ConfigurationError('Use --word/--words-file or configure TRAINING_CORPUS_FILE for batch evaluation.')
		#ENDIF
		entries=read_words(project_path(base,settings['TRAINING_CORPUS_FILE'],'TRAINING_CORPUS_FILE'),None)
	#ENDIF
	graphemes=read_inventory(paths['GRAPHEMES_FILE'],'Graphemes.grp',single_character=True)
	phonemes=read_inventory(paths['PHONEMES_FILE'],'Phonemes.phn')
	if settings['EMPTY_SYMBOL'] in phonemes:
		raise ConfigurationError('EMPTY_SYMBOL must not be a phoneme.')
	#ENDIF
	rule_path=paths['G2P_RULES_FILE']
	raw_rule=rule_path.read_text(encoding='utf-8-sig')
	validator=RLSValidator(raw_rule,graphemes,phonemes,settings['EMPTY_SYMBOL'])
	valid=validator.validate()
	lexicon,lexicon_lines,lex_errors=load_lexicon(paths['LEXICAL_EXCEPTIONS_FILE'],graphemes,phonemes,settings['EMPTY_SYMBOL'])
	issues=[{'severity':d.severity,'code':d.code,'file':rule_path.name,'line':d.line,
		'message':d.message,'advice':d.advice,'word':'','position':None} for d in validator.diagnostics]+lex_errors
	fatal=(not valid) or any(d['severity']=='ERROR' for d in lex_errors)
	result_dir=paths['G2P_RESULTS_DIR']/'rule_engine'
	report_dir=paths['REPORTS_DIR']/'g2p'/'rule_engine'
	log_dir=paths['LOGS_DIR']/'g2p'
	for folder in (result_dir,report_dir,log_dir):
		folder.mkdir(parents=True,exist_ok=True)
	#ENDFOR
	stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
	log_path=log_dir/('engine_'+stamp+'.log')
	report_path=report_dir/'index.html'
	results_path=result_dir/'word_results.csv'
	attention_path=result_dir/'words_requiring_attention.csv'
	usage_path=result_dir/'rule_usage.csv'
	diagnostic_path=result_dir/'diagnostics.json'
	trace_path=result_dir/'rule_traces.jsonl'
	summary_path=result_dir/'summary.json'
	output_files={'Attention CSV':attention_path,'Word results CSV':results_path,'Rule usage CSV':usage_path,'Diagnostics JSON':diagnostic_path,'Rule traces JSONL':trace_path,'Summary JSON':summary_path,'Execution log':log_path}
	if fatal:
		for file in (results_path,attention_path,usage_path,trace_path):
			file.unlink(missing_ok=True)
		#ENDFOR
		metadata={'valid':False,'status':'FAILED_VALIDATION','metrics':{'words':0,'complete':0,'exact':0,'uncovered':0,'conflicts':0,'lexicon':0,'evaluated':0,'phoneme_edits':0,'reference_phoneme_count':0},'rule_sha256':hashlib.sha256(rule_path.read_bytes()).hexdigest()}
		diagnostic_path.write_text(json.dumps(issues,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
		summary_path.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
		log_path.write_text('ERROR: Rule and/or lexicon validation failed. No G2P run performed.\n'+ '\n'.join('{} {} {}:{}'.format(x['severity'],x['code'],x['file'],x['line']) for x in issues)+'\n',encoding='utf-8')
		report_path.write_text('<!DOCTYPE html><html><meta charset="utf-8"><title>G2P Validation Failed</title><body><h1>G2P run blocked: invalid linguistic files</h1><p>Inspect diagnostics.json and execution log. Previous transcriptions removed.</p><ul>'+''.join('<li>{}: {} ({}:{})</li>'.format(safe_html(x['code']),safe_html(x['message']),safe_html(x['file']),x['line']) for x in issues)+'</ul></body></html>',encoding='utf-8')
		return metadata,[],issues,report_path
	#ENDIF
	compiled={'categories':validator.categories,'rules':validator.rules,'grapheme_inventory':graphemes,'phoneme_inventory':phonemes,'empty_symbol':settings['EMPTY_SYMBOL']}
	engine=RuleEngine(compiled,lexicon,lexicon_lines)
	metrics={'words':len(entries),'complete':0,'exact':0,'uncovered':0,'conflicts':0,'lexicon':0,'evaluated':0,'phoneme_edits':0,'reference_phoneme_count':0}
	rows=[]
	usage=Counter()
	# Optional GUI dispatcher returns complete predictions in corpus order. The
	# CLI remains sequential. Only the parent writes reports and aggregates metrics.
	predictions=transcription_runner(engine,entries) if transcription_runner else (engine.transcribe(word) for word,_,_ in entries)
	with trace_path.open('w',encoding='utf-8') as traces:
		for (word,reference,lineno),result in zip(entries,predictions,strict=True):
			reference_warning=None
			if reference is not None and any(p not in engine.phonemes for p in reference):
				reference_warning=diag('WARNING','G2P-W004',0,'Reference contains tokens outside Phonemes.phn; excluded from accuracy metrics.','Check corpus reference or phoneme inventory.',word)
				reference=None
			#ENDIF
			if reference_warning is not None:
				result['diagnostics'].append(reference_warning)
			#ENDIF
			result['reference']=reference
			result['input_line']=lineno
			result['edits']=None
			if result['status']=='OK':
				metrics['complete']+=1
				if result['source']=='lexicon':metrics['lexicon']+=1
				for trace in result['trace']:
					usage[trace['line']]+=1
				#ENDFOR
				if reference is not None:
					metrics['evaluated']+=1
					metrics['reference_phoneme_count']+=len(reference)
					result['edits']=edit_distance(reference,result['phonemes'])
					metrics['phoneme_edits']+=result['edits']
					if result['edits']==0:metrics['exact']+=1
				#ENDIF
			else:
				metrics['uncovered' if result['status']=='UNCOVERED' else 'conflicts']+=1
			#ENDIF
			rows.append(result)
			issues.extend(result['diagnostics'])
			traces.write(json.dumps({'word':word,'source':result['source'],'status':result['status'],'trace':result['trace']},ensure_ascii=False)+'\n')
		#ENDFOR
	#ENDWITH
	with results_path.open('w',encoding='utf-8',newline='') as file:
		writer=csv.writer(file)
		writer.writerow(['word','source','status','reference','predicted','edit_distance','diagnostic_codes','diagnostic_explanations'])
		for item in rows:
			writer.writerow([item['word'],item['source'],item['status'],' '.join(item['reference'] or []),' '.join(item['phonemes']),
				item['edits'] if item['edits'] is not None else '',
				'; '.join(d['code'] for d in item['diagnostics']),'; '.join(d['message'] for d in item['diagnostics'])])
		#ENDFOR
	#ENDWITH
	# Export only the words that merit review, including incorrect complete predictions.
	with attention_path.open('w',encoding='utf-8',newline='') as file:
		writer=csv.writer(file)
		writer.writerow(['word','input_line','status','assessment','severity','position_0based','position_1based','reference','predicted','edit_distance','reason','suggested_action','diagnostic_codes','related_rules'])
		for item in rows:
			detail=attention_details(item)
			if detail is None:
				continue
			#ENDIF
			pos=detail['position']
			writer.writerow([item['word'],item['input_line'],item['status'],detail['assessment'],detail['severity'],
				pos if pos is not None else '',pos+1 if pos is not None else '',
				' '.join(item['reference'] or []),' '.join(item['phonemes']),
				item['edits'] if item['edits'] is not None else '',detail['reason'],detail['advice'],detail['diagnostic_codes'],detail['related_rules']])
		#ENDFOR
	#ENDWITH
	use_rows=[]
	for r in engine.mapping_rules:
		use_rows.append({'line':r['line'],'mapping':r['input']+' -> '+(' '.join(r['output']) or settings['EMPTY_SYMBOL']),'count':usage[r['line']]})
	#ENDFOR
	with usage_path.open('w',encoding='utf-8',newline='') as file:
		writer=csv.DictWriter(file,fieldnames=['line','mapping','count'])
		writer.writeheader()
		writer.writerows(use_rows)
	#ENDWITH
	if metrics['words'] and metrics['complete']<metrics['words']:
		issues.append(diag('INFO','G2P-I003',0,'Batch contains {} uncovered and {} conflicting words; see the complete word table.'.format(metrics['uncovered'],metrics['conflicts']),'', '', None))
	#ENDIF
	metadata={'valid':True,'status':'FINISHED','project':settings.get('PROJECT_NAME','New G2P project'),
		'metrics':metrics,'rule_sha256':hashlib.sha256(rule_path.read_bytes()).hexdigest(),
		'lexicon_sha256':hashlib.sha256(paths['LEXICAL_EXCEPTIONS_FILE'].read_bytes()).hexdigest(),
		'engine':'deterministic_no_em','words_origin':str(word_file or ('CLI' if words else settings['TRAINING_CORPUS_FILE']))}
	diagnostic_path.write_text(json.dumps(issues,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
	summary_path.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
	log_lines=['G2P engine: {}'.format(metadata['status']),'Words: {}; complete: {}; uncovered: {}; conflicts: {}; lexical: {}'.format(metrics['words'],metrics['complete'],metrics['uncovered'],metrics['conflicts'],metrics['lexicon']),
		'Gold exact (complete only): {}/{}'.format(metrics['exact'],metrics['evaluated']),
		'EM and learned mappings were NOT loaded.',
		'Report: {}'.format(report_path),'Results: {}'.format(result_dir)]
	log_lines.extend('{} {} [{}:{}] {}'.format(d['severity'],d['code'],d['file'],d['line'],d['message']) for d in issues)
	log_path.write_text('\n'.join(log_lines)+'\n',encoding='utf-8')
	report_path.write_text(render_html_report(report_path,metadata['project'],metadata,rows,issues,output_files,use_rows),encoding='utf-8')
	return metadata,rows,issues,report_path
#ENDDEF


def main():
	parser=argparse.ArgumentParser(description='G2P rule engine; independent of EM and training probabilities.')
	parser.add_argument('--project',default=str(ROOT/'Project_Files'/'Project.cfg'))
	parser.add_argument('--word',action='append',help='Transcribe a word; repeat option for more words.')
	parser.add_argument('--words-file',help='UTF-8 word list or TAB-separated word + gold transcription.')
	args=parser.parse_args()
	if args.word and args.words_file:
		parser.error('Use either --word or --words-file, not both.')
	#ENDIF
	try:
		meta,rows,issues,report=run_project(args.project,args.word,args.words_file)
	except (ConfigurationError,OSError,UnicodeError,ValueError) as exc:
		print('ERROR: {}'.format(exc),file=sys.stderr)
		return 2
	#ENDTRY
	print('G2P Rule Engine: {}'.format(meta['status']))
	if meta['valid']:
		m=meta['metrics']
		print('Words: {}; complete: {}; uncovered: {}; conflicts: {}; lexical: {}.'.format(m['words'],m['complete'],m['uncovered'],m['conflicts'],m['lexicon']))
		print('Gold: {}/{} exact on complete referenced words.'.format(m['exact'],m['evaluated']))
		if args.word:
			for row in rows:
				print('{} -> {} [{}]'.format(row['word'],' '.join(row['phonemes']) if row['status']=='OK' else '(not transcribed)',row['status']))
			#ENDFOR
		#ENDIF
	#ENDIF
	print('HTML report: {}'.format(report))
	return 0 if meta['valid'] else 1
#ENDDEF

if __name__=='__main__':
	sys.exit(main())
#ENDIF
