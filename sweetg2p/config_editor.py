"""Declarative configuration editor and validation."""
from __future__ import annotations
import ast
import math
import unicodedata
from typing import Any

FORM_HINTS = {
    'PROJECT_NAME': 'Human-readable project name.',
    'PROJECT_LANGUAGE': 'Language described by this project.',
    'EMPTY_SYMBOL': 'Deletion marker in Rulipop and EM (default ∅). Not a phoneme. If changing an existing project, manually update deletion rules and EM decisions first. The standalone export uses this value too.',
    'NUM_ITERATIONS': 'Number of EM training iterations. Does not affect rule-only G2P execution.',
    'SMOOTHING': 'Additive smoothing for mapping probabilities during EM.',
    'EXAMPLES_PER_MAPPING': 'Evidence examples displayed for each EM mapping.',
    'SAVE_DIAGNOSTICS': 'Save expanded EM diagnostics; the learned model is always preserved.',
    'VALIDATION_STRENGTH': 'Additional pseudocount for validated EM mappings.',
    'MIN_PROBABILITY': 'Lower probability threshold for provisional mapping suggestions.',
    'MIN_EXPECTED_COUNT': 'Minimum expected count for provisional mapping suggestions.',
    'TOP_K_ALTERNATIVES': 'Maximum number of provisional alternatives to inspect.',
    'LOG_WARNING_MARGIN': 'Heuristic log-score margin for candidate warnings; not an error probability.',
    'MAX_ERRORS_TXT': 'Maximum errors to list in detailed text diagnostics.',
    'PREVIEW_MAX_CANDIDATES': 'Number of learned mappings tested individually in the development analysis.',
    'MAX_HTML_CANDIDATES': 'Maximum hypotheses shown in the optional standalone HTML report.',
    'G2P_RESULTS_FOLDER': 'Legacy configurable folder name for contextual G2P results.',
    'MIN_GRAPHEME_COUNT': 'Minimum number of distinct GOLD words containing each grapheme in Graphemes.grp. Counts words, not character occurrences.',
    'MIN_PHONEME_COUNT': 'Minimum number of distinct GOLD words whose pronunciation contains each phoneme in Phonemes.phn. Counts words, not token occurrences.',
    'MIN_PATTERN_COUNT': 'Minimum number of distinct GOLD words containing each sequence listed in ORTHOGRAPHIC_PATTERNS. This is a shared target for those sequences.',
    'MAX_EXAMPLES': 'Maximum number of GOLD examples printed per item in the corpus validation reports. Interactive coverage previews show all matching words in a scrollable list.',
}
# Complex types have explicit UI schemas, not editable snippets of Python source.
COMPLEX_CONFIG_TYPES = {
    'corpus_cfg': {
        'ORTHOGRAPHIC_PATTERNS': 'string_list',
        'TARGETED_COVERAGE_CASES': 'coverage_cases',
    },
    'em_cfg': {
        'ALLOWED_OPERATIONS': 'operations',
        'OPERATION_FACTORS': 'operation_weights',
        'INITIAL_OPERATION_WEIGHTS': 'operation_weights',
        'MAPPINGS_TO_MONITOR': 'string_list',
        'FORBIDDEN_MAPPINGS': 'mapping_pairs',
        'VALIDATED_MAPPINGS': 'mapping_pairs',
    },
    'g2p_cfg': {
        'GRAPHEMES_TO_MONITOR': 'string_list',
    },
}
POSITIONS = {'INITIAL', 'MEDIAL', 'FINAL', 'ANYWHERE'}
FORM_HINTS_EXTRA = {
    'ORTHOGRAPHIC_PATTERNS': 'Optional sequences (such as rr, ch, or zz) monitored with the shared MIN_PATTERN_COUNT threshold. Quick requests can instead be added from Example Requests.',
    'TARGETED_COVERAGE_CASES': 'Advanced or guided collection goals. Choose a spelling sequence, optional position or phoneme constraint, and a minimum number of distinct GOLD words. This does not generate GOLD pronunciations.',
    'ALLOWED_OPERATIONS': 'EM alignment operations: number of grapheme characters → number of phoneme tokens. Each row also holds its factor and initial weight; all three config values update together.',
    'OPERATION_FACTORS': 'Positive multiplier assigned to each EM operation type; these are not normalized probabilities.',
    'INITIAL_OPERATION_WEIGHTS': 'Positive initial weight for each operation type; EM normalizes competing mappings by input.',
    'MAPPINGS_TO_MONITOR': 'Orthographic input sequences tracked in detailed EM diagnostics. These do not change model training.',
    'GRAPHEMES_TO_MONITOR': 'Orthographic sequences highlighted in provisional G2P diagnostics.',
    'FORBIDDEN_MAPPINGS': 'Global EM-only forbidden mapping pairs (not context-sensitive Rulipop FORBID rules).',
    'VALIDATED_MAPPINGS': 'Pairs receiving a soft reinforcement during EM; no probability of 1 is forced.',
}
FORM_HINTS.update(FORM_HINTS_EXTRA)


def _form_value(value, field_type):
    if field_type == 'string_list':
        if not isinstance(value, list):
            raise ValueError('Expected a list of strings.')
        return value
    if field_type == 'coverage_cases':
        if not isinstance(value, list):
            raise ValueError('Expected a list of coverage case dictionaries.')
        return value
    if field_type == 'operations':
        return [{'graphemes': a, 'phonemes': b} for a, b in value]
    if field_type == 'operation_weights':
        return [{'graphemes': a, 'phonemes': b, 'weight': weight}
                for (a, b), weight in value.items()]
    if field_type == 'mapping_pairs':
        return [{'input': a, 'output': b} for a, b in value]
    return value


def _require_text(value, field, allow_empty=False):
    if not isinstance(value, str) or len(value) > 500 or (not allow_empty and not value.strip()):
        raise ValueError(f'{field}: enter a nonempty text value (maximum 500 characters).')
    return unicodedata.normalize('NFC', value.strip())


def _require_integer(value, field, minimum):
    if type(value) is not int or not minimum <= value <= 10000:
        raise ValueError(f'{field}: enter a whole number of at least {minimum} (maximum 10000).')
    return value


def _require_positive(value, field):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 1e10:
        raise ValueError(f'{field}: enter a positive finite number.')
    return float(value)


def _check_list(value, name, max_items=1000):
    if not isinstance(value, list) or len(value) > max_items:
        raise ValueError(f'{name}: expected a list of at most {max_items} entries.')
    return value


def _structured_config_value(field_type, raw, name):
    items = _check_list(raw, name, 500 if field_type == 'coverage_cases' else 1000)
    if field_type == 'string_list':
        result = [_require_text(x, f'{name} item {i}') for i,x in enumerate(items,1)]
        if len(result) != len(set(result)):
            raise ValueError(f'{name}: repeated orthographic sequence.')
        return result
    if field_type in ('operations', 'operation_weights'):
        out = []
        seen = set()
        for i, row in enumerate(items, 1):
            keys = {'graphemes','phonemes'} | ({'weight'} if field_type=='operation_weights' else set())
            if not isinstance(row, dict) or set(row) != keys:
                raise ValueError(f'{name}: row {i} must have the expected operation fields.')
            a = _require_integer(row['graphemes'], f'{name} row {i}: grapheme count', 1)
            b = _require_integer(row['phonemes'], f'{name} row {i}: phoneme count', 0)
            if (a,b) in seen:
                raise ValueError(f'{name}: operation ({a}, {b}) is duplicated.')
            seen.add((a,b))
            out.append(((a,b), _require_positive(row['weight'], f'{name} row {i}: weight')) if field_type=='operation_weights' else (a,b))
        if field_type == 'operations':
            if not out:
                raise ValueError('ALLOWED_OPERATIONS must contain at least one operation.')
            return out
        return dict(out)
    if field_type == 'mapping_pairs':
        result=[]
        seen=set()
        for i,row in enumerate(items,1):
            if not isinstance(row,dict) or set(row) != {'input','output'}:
                raise ValueError(f'{name}: mapping {i} must contain input and output.')
            pair=(_require_text(row['input'], f'{name} row {i}: input'),
                  _require_text(row['output'], f'{name} row {i}: output'))
            if pair in seen:
                raise ValueError(f'{name}: duplicate mapping {pair!r}.')
            seen.add(pair)
            result.append(pair)
        return result
    if field_type == 'coverage_cases':
        mandatory={'name','graphemes','grapheme_position','phonemes','phoneme_position','min_words','examples','request'}
        result=[]
        seen=set()
        for i,row in enumerate(items,1):
            if not isinstance(row,dict) or set(row) != mandatory:
                raise ValueError(f'{name}: case {i} has missing or unsupported fields.')
            entry={}
            for key in ('name','graphemes','phonemes'):
                entry[key]=_require_text(row[key], f'case {i}: {key}')
            if entry['name'] in seen:
                raise ValueError(f'{name}: duplicate case name {entry["name"]!r}.')
            seen.add(entry['name'])
            for key in ('grapheme_position','phoneme_position'):
                if not isinstance(row[key], str) or row[key] not in POSITIONS:
                    raise ValueError(f'case {i}: {key} must be INITIAL, MEDIAL, FINAL, or ANYWHERE.')
                entry[key]=row[key]
            entry['min_words']=_require_integer(row['min_words'], f'case {i}: min_words',1)
            examples=_check_list(row['examples'], f'case {i}: examples',200)
            entry['examples']=[_require_text(item, f'case {i} example {j}') for j,item in enumerate(examples,1)]
            if len(set(entry['examples'])) != len(entry['examples']):
                raise ValueError(f'case {i}: duplicate example.')
            entry['request']=_require_text(row['request'], f'case {i}: request',allow_empty=True)
            result.append(entry)
        return result
    raise ValueError(f'{name}: unsupported editor type {field_type}.')


def _replace_cfg_assignments(code: str, replacements: dict[str, Any]) -> str:
    """Replace AST-literal assignments without executing configuration source."""
    module = ast.parse(code)
    lines = code.splitlines(keepends=True)
    spans = {}
    for node in module.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            raise ValueError('Only declarative assignments are allowed in Project.cfg.')
        ast.literal_eval(node.value)
        spans[node.targets[0].id] = (node.lineno, node.end_lineno)
    if not set(replacements).issubset(spans):
        raise ValueError('Missing configuration key(s): ' + ', '.join(sorted(set(replacements) - set(spans))))
    for key in sorted(replacements, key=lambda k: spans[k][0], reverse=True):
        first, last = spans[key]
        lines[first - 1:last] = [f'{key} = {replacements[key]!r}\n']
    return ''.join(lines)
