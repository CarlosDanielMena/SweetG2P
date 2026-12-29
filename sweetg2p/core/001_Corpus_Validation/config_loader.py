#-*- coding: utf-8 -*- 
########################################################################
#config_loader.py
#Author: Carlos Daniel Hernández Mena
#Date: 1 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage: Imported by Corpus_Validator.py
########################################################################
import ast
from pathlib import Path
import unicodedata

class ConfigurationError(ValueError):
	pass
#ENDCLASS



def validate_empty_symbol(value, phonemes=None):
    """Validate an unambiguous, NFC-normalized Rulipop deletion token.

    Keep the rule parser, EM trainer, GUI, and exported runtime independent
    of any particular glyph. A deletion symbol is never a phoneme.
    """
    if (not isinstance(value, str) or not value or len(value) > 32
            or value != unicodedata.normalize('NFC', value)
            or any(char.isspace() or unicodedata.category(char).startswith('C') for char in value)):
        raise ConfigurationError('EMPTY_SYMBOL must be a nonempty NFC Unicode token (1–32 characters, no spaces or controls).')
    if any(char in '[]{}_/\\,#' for char in value) or '->' in value:
        raise ConfigurationError('EMPTY_SYMBOL contains reserved Rulipop syntax characters.')
    if phonemes is not None and value in phonemes:
        raise ConfigurationError('EMPTY_SYMBOL must not be listed in Phonemes.phn.')
    return value
#ENDDEF

def load_declarative_config(path, allowed_names, required_names=None):
	"""Read literal assignments only; never evaluate Python code."""
	path = Path(path)
	if not path.is_file():
		raise ConfigurationError('Configuration file not found: {}'.format(path))
	#ENDIF
	try:
		content = path.read_text(encoding='utf-8-sig')
		tree = ast.parse(content, filename=str(path), mode='exec')
	except (SyntaxError, UnicodeError) as error:
		raise ConfigurationError('Cannot parse {}: {}'.format(path, error)) from error
	#ENDTRY
	values = {}
	for node in tree.body:
		if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
			raise ConfigurationError('{}:{}: only literal assignments NAME = VALUE are allowed.'.format(path, getattr(node, 'lineno', '?')))
		#ENDIF
		name = node.targets[0].id
		if name not in allowed_names:
			raise ConfigurationError('{}:{}: unknown setting {!r}.'.format(path, node.lineno, name))
		#ENDIF
		if name in values:
			raise ConfigurationError('{}:{}: duplicated setting {!r}.'.format(path, node.lineno, name))
		#ENDIF
		try:
			value = ast.literal_eval(node.value)
		except (ValueError, TypeError, MemoryError, RecursionError, SyntaxError) as error:
			raise ConfigurationError('{}:{}: setting {!r} must use literal data (no expressions or function calls).'.format(path, node.lineno, name)) from error
		#ENDTRY
		values[name] = value
	#ENDFOR
	missing = set(required_names or ()) - set(values)
	if missing:
		raise ConfigurationError('{}: missing required settings: {}'.format(path, ', '.join(sorted(missing))))
	#ENDIF
	return values
#ENDDEF


def resolve_base(cfg_path, value):
	if not isinstance(value, str) or not value.strip():
		raise ConfigurationError('PROJECT_BASE_DIR must be a nonempty string.')
	#ENDIF
	candidate = Path(value).expanduser()
	if not candidate.is_absolute():
		candidate = Path(cfg_path).resolve().parent / candidate
	#ENDIF
	base = candidate.resolve()
	if not base.is_dir():
		raise ConfigurationError('PROJECT_BASE_DIR does not exist: {}'.format(base))
	#ENDIF
	return base
#ENDDEF


def project_path(base, value, name):
	if not isinstance(value, str) or not value.strip():
		raise ConfigurationError('{} must be a nonempty relative path.'.format(name))
	#ENDIF
	p = Path(value)
	if p.is_absolute():
		raise ConfigurationError('{} must be relative to PROJECT_BASE_DIR.'.format(name))
	#ENDIF
	candidate = (base / p).resolve()
	try:
		candidate.relative_to(base)
	except ValueError:
		raise ConfigurationError('{} resolves outside PROJECT_BASE_DIR: {}'.format(name, value)) from None
	#ENDTRY
	return candidate
#ENDDEF


def read_inventory(path, inventory_name, single_character=False):
	if not path.is_file():
		raise ConfigurationError('{} is missing: {}'.format(inventory_name, path))
	#ENDIF
	items = []
	seen = set()
	for lineno, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
		token = unicodedata.normalize('NFC', raw.strip())
		if not token or token.startswith('#'):
			continue
		#ENDIF
		if any(ch.isspace() for ch in token):
			raise ConfigurationError('{}:{}: tokens cannot contain whitespace.'.format(path, lineno))
		#ENDIF
		if single_character and len(token) != 1:
			raise ConfigurationError('{}:{}: expected one Unicode character, got {!r}.'.format(path, lineno, token))
		#ENDIF
		if token in seen:
			raise ConfigurationError('{}:{}: duplicated inventory symbol {!r}.'.format(path, lineno, token))
		#ENDIF
		items.append(token)
		seen.add(token)
	#ENDFOR
	if not items:
		raise ConfigurationError('{} is empty: {}. Add inventory symbols first.'.format(inventory_name, path))
	#ENDIF
	return items
#ENDDEF
