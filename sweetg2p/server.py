#-*- coding: utf-8 -*-
########################################################################
#server.py — SweetG2P browser-based local preview
#Author: SweetG2P prototype team, ENALLT-UNAM
#Purpose: Thin web interface around the verified 015 G2P engines.
#Usage: python -m sweetg2p
########################################################################
from __future__ import annotations

import ast
import csv
import hashlib
import json
import io
import re
import uuid
import zipfile
import os
import math
import pprint
import shutil
import subprocess
import sys
import tempfile
import threading
import unicodedata
from collections import Counter
from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timezone
from time import perf_counter
from sweetg2p.rda_parallel import RDAProcesses, worker_count, compile_snapshot
from sweetg2p.candidate_reuse import CandidateReuse
from sweetg2p.evaluation_parallel import transcribe_entries
from sweetg2p.exploratory_discovery import discover_exploratory
from pathlib import Path
from urllib.parse import quote
from typing import Any, Callable, Literal

from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from sweetg2p import __version__
from sweetg2p.paths import PACKAGE_ROOT, CORE_ROOT, STATIC, prepare_engine_imports

prepare_engine_imports()

from config_loader import ConfigurationError, project_path, read_inventory, resolve_base, validate_empty_symbol
from Rule_Parser import load_project, compile_project, RLSValidator
from G2P_Engine import run_project, RuleEngine, read_words, load_lexicon
from sweetg2p.corpus_diagnostics import inspect_corpus, validation_message
from sweetg2p.rule_evidence import describe_rule_evidence, evidence_page
from sweetg2p.em_assistant import analyze as analyze_em_initialization
from sweetg2p.rule_refinement import refine
from sweetg2p.refinement_batch import build_source, measure
from sweetg2p.unused_rules import analyze_unused
from sweetg2p.conflict_resolution import resolve_conflicts
from sweetg2p import lea, emca, partitions
from sweetg2p.lexical_exception_assistant import analyze as analyze_lexical_exceptions
from sweetg2p.rule_discovery import discover as discover_rule_candidates, discover_iterative, discover_pairs, discover_hybrid, verify_safe_sequence, RDA_SAFETY_POLICY_VERSION, MAX_WORDS as ASSISTANT_MAX_GOLD
from sweetg2p.phoneme_replace import SOURCE_KEYS as PHONEME_SOURCE_KEYS, propose as propose_phoneme_replacement
from sweetg2p.collection_brief import FILENAME as COLLECTION_BRIEF_FILENAME, MARKER as COLLECTION_BRIEF_MARKER, build_collection_brief
from Corpus_Validator import contains_pattern, case_matches, read_corpus
from importlib.util import spec_from_file_location, module_from_spec
from sweetg2p.api_models import (
    RuleDiscoveryRequest,
    SafeDiscoveryRecheckStep,
    SafeDiscoveryRetainedReport,
    SafeDiscoveryRecheckRequest,
    ExploratoryRecheckRequest,
    RuleRefinementRequest,
    RefinementReplacement,
    RefinementBatchRequest,
    RefinementCompatibleRequest,
    RefinementBatchAction,
    LEASelection,
    MaintenanceRequest,
    ConflictResolutionRequest,
    UnusedRulesRequest,
    RedundancyRequest,
    FileSave,
    PhonemeReplacePreview,
    PhonemeReplaceApply,
    CollectionBriefGenerate,
    NotesSave,
    EMAssistantApply,
    EMCAExperimentRequest,
    EMCAExperimentApply,
    EMAssistantRestore,
    ConfigUpdate,
    QuickCoveragePreview,
    AdvancedCoverageQuery,
    AdvancedCoverageTrack,
    RuleProposal,
    RuleBatchProposal,
    ExceptionRequest,
    ExceptionBatchRequest,
    SingleWordRequest,
    RenameRequest,
    ProjectPathRequest,
    ProjectRenameRequest,
    NativeFileDialogRequest,
    ProjectCreateRequest,
    PartitionSetupRequest,
    PartitionEvaluationRequest,
    PartitionRevealRequest,
    WorkspaceUIRequest,
)
from sweetg2p.metrics import (
    classify,
    metrics_for,
    evaluation_per_snapshot,
    reachable_prefix_length,
    locally_matched_characters,
    decorate,
)
from sweetg2p.config_editor import (
    FORM_HINTS,
    COMPLEX_CONFIG_TYPES,
    POSITIONS,
    FORM_HINTS_EXTRA,
    _form_value,
    _require_text,
    _require_integer,
    _require_positive,
    _check_list,
    _structured_config_value,
    _replace_cfg_assignments,
)
from sweetg2p.jobs import (
    _write_performance,
    RuleDiscoveryController,
    EMTrainingController,
)
from sweetg2p.dialogs import (
    _native_file_dialog,
)

FILE_KEYS = {
    'rules': 'G2P_RULES_FILE',
    'graphemes': 'GRAPHEMES_FILE',
    'phonemes': 'PHONEMES_FILE',
    'exceptions': 'LEXICAL_EXCEPTIONS_FILE',
    'corpus': 'TRAINING_CORPUS_FILE',
    'corpus_cfg': 'CORPUS_CONFIG_FILE',
    'em_cfg': 'EM_CONFIG_FILE',
    'g2p_cfg': 'G2P_CONFIG_FILE',
}
CONFIG_KEYS = {'project_cfg', 'corpus_cfg', 'em_cfg', 'g2p_cfg'}
NOTES_FILENAME = 'Notes.txt'  # Fixed, independent of Project.cfg / linguistic inputs.
STATUS_ORDER = {'UNCOVERED': 0, 'CONFLICT': 0, 'INCORRECT': 1, 'WARNING': 2,
                'NO_GOLD': 3, 'OK': 4}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_rlp_instruction(instruction: str) -> str:
    """Normalize an individual DSL instruction for duplicate checks only.

    A trailing inline comment and differences in whitespace do not create a
    second rule. Contextual variants remain distinct from general rules.
    This function does not rewrite the user's Rulipop source.
    """
    content = instruction.split('#', 1)[0].strip()
    content = re.sub(r'\s*->\s*', ' -> ', content)
    return ' '.join(content.split())


def _existing_rlp_instructions(source: str) -> set[str]:
    return {
        _canonical_rlp_instruction(line)
        for line in source.splitlines()
        if '->' in line and not line.lstrip().startswith('#')
    }

def _rda_active_rules_digest(raw: bytes) -> str:
    """Exactly the active lines consumed by RLSValidator, in source order.
    Only comments, empty lines and outer whitespace are ignored deliberately.
    """
    lines = [line.split('#',1)[0].strip() for line in raw.decode('utf-8-sig').splitlines()]
    return digest(json.dumps([line for line in lines if line],ensure_ascii=False,
                             separators=(',',':')).encode('utf-8'))


def _semantic_input_digest(key: str, raw: bytes) -> str:
    """Fingerprint engine inputs, not cosmetic file edits.

    Keep all meaningful repetitions and, for Rulipop, instruction ORDER.
    Invalid/unknown input intentionally falls back to its exact bytes so
    diagnostic changes never masquerade as a no-op.
    """
    try:
        value = unicodedata.normalize('NFC', raw.decode('utf-8-sig'))
        if key == 'corpus':
            items = []
            for line in value.splitlines():
                if not line.strip() or line.lstrip().startswith('#'):
                    continue
                pieces = line.split('\t')
                if len(pieces) != 2 or not all(part.strip() for part in pieces):
                    raise ValueError('Invalid GOLD record')
                word = pieces[0].strip().lower()
                if any(ch.isspace() for ch in word):
                    raise ValueError('Invalid GOLD word')
                items.append((word, tuple(pieces[1].split())))
            content = sorted(items)  # Order of GOLD records does not change the model.
        elif key == 'rules':
            instructions=[]
            for source in value.splitlines():
                line = source.split('#', 1)[0].strip()
                if not line:
                    continue
                if '->' in line:
                    line = _canonical_rlp_instruction(line)
                    # Preserve rule order; rule engine precedence can depend on it.
                elif '=' in line:
                    # Categories: whitespace around commas/braces is not semantic.
                    match = re.fullmatch(r'([A-Z][A-Z0-9_]*)\s*=\s*\{(.*)\}',line)
                    if match:
                        line = match.group(1)+'={'+','.join(part.strip() for part in match.group(2).split(','))+'}'
                instructions.append(line)
            content = instructions
        elif key in ('graphemes','phonemes'):
            content = [line.split('#',1)[0].strip() for line in value.splitlines()
                       if line.split('#',1)[0].strip()]
        elif key == 'exceptions':
            content = [line.strip() for line in value.splitlines()
                       if line.strip() and not line.lstrip().startswith('#')]
        elif key.endswith('_cfg'):
            module=ast.parse(value)
            assignments={}
            for node in module.body:
                if not isinstance(node,ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0],ast.Name):
                    raise ValueError('Unsupported config instruction')
                assignments[node.targets[0].id]=ast.literal_eval(node.value)
            # Project name, language, and output locations are not linguistic inputs.
            # Input file changes are picked up through their independently resolved keys.
            if key=='project_cfg':
                assignments={k:assignments.get(k) for k in ('EMPTY_SYMBOL',)}
            content=assignments
        else:
            return digest(raw)
        def structural(value):
            if isinstance(value,dict):
                pairs=[(structural(k),structural(v)) for k,v in value.items()]
                return ['map',sorted(pairs,key=lambda item:repr(item[0]))]
            if isinstance(value,tuple):return ['tuple',[structural(v) for v in value]]
            if isinstance(value,list):return ['list',[structural(v) for v in value]]
            if isinstance(value,set):return ['set',sorted((structural(v) for v in value),key=repr)]
            return value
        return digest(json.dumps(structural(content),ensure_ascii=False,sort_keys=True,
                                 separators=(',',':')).encode('utf-8'))
    except (ValueError,UnicodeError,SyntaxError,TypeError,KeyError):
        return digest(raw)


def _mapping_rule_annotations(source: str) -> dict[tuple[str, str], str]:
    """Classify literal pairs only, without assuming that contexts fire in GOLD.

    'direct' means an unconditional Rulipop rule with the same literal pair.
    'contextual' only says a matching contextual instruction exists; it does
    not establish that any actual word triggers the context. FORBID is not a
    transduction rule and is labelled separately.
    """
    statuses = {}
    rank = {'forbid': 1, 'contextual': 2, 'direct': 3}
    for raw in source.splitlines():
        line = raw.split('#', 1)[0].strip()
        if '->' not in line:
            continue
        forbidden = bool(re.match(r'^FORBID\s+', line, re.I))
        if forbidden:
            line = re.sub(r'^FORBID\s+', '', line, count=1, flags=re.I)
        left, right = line.split('->', 1)
        left = ' '.join(left.split())
        has_context = '/' in right
        right = ' '.join(right.split('/', 1)[0].split())
        if not left or not right:
            continue
        pair = (left, right)
        status = 'forbid' if forbidden else 'contextual' if has_context else 'direct'
        if rank[status] > rank.get(statuses.get(pair), 0):
            statuses[pair] = status
    return statuses


SGP_FORMAT_VERSION = 1


def _normalize_project_name(raw: str) -> str:
    """One visible name for the folder, PROJECT_NAME, and the .sgp filename.

    The optional extension is accepted in any case, but never duplicated.
    """
    if not isinstance(raw, str):
        raise ValueError('Enter a project name.')
    name = unicodedata.normalize('NFC', raw.strip())
    while name.casefold().endswith('.sgp'):
        name = name[:-4].rstrip()
    if (not name or len(name) > 120 or name in ('.', '..') or name.startswith('.')
            or name.endswith(('.', ' '))
            or re.search(r'[\\/<>:"|?*\x00-\x1f\x7f]', name)):
        raise ValueError('Invalid project name. Use one name without path separators, hidden-dot prefix, or reserved characters.')
    return name


def _sgp_bytes() -> bytes:
    entry = {'format': 'SweetG2P', 'version': SGP_FORMAT_VERSION,
             'project_config': 'project/Project.cfg'}
    return (json.dumps(entry, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _resolve_project_entry(raw_path: Path) -> Path:
    """Resolve a user-facing .sgp to an existing internal Project.cfg.

    Legacy callers and CLI paths ending in Project.cfg remain valid. SGP
    references are relative and may not escape the project directory.
    """
    path = Path(raw_path).expanduser().resolve()
    if path.suffix.casefold() != '.sgp':
        return path  # Preserve historical Project.cfg support.
    if not path.is_file() or path.stat().st_size > 4096:
        raise ValueError('The .sgp file is missing or too large.')
    try:
        entry = json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError, UnicodeError) as exc:
        raise ValueError('The .sgp file is not valid UTF-8 JSON.') from exc
    if (not isinstance(entry, dict) or set(entry) != {'format', 'version', 'project_config'}
            or entry['format'] != 'SweetG2P' or type(entry['version']) is not int
            or entry['version'] != SGP_FORMAT_VERSION
            or not isinstance(entry['project_config'], str)):
        raise ValueError('Unsupported or invalid SweetG2P .sgp file.')
    relative = entry['project_config']
    parts = relative.split('/')
    if (not relative or relative.startswith('/') or '\\' in relative
            or any(part in ('', '.', '..') for part in parts)
            or parts[-1] != 'Project.cfg'):
        raise ValueError('Invalid project_config path inside .sgp.')
    root = path.parent.resolve()
    cfg = (root / relative).resolve()
    if not cfg.is_relative_to(root):
        raise ValueError('Project configuration escapes its .sgp directory.')
    if not cfg.is_file():
        raise ValueError('Project.cfg referred to by .sgp does not exist.')
    return cfg


def _project_entry_for_cfg(cfg: Path) -> Path | None:
    """Find the conventional entry only if it actually points to this cfg."""
    cfg = cfg.resolve()
    root = cfg.parent.parent if cfg.parent.name == 'project' else cfg.parent
    guess = root / (root.name + '.sgp')
    try:
        if guess.is_file() and _resolve_project_entry(guess) == cfg:
            return guess
    except (OSError, ValueError):
        pass
    return None


def _attach_entry_to_legacy(cfg_path: Path) -> Path:
    """User-requested, non-destructive one-time registration of an old project."""
    cfg = Path(cfg_path).expanduser().resolve()
    if cfg.name != 'Project.cfg' or not cfg.is_file():
        raise ValueError('Select an existing Project.cfg for a legacy project.')
    # Validate before creating anything.
    Workspace(cfg)
    root = cfg.parent.parent if cfg.parent.name == 'project' else cfg.parent
    if cfg not in (root / 'Project.cfg', root / 'project' / 'Project.cfg'):
        raise ValueError('Project.cfg must be inside the project root or its project/ folder.')
    name = _normalize_project_name(root.name)
    entry = root / (name + '.sgp')
    if entry.exists():
        if _resolve_project_entry(entry) == cfg:
            return entry  # Already registered; never overwrite.
        raise ValueError('Another .sgp already exists at this path. Nothing was modified.')
    relative = cfg.relative_to(root).as_posix()
    payload = json.dumps({'format': 'SweetG2P', 'version': SGP_FORMAT_VERSION,
                          'project_config': relative}, ensure_ascii=False, indent=2) + '\n'
    with entry.open('x', encoding='utf-8') as out:
        out.write(payload)
    return entry



def _import_zip_package(archive_path: Path, destination_parent: Path | None = None) -> Path:
    """Import a shared, input-only SweetG2P ZIP as a new, persistent .sgp project.

    ZIP contents are treated as untrusted. Extraction happens only in a private
    temporary folder, never into an existing project. Only files referenced by
    Project.cfg are copied to the new project by the existing _stage_project.
    """
    archive_path = Path(archive_path).expanduser().resolve()
    if archive_path.suffix.casefold() != '.zip' or not archive_path.is_file():
        raise ValueError('Select an existing .zip package.')
    import stat
    with tempfile.TemporaryDirectory(prefix='sweetg2p-import-') as workdir:
        workroot = Path(workdir) / 'unpacked'
        workroot.mkdir()
        try:
            with zipfile.ZipFile(archive_path) as archive:
                members = archive.infolist()
                if (any(i.filename.casefold().rstrip('/').endswith('.sgp') for i in members)
                    and any(set(i.filename.strip('/').split('/')) & {'results', 'reports', 'logs'} for i in members)):
                    raise ValueError('This is a full project archive. Extract the ZIP and open its .sgp file with Open Project; Import Project Configuration accepts input-only packages.')
                if len(members) > 1500 or sum(i.file_size for i in members) > 300 * 1024 * 1024:
                    raise ValueError('Project ZIP exceeds the safe import size (300 MB or 1500 entries).')
                seen: set[str] = set()
                for info in members:
                    raw = info.filename
                    parts = raw.split('/')
                    if (not raw or raw.startswith('/') or '\\' in raw or
                            any(p in ('', '.', '..') for p in parts if p != parts[-1]) or
                            any(p in ('.', '..') for p in parts) or
                            (len(parts) > 8) or
                            (info.file_size > 100 * 1024 * 1024)):
                        raise ValueError('Project ZIP has an unsafe file path or oversized file.')
                    # Neither links nor special device entries may be unpacked.
                    mode = (info.external_attr >> 16) & 0xFFFF
                    if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
                        raise ValueError('Project ZIP contains a link or special file.')
                    relative = raw.rstrip('/')
                    if not relative:
                        raise ValueError('Project ZIP contains an invalid entry.')
                    if relative in seen:
                        raise ValueError('Project ZIP contains duplicate entries.')
                    seen.add(relative)
                    target = workroot.joinpath(*relative.split('/'))
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info) as src, target.open('xb') as dest:
                            shutil.copyfileobj(src, dest, length=1024 * 1024)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError) as exc:
            raise ValueError('Cannot read this ZIP archive as a SweetG2P project.') from exc
        configs = list(workroot.rglob('Project.cfg'))
        if len(configs) != 1:
            raise ValueError('The ZIP must contain exactly one Project.cfg file.')
        cfg = configs[0]
        source = Workspace(cfg)
        # Reject cfg that resolves outside the package, e.g. absolute paths to
        # private files on the author's machine. No copy and no data leakage.
        for key, setting in FILE_KEYS.items():
            if setting not in source.settings:
                continue
            actual = source.locate(key).resolve()
            if not actual.is_relative_to(workroot.resolve()) or not actual.is_file():
                raise ValueError('Project.cfg references a file missing from the ZIP package: ' + key)
        name = _normalize_project_name(source.settings.get('PROJECT_NAME', 'Imported_Project'))
        parent = (Path(destination_parent).expanduser() if destination_parent is not None
                  else Path.home() / 'SweetG2P_Projects')
        parent.mkdir(parents=True, exist_ok=True)
        folder = _new_folder(str(parent / name))
        _stage_project(source, folder, name, include_project_auxiliary_files=True)
        return folder / (name + '.sgp')


def _import_project_files(path: Path, destination_parent: Path | None = None) -> Path:
    """Accept either an extracted Project.cfg or a portable project ZIP."""
    path = Path(path).expanduser().resolve()
    if path.suffix.casefold() == '.zip':
        return _import_zip_package(path, destination_parent)
    if path.name != 'Project.cfg':
        raise ValueError('Select Project.cfg or a .zip package.')
    return _attach_entry_to_legacy(path)


def _new_project_folder(data: ProjectCreateRequest) -> tuple[Path, str]:
    name = _normalize_project_name(data.name)
    if data.parent_directory and data.destination:
        raise ValueError('Specify a parent directory or a destination, not both.')
    if data.parent_directory is not None:
        parent = Path(data.parent_directory).expanduser()
        if not parent.is_absolute() or not parent.is_dir():
            raise ValueError('Choose an existing absolute parent directory.')
        return _new_folder(str(parent / name)), name
    if data.destination is not None:
        # Compatibility for established API callers and existing tests.
        return _new_folder(data.destination), name
    raise ValueError('Choose an existing parent directory.')


def _new_folder(raw: str) -> Path:
    folder = Path(raw).expanduser()
    if not folder.is_absolute():
        raise ValueError('Enter the full local folder path (absolute or ~/...).')
    folder = folder.resolve()
    if folder.exists():
        raise ValueError('Destination already exists; choose a new empty project folder.')
    if not folder.parent.exists() or not folder.parent.is_dir():
        raise ValueError('Destination parent folder does not exist. Create it first.')
    return folder


def _stage_project(source: 'Workspace', folder: Path, name: str, language: str | None = None,
                   blank: bool = False, include_project_auxiliary_files: bool = False) -> Path:
    """Stage portable project inputs; optionally include auxiliary project/ files."""
    settings, _ = load_project(source.project_file)
    config = source.project_file.read_text(encoding='utf-8-sig')
    if blank:
        config = config.replace('Spanish G2P reference project', 'New language project')
        config = ''.join(line for line in config.splitlines(keepends=True) if not line.startswith(partitions.MARKER))
    updates: dict[str, Any] = {'PROJECT_NAME': name, 'PROJECT_BASE_DIR': '..'}
    if language is not None:
        updates['PROJECT_LANGUAGE'] = language
    files = {}
    existing_names = set()
    for key, setting in FILE_KEYS.items():
        if setting not in settings:
            continue
        src = source.locate(key)
        # Preview 063: only freshly created blank projects use the canonical
        # GOLD corpus name. Imports, full copies and existing .txt projects
        # retain their original filename without silent migration.
        if blank and key == 'corpus':
            filename = 'Corpus.cps'
        elif blank and key == 'rules':
            filename = 'G2P_Rules.rlp'
        else:
            filename = src.name
        if filename in existing_names:
            raise ValueError(f'Two project inputs have the same name: {filename}. Rename them first.')
        existing_names.add(filename)
        updates[setting] = 'project/' + filename
        if blank and key in ('rules','graphemes','phonemes','exceptions','corpus'):
            initial = '# Rulipop: add pronunciation rules below.\n' if key == 'rules' else ''
            files[filename] = initial.encode('utf-8')
        else:
            content = src.read_bytes()
            if blank and key in ('corpus_cfg','em_cfg','g2p_cfg'):
                empty_fields = {
                    'corpus_cfg': ('ORTHOGRAPHIC_PATTERNS','TARGETED_COVERAGE_CASES'),
                    'em_cfg': ('MAPPINGS_TO_MONITOR','FORBIDDEN_MAPPINGS','VALIDATED_MAPPINGS'),
                    'g2p_cfg': ('GRAPHEMES_TO_MONITOR',),
                }[key]
                parsed=ast.parse(content.decode('utf-8-sig'))
                present={t.id for node in parsed.body if isinstance(node,ast.Assign)
                         for t in node.targets if isinstance(t,ast.Name)}
                content=_replace_cfg_assignments(content.decode('utf-8-sig'),
                    {field: [] for field in empty_fields if field in present}).encode('utf-8')
                content = content.replace(b'SPANISH REFERENCE PROJECT', b'LANGUAGE-NEUTRAL PROJECT')
            files[filename] = content
    # Research notes always travel with project/ inputs. Existing projects
    # without Notes.txt start with an empty notebook; do not change the source.
    # This file is intentionally absent from Project.cfg and the G2P engine.
    notes = source.notes_path()
    if NOTES_FILENAME in existing_names:
        raise ValueError('Notes.txt conflicts with a configured project input.')
    files[NOTES_FILENAME] = b'' if blank or not notes.is_file() else notes.read_bytes()
    # A generated collection brief is a portable project/ artifact (not a
    # linguistic input). Copies preserve the last explicit snapshot; genuinely
    # new blank projects must not inherit another project's collection needs.
    brief = source.collection_brief_path()
    if not blank and brief.is_file():
        if COLLECTION_BRIEF_FILENAME in existing_names:
            raise ValueError('Collection_Brief.md conflicts with a project input.')
        files[COLLECTION_BRIEF_FILENAME] = brief.read_bytes()
    if not blank and partitions.present(source):
        partitions.check(source)
        for filename in partitions.NAMES:
            original = partitions.directory(source)/filename
            if original.is_file():
                files[filename] = original.read_bytes()
    name = _normalize_project_name(name)
    updates['PROJECT_NAME'] = name
    newconfig = _replace_cfg_assignments(config, updates).encode('utf-8')
    # Stage everything in a private directory and publish only after validation.
    staged = folder.parent / ('.' + folder.name + '.sweetg2p-stage-' + os.urandom(4).hex())
    try:
        staged.mkdir(parents=False)
        project = staged / 'project'
        project.mkdir()
        (project / 'Project.cfg').write_bytes(newconfig)
        (staged / (_normalize_project_name(name) + '.sgp')).write_bytes(_sgp_bytes())
        for filename, content in files.items():
            (project / filename).write_bytes(content)
        if include_project_auxiliary_files and source.project_file.parent.name == 'project':
            # A shareable configuration is precisely the project/ directory.
            # Preserve extra linguistic materials placed there by collaborators,
            # but never copy external results/, reports/, logs/ or symlinks.
            src_project = source.project_file.parent
            for original in sorted(src_project.rglob('*')):
                relative = original.relative_to(src_project)
                if len(relative.parts) > 7 or original.is_symlink():
                    raise ValueError('Project configuration has an unsafe auxiliary file or path.')
                dest = project / relative
                if original.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                elif original.is_file() and not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if original.stat().st_size > 100 * 1024 * 1024:
                        raise ValueError('Project auxiliary file exceeds the safe 100 MB limit.')
                    shutil.copyfile(original, dest)
        Workspace(project / 'Project.cfg')
        os.replace(staged, folder)
    finally:
        if staged.exists():
            shutil.rmtree(staged)
    return folder / 'project' / 'Project.cfg'


def _download_project_files(workspace: 'Workspace') -> bytes:
    """The download contains only inputs, never EM or generated reports."""
    with tempfile.TemporaryDirectory(prefix='sweetg2p-download-') as tmp:
        folder=Path(tmp)/'Project_Download'
        project_cfg=_stage_project(workspace,folder,workspace.settings['PROJECT_NAME'])
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
            entry = folder / (_normalize_project_name(workspace.settings['PROJECT_NAME']) + '.sgp')
            archive.write(entry, arcname=entry.name)
            for file in sorted(project_cfg.parent.iterdir()):
                if file.is_file():
                    archive.write(file,arcname='project/'+file.name)
        return output.getvalue()




def _export_project_configuration(workspace: 'Workspace') -> bytes:
    """Export just project/ as portable inputs; omit .sgp, EM, logs and reports.

    Use the existing validated staging code to rebase Project.cfg so colleagues
    can extract this ZIP anywhere. The original project is never rewritten.
    """
    with tempfile.TemporaryDirectory(prefix='sweetg2p-configuration-export-') as tmp:
        root = Path(tmp) / 'Project_Configuration'
        cfg = _stage_project(workspace, root, workspace.settings['PROJECT_NAME'],
                             include_project_auxiliary_files=True)
        output = io.BytesIO()
        regular_files = [f for f in sorted(cfg.parent.rglob('*')) if f.is_file()]
        if (len(regular_files) > 1500 or
                sum(f.stat().st_size for f in regular_files) > 300 * 1024 * 1024):
            raise ValueError('Project configuration exceeds the safe ZIP size limit.')
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for file in regular_files:
                if file.stat().st_size > 100 * 1024 * 1024:
                    raise ValueError('Project configuration contains an oversized file.')
                archive.write(file, arcname='project/' + file.relative_to(cfg.parent).as_posix())
        return output.getvalue()


# A full project means the complete workspace (project/, outputs and history),
# not the input-only shareable configuration. Always build a portable .sgp and
# Project.cfg in a separate staging directory before publishing a destination.
_FULL_PROJECT_LIMIT = 5 * 1024 * 1024 * 1024  # 5 GiB of regular files
_FULL_PROJECT_ENTRY_LIMIT = 30000


def _full_project_source_files(workspace: 'Workspace'):
    """Yield safe files/directories under the *configured* project root.

    Never follow symlinks or copy outside the project. Count/size limits protect
    against accidentally packing a large unrelated directory. Preserve hidden
    and supplementary project files as part of a complete workspace.
    """
    root = workspace.base.resolve()
    if not workspace.project_file.is_relative_to(root):
        raise ValueError('Project.cfg lies outside the project base; cannot copy a full workspace safely.')
    count, total = 0, 0
    for child in sorted(root.rglob('*')):
        if child.is_symlink():
            raise ValueError('The full project contains a symbolic link; remove or replace it before copying.')
        if not child.is_file() and not child.is_dir():
            raise ValueError('The full project contains an unsupported special file.')
        count += 1
        if count > _FULL_PROJECT_ENTRY_LIMIT:
            raise ValueError('Full project has too many entries to copy safely.')
        if child.is_file():
            total += child.stat().st_size
            if total > _FULL_PROJECT_LIMIT:
                raise ValueError('Full project exceeds the 5 GiB copy limit.')
        yield child


def _stage_full_project(workspace: 'Workspace', folder: Path, name: str) -> Path:
    """Create a full, portable, non-overwriting copy atomically.

    Rebase Project.cfg and keep the internal project/ package; then preserve
    reports, logs, EM, histories, and other files under the source base. No
    source file is modified. A failed operation leaves no destination folder.
    """
    name = _normalize_project_name(name)
    folder = Path(folder).expanduser().resolve()
    root = workspace.base.resolve()
    if folder.is_relative_to(root):
        raise ValueError('Cannot save a complete project inside itself.')
    if folder.exists():
        raise ValueError('Destination already exists; choose a new empty project folder.')
    if not folder.parent.is_dir():
        raise ValueError('Destination parent folder does not exist.')
    # Validate entire source tree before writing even a staging directory.
    entries = list(_full_project_source_files(workspace))
    with tempfile.TemporaryDirectory(prefix='.sweetg2p-full-stage-', dir=folder.parent) as temp:
        staged_root = Path(temp) / 'complete'
        _stage_project(workspace, staged_root, name)
        for origin in entries:
            rel = origin.relative_to(root)
            # The standardized project/ subtree is handled carefully below;
            # historical .sgp entries are replaced by the new named entry.
            if len(rel.parts) == 1 and origin.suffix.casefold() == '.sgp':
                continue
            if origin.parent == partitions.directory(workspace) and partitions.reserved_name(origin.name):
                continue  # portable reserved files already copied into project/
            if origin == workspace.project_file:
                continue  # rebased internal Project.cfg is authoritative
            destination = staged_root / rel
            if origin.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            elif not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(origin, destination)
        # A new complete workspace always has these output roots, even when
        # no EM training or rule evaluation has been performed yet.
        for dirname in ('results', 'reports', 'logs'):
            (staged_root / dirname).mkdir(exist_ok=True)
        # Full copy must not accidentally retain a redundant top-level cfg.
        if workspace.project_file.parent == root:
            (staged_root / 'Project.cfg').unlink(missing_ok=True)
        final_cfg = staged_root / 'project' / 'Project.cfg'
        checked = Workspace(_resolve_project_entry(staged_root / (name + '.sgp')))
        if checked.project_file != final_cfg.resolve():
            raise ValueError('Staged full project did not produce a valid .sgp entry.')
        # Never replace an existing destination. Staging is on same filesystem.
        if folder.exists():
            raise ValueError('Destination was created while the copy was in progress.')
        os.rename(staged_root, folder)
    return folder / 'project' / 'Project.cfg'


def _rename_full_project(workspace: 'Workspace', entry: Path | None, name: str):
    """Rename a conventional portable workspace in place; never copy/delete data.

    Historical logs retain their original paths. Legacy/nonportable layouts must
    first be saved as a portable .sgp project. Roll back ordinary filesystem errors.
    """
    name = _normalize_project_name(name)
    root = workspace.base.resolve()
    cfg = workspace.project_file
    if (entry is None or entry != _project_entry_for_cfg(cfg)
            or entry.parent != root or cfg.parent != root / 'project'):
        raise ValueError('Rename requires a portable .sgp project. Use Save Project As first.')
    settings, _ = load_project(cfg)
    if Path(settings['PROJECT_BASE_DIR']).is_absolute() or (cfg.parent / settings['PROJECT_BASE_DIR']).resolve() != root:
        raise ValueError('Rename requires a relative project base directory. Use Save Project As first.')
    if any(not path.is_relative_to(root) for path in workspace.paths().values()):
        raise ValueError('Project input is outside the project folder.')
    destination = root.with_name(name)
    if destination == root and settings['PROJECT_NAME'] == name:
        return workspace, entry
    if destination == root or destination.exists() or destination.is_symlink():
        raise HTTPException(409, 'A folder with this name already exists. Nothing was renamed.')
    # Check source safety and ensure the conventional entry is unique.
    if any(p.is_symlink() for p in root.rglob('*')):
        raise ValueError('Rename does not support symbolic links inside the project.')
    if len(list(root.glob('*.sgp'))) != 1:
        raise ValueError('Rename requires exactly one .sgp entry in the project folder.')
    original = cfg.read_bytes()
    updated = _replace_cfg_assignments(original.decode('utf-8-sig'), {'PROJECT_NAME': name}).encode('utf-8')
    moved = destination / cfg.relative_to(root)
    old_entry = destination / entry.name
    new_entry = destination / (name + '.sgp')
    # All names are siblings on the same filesystem; retain the entire tree.
    if destination.exists() or destination.is_symlink():
        raise HTTPException(409, 'Destination already exists.')
    root.rename(destination)
    entry_renamed = False
    cfg_changed = False
    temporary = None
    try:
        old_entry.rename(new_entry)
        entry_renamed = True
        fd, temporary = tempfile.mkstemp(prefix='.rename-project-', dir=moved.parent)
        with os.fdopen(fd, 'wb') as out:
            out.write(updated)
            out.flush()
            os.fsync(out.fileno())
        shutil.copymode(moved, temporary)
        os.replace(temporary, moved)
        cfg_changed = True
        candidate = Workspace(_resolve_project_entry(new_entry))
        if candidate.base != destination or candidate.settings['PROJECT_NAME'] != name:
            raise ValueError('Renamed project failed validation.')
        candidate.paths()
        return candidate, new_entry
    except Exception:
        if cfg_changed:
            moved.write_bytes(original)
        if entry_renamed:
            new_entry.rename(old_entry)
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
        destination.rename(root)
        raise


def _export_full_project_archive(workspace: 'Workspace') -> Path:
    """Return a temporary on-disk ZIP; the HTTP response deletes it afterwards."""
    name = _normalize_project_name(workspace.settings['PROJECT_NAME'])
    fd, output = tempfile.mkstemp(prefix='sweetg2p-full-', suffix='.zip')
    os.close(fd)
    path = Path(output)
    try:
        with tempfile.TemporaryDirectory(prefix='sweetg2p-full-export-') as tmp:
            root = Path(tmp) / name
            _stage_full_project(workspace, root, name)
            with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED,
                                 allowZip64=True) as archive:
                for f in sorted(root.rglob('*')):
                    arcname = (Path(name) / f.relative_to(root)).as_posix()
                    archive.write(f, arcname=arcname + '/' if f.is_dir() else arcname)
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _full_project_zip_name(workspace: 'Workspace') -> str:
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    return _normalize_project_name(workspace.settings['PROJECT_NAME']) + '_full_' + stamp + '.zip'


def _configuration_zip_name(workspace: 'Workspace') -> str:
    return _normalize_project_name(workspace.settings['PROJECT_NAME']) + '_configuration.zip'


def _attachment_header(filename: str) -> str:
    """RFC 5987 UTF-8 filename, and a conservative ASCII fallback."""
    safe = re.sub(r'[^A-Za-z0-9._-]', '_', filename)
    return f'attachment; filename="{safe}"; filename*=UTF-8\'\'{quote(filename, safe="")}'

def friendly_exception(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _empty_symbol_references(workspace: 'Workspace', old: str) -> list[str]:
    """Report active deletion references before changing the configured token.

    Do not scan logs/reports/learned EM models: those are historical outputs,
    and must never be rewritten merely by saving Project.cfg.
    """
    issues = []
    paths = workspace.paths()
    rules_path = paths['rules']
    for lineno, raw in enumerate(rules_path.read_text(encoding='utf-8-sig').splitlines(), 1):
        instruction = raw.split('#', 1)[0].strip()
        if '->' not in instruction:
            continue
        right = instruction.split('->', 1)[1].split('/', 1)[0].strip()
        if right == old or old in right.split():
            issues.append(f'{rules_path.name}:{lineno}')
    # EM decisions are optional; comments are excluded by the literal CFG reader.
    em_path = paths.get('em_cfg')
    if em_path and em_path.is_file():
        tree = ast.parse(em_path.read_text(encoding='utf-8-sig'))
        for node in tree.body:
            if (not isinstance(node, ast.Assign) or len(node.targets) != 1
                    or not isinstance(node.targets[0], ast.Name)
                    or node.targets[0].id not in ('FORBIDDEN_MAPPINGS', 'VALIDATED_MAPPINGS')):
                continue
            for pair in ast.literal_eval(node.value):
                if isinstance(pair, (tuple, list)) and len(pair) == 2 and isinstance(pair[1], str) and old in pair[1].split():
                    issues.append(f'{em_path.name}:{node.targets[0].id}')
                    break
    for key in ('exceptions', 'corpus'):
        path = paths.get(key)
        if path and path.is_file():
            for lineno, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
                text = raw.strip()
                if not text or text.startswith('#') or '\t' not in text:
                    continue
                if old in text.split('\t', 1)[1].split():
                    issues.append(f'{path.name}:{lineno}')
                    break
    return issues

class Workspace:
    def __init__(self, config: Path):
        self.project_file = config.expanduser().resolve(strict=True)
        self.lock = threading.RLock()
        self.notes_lock = threading.RLock()
        self._last = None
        self._evaluation_entry = None
        self._rule_evidence_cache = None  # one saved-input snapshot, memory only
        self._rda_reuse = CandidateReuse()
        self._maintenance_safe = None
        self._refinement_preview = None
        self.settings, _ = load_project(self.project_file)
        self.base = resolve_base(self.project_file, self.settings['PROJECT_BASE_DIR'])
        if not self.base.is_dir():
            raise ValueError('Project base directory does not exist.')

        self._lea_reports = {}
        try:
            partitions.recover(self)
        except HTTPException:
            pass  # status and API gates fail closed until recovery
        lea.recover(self)

    def notes_path(self) -> Path:
        """Fixed per-project notebook under project/; no user-supplied paths."""
        project_dir = self.base / 'project'
        path = project_dir / NOTES_FILENAME
        if project_dir.is_symlink() or path.is_symlink():
            raise ValueError('Research notes cannot use symbolic links.')
        if not path.resolve().is_relative_to(self.base.resolve()):
            raise ValueError('Research notes path escapes the project.')
        if path.exists() and not path.is_file():
            raise ValueError('Notes.txt must be a regular file.')
        if any(path.resolve() == configured.resolve() for configured in self.paths().values()):
            raise ValueError('Notes.txt cannot also be a configured linguistic input.')
        return path

    def collection_brief_path(self) -> Path:
        """Fixed generated artifact inside project/, never a user-supplied path."""
        project_dir = self.base / 'project'
        path = project_dir / COLLECTION_BRIEF_FILENAME
        if project_dir.is_symlink() or path.is_symlink():
            raise ValueError('Collection brief cannot use symbolic links.')
        if not path.resolve().is_relative_to(self.base.resolve()):
            raise ValueError('Collection brief path escapes the project.')
        if path.exists() and not path.is_file():
            raise ValueError('Collection brief must be a regular file.')
        return path

    def generate_collection_brief(self) -> dict:
        """Explicit refresh: recompute stage-001 GOLD needs and atomically save Markdown."""
        with self.lock:
            path = self.collection_brief_path()
            if path.is_file():
                current = path.read_bytes()
                if not current.decode('utf-8-sig').startswith(COLLECTION_BRIEF_MARKER):
                    raise HTTPException(409, 'An existing Collection_Brief.md is not generated by SweetG2P. Move it aside before generating to protect its contents.')
            report = self.analyze_corpus(include_rule_evidence=False)  # GOLD coverage only.
            records, _ = read_corpus(self.locate('corpus'))
            settings, _ = load_project(self.project_file)
            # Read the same literal AST configuration as the form; never eval().
            cfg_path = self.locate('corpus_cfg')
            parsed = ast.parse(cfg_path.read_text(encoding='utf-8-sig'))
            assignments = {target.id: ast.literal_eval(node.value)
                           for node in parsed.body if isinstance(node, ast.Assign)
                           for target in node.targets if isinstance(target, ast.Name)}
            cases = assignments.get('TARGETED_COVERAGE_CASES', [])
            if not isinstance(cases, list):
                raise ValueError('Invalid TARGETED_COVERAGE_CASES configuration.')
            content = build_collection_brief(
                project_name=settings['PROJECT_NAME'], language=settings['PROJECT_LANGUAGE'],
                inventory_missing=report['inventory_missing'],
                tracked_all=report['targeted_all'], records=records,
                tracked_cases=cases,
            )
            payload = content.encode('utf-8')
            if len(payload) > 2_500_000:
                raise HTTPException(413, 'Collection brief exceeds 2.5 MB. Reduce collection goals.')
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix='.collection-brief-', suffix='.tmp', dir=str(path.parent))
            try:
                with os.fdopen(fd, 'wb') as out:
                    out.write(payload)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(temp, path)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
            return {'ok': True, 'name': COLLECTION_BRIEF_FILENAME,
                    'content': content, 'sha': digest(payload),
                    'report': report, 'file_tree': self.file_tree()}

    def ensure_notes(self) -> Path:
        """Create Notes.txt lazily for existing projects. Never overwrite."""
        path = self.notes_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ValueError('Research notes cannot use symbolic links.')
        with path.open('ab'):
            pass
        return path

    def has_corpus_and_inventories(self) -> bool:
        """Do not autorun incomplete, newly created project input files."""
        try:
            for key in ('corpus', 'graphemes', 'phonemes'):
                with self.locate(key).open(encoding='utf-8-sig') as stream:
                    if not any(line.strip() and not line.lstrip().startswith('#') for line in stream):
                        return False
            return True
        except (OSError, HTTPException, UnicodeError):
            return False

    def paths(self):
        settings, _ = load_project(self.project_file)
        base = resolve_base(self.project_file, settings['PROJECT_BASE_DIR'])
        result = {'project_cfg': self.project_file}
        for key, setting in FILE_KEYS.items():
            if setting in settings:
                result[key] = project_path(base, settings[setting], setting)
        partitions.protect_paths(self, result)
        return result

    def locate(self, key):
        paths = self.paths()
        if key not in paths:
            raise HTTPException(404, f'File not configured: {key}')
        path = paths[key]
        if not path.is_file():
            raise HTTPException(404, f'File is missing: {path.name}')
        return path

    def saved_bytes(self, path, text, expected_sha, *, backup=True, invalidate_result=True, update_metadata=True):
        before = path.read_bytes()
        if digest(before) != expected_sha:
            raise HTTPException(409, 'This file was changed outside SweetG2P. Reload it before saving.')
        if update_metadata:
            self._migrate_legacy_views()
            if path == self.paths().get('corpus') or path == self.paths().get('em_cfg'):
                self._capture_em_semantic_provenance()
        after = text.encode('utf-8')
        if path == self.paths().get('corpus') and partitions.present(self):
            partitions.check(self, proposed=after)
        if len(after) > 2_500_000:
            raise HTTPException(413, 'File is too large for this preview editor.')
        if after == before:
            return digest(after)
        if backup:
            backups = self.base / 'results' / 'sweetg2p' / 'backups'
            backups.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            shutil.copyfile(path, backups / (path.name + '.' + stamp + '.bak'))
        fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'wb') as fh:
                fh.write(after)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        if invalidate_result:
            self._last = None
        return digest(after)

    def rename_project_file(self, key: str, new_name: str, expected_sha: str):
        if key not in FILE_KEYS:
            raise HTTPException(422, 'Only project input files can be renamed; Project.cfg must keep its name.')
        name = unicodedata.normalize('NFC', new_name.strip())
        if partitions.reserved_name(name):
            raise HTTPException(422, 'That filename is reserved for evaluation partitions.')
        if (not name or name.startswith('.') or name in ('.', '..') or
            '/' in name or '\\' in name or any(ord(ch) < 32 for ch in name) or len(name) > 120):
            raise HTTPException(422, 'Enter a filename without directory separators or control characters.')
        with self.lock:
            path = self.locate(key)
            old_suffix = path.suffix.lower()
            new_suffix = Path(name).suffix.lower()
            allowed_suffixes = {old_suffix}
            if key == 'rules' and old_suffix == '.rls':
                allowed_suffixes.add('.rlp')
            # Preview 062: permit a one-way, explicit migration of an existing
            # GOLD corpus from .txt to .cps using the same transactional Rename.
            # Other project files must keep their former extension. A .cps corpus
            # cannot silently become .txt again after the migration.
            if key == 'corpus' and old_suffix == '.txt':
                allowed_suffixes.add('.cps')
            if new_suffix not in allowed_suffixes:
                if key == 'corpus' and old_suffix == '.txt':
                    raise HTTPException(422, 'Rename the GOLD corpus with .txt or .cps. To migrate, use .cps.')
                raise HTTPException(422, 'Keep the file extension (' + old_suffix + ').')
            if digest(path.read_bytes()) != expected_sha:
                raise HTTPException(409, 'File was changed elsewhere; reload before renaming.')
            dest=path.with_name(name)
            if dest == path:
                return {'ok': True, 'name': path.name}
            if dest.exists():
                raise HTTPException(409, 'A file with this name already exists.')
            # Change the path in Project.cfg as one transaction; restore on failure.
            project_text=self.project_file.read_text(encoding='utf-8-sig')
            project_sha=digest(self.project_file.read_bytes())
            relative=dest.relative_to(self.base).as_posix()
            updated=_replace_cfg_assignments(project_text,{FILE_KEYS[key]:relative})
            path.rename(dest)
            try:
                self.saved_bytes(self.project_file,updated,project_sha)
                self.settings,_=load_project(self.project_file)
                self.base=resolve_base(self.project_file,self.settings['PROJECT_BASE_DIR'])
                self.locate(key)
            except Exception:
                dest.rename(path)
                # Restore only when this transaction was responsible for the changed cfg.
                if self.project_file.read_text(encoding='utf-8-sig') == updated:
                    self.project_file.write_text(project_text,encoding='utf-8')
                raise
            self._last=None
            return {'ok': True,'name':name,'key':key}

    def file_tree(self):
        groups = [
            ('Language files', ['rules', 'graphemes', 'phonemes', 'exceptions']),
            ('Gold corpus', ['corpus']),
            ('Research notes', ['notes']),
            ('Collection brief', ['collection_brief']),
            ('Configuration', ['project_cfg', 'corpus_cfg', 'em_cfg', 'g2p_cfg']),
        ]
        paths = self.paths()
        paths['notes'] = self.notes_path()
        paths['collection_brief'] = self.collection_brief_path()
        return [{'label': label,
                 'files': [{'key': key, 'name': paths[key].name, 'form': key in CONFIG_KEYS,
                            'exists': paths[key].is_file()}
                           for key in keys if key in paths and (key != 'collection_brief' or paths[key].is_file())]} for label, keys in groups if label != 'Collection brief' or paths['collection_brief'].is_file()]

    @staticmethod
    def _history_per_fields(summary):
        """Only persist an actual measured PER, including zero and undefined."""
        fields = ('per_on_completed', 'per_edit_count', 'per_reference_phonemes', 'per_completed_gold')
        return {field: summary[field] for field in fields if field in summary}

    @staticmethod
    def _history_matches_metrics(row, summary):
        fields = ('total', 'gold', 'correct', 'coverage', 'accuracy', 'lexicon')
        return all(field in row and row[field] == summary.get(field) for field in fields) and (
            'incorrect' not in row or row['incorrect'] == summary.get('incorrect'))

    def _write_history(self, summary, rule_sha, corpus_sha, lex_sha):
        target = self.base / 'results' / 'sweetg2p' / 'history.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            rows = json.loads(target.read_text(encoding='utf-8')) if target.exists() else []
        except (ValueError, OSError):
            rows = []
        key = ':'.join((rule_sha, corpus_sha, lex_sha))
        # This is a chronological revision log, not a set of unique inputs.
        # Returning to an older configuration (A -> B -> A) is a new revision.
        # Suppress only consecutive evaluations of the same inputs and scores.
        changed = Workspace._recover_history_per(self, rows)
        existing = rows[-1] if rows and rows[-1].get('input_key') == key and rows[-1].get('partition_id') == partitions.identity(self) else None
        if existing is not None and (
                not Workspace._history_matches_metrics(existing, summary) or
                any(field in existing and existing[field] != value
                    for field, value in Workspace._history_per_fields(summary).items())):
            existing = None
        if existing is None:
            rows.append({'partition_id':partitions.identity(self), 'date': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                         'input_key': key, 'total': summary['total'], 'correct': summary['correct'],
                         'gold': summary['gold'], 'coverage': summary['coverage'],
                         'accuracy': summary['accuracy'], 'lexicon': summary['lexicon'],
                         'incorrect': summary['incorrect'], **Workspace._history_per_fields(summary)})
            changed = True
        elif ('per_on_completed' not in existing and
              Workspace._history_matches_metrics(existing, summary)):
            # A repeated evaluation of the same historical input may fill the
            # missing metric, without creating a duplicate or replacing old scores.
            additions = Workspace._history_per_fields(summary)
            existing.update({k:v for k,v in additions.items() if k not in existing})
            changed = changed or bool(additions)
        if changed:
            target.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return [row for row in rows if row.get('partition_id') == partitions.identity(self)][-80:]

    def evaluate(self):
        with self.lock:
            started = perf_counter()
            valid, loglines, report, compiled, validation = compile_project(self.project_file)
            if not valid:
                self._last = {
                    'valid': False, 'stage': 'validation', 'metrics': None, 'rows': [],
                    'diagnostics': [{**d, 'file': self.locate('rules').name} for d in validation['diagnostics']],
                    'history': self.history(), 'message': 'Fix Rulipop errors before running G2P.',
                }
                self._remember_view_best_effort('evaluation', self._last)
                return self._last
            data, rows, problems, report = run_project(self.project_file, transcription_runner=transcribe_entries)
            if not data.get('valid'):
                self._last = {'valid': False, 'stage': 'transcription', 'metrics': None, 'rows': [],
                              'diagnostics': problems, 'history': self.history(), 'message': 'Engine validation failed.'}
                self._remember_view_best_effort('evaluation', self._last)
                return self._last
            decorate(rows)
            result = metrics_for(rows)
            # A separate diagnostic for partial progress: how far rules can
            # advance from the start, even when no full transcription exists.
            engine, engine_errors = self._fresh_engine(self.locate('rules').read_text(encoding='utf-8-sig'))
            if engine is None:
                raise HTTPException(500, 'Could not compute partial rule coverage: '+str(engine_errors[:1]))
            for row in rows:
                row['reachable_prefix_chars'] = reachable_prefix_length(
                    engine, row['word'], row['status'] == 'OK')
                row['orthographic_chars'] = len(row['word'])
                row['local_match_chars'] = locally_matched_characters(
                    engine, row['word'], row['status'] == 'OK')
            local_match_count = sum(row['local_match_chars'] for row in rows)
            prefix_count = sum(row['reachable_prefix_chars'] for row in rows)
            char_count = sum(row['orthographic_chars'] for row in rows)
            result['partial_reach_chars'] = prefix_count
            result['orthographic_chars'] = char_count
            result['partial_reach'] = round(100 * prefix_count / char_count, 2) if char_count else 0
            result['partial_note'] = 'Maximal reachable orthographic prefix; NOT phoneme accuracy or verified full coverage.'
            result['local_match_chars'] = local_match_count
            result['local_match_coverage'] = round(100 * local_match_count / char_count, 2) if char_count else 0
            result['local_match_note'] = 'Positions matched by at least one locally applicable rule, including unreachable positions; NOT accuracy.'
            paths = self.paths()
            history = self._write_history(result, _semantic_input_digest('rules',paths['rules'].read_bytes()),
                                          _semantic_input_digest('corpus',paths['corpus'].read_bytes()),
                                          _semantic_input_digest('exceptions',paths['exceptions'].read_bytes()))
            self._last = {'valid': True, 'stage': 'evaluation', 'metrics': result, 'rows': rows,
                          'diagnostics': problems, 'history': history,
                          'rule_lines': [rule['line'] for rule in engine.rules],
                          'elapsed_seconds': round(perf_counter()-started, 3),
                          'message': 'Validated using the existing stage 003 and 004 engines.'}
            self._remember_view_best_effort('evaluation', self._last)
            return self._last

    def _run_stage(self, stage: str, filename: str, timeout: int):
        """Execute a verified stage with this workspace's project; never use a shell."""
        script = CORE_ROOT / stage / filename
        if not script.is_file():
            raise HTTPException(503, f'The {stage} module is not installed.')
        try:
            completed = subprocess.run(
                [sys.executable, '-X', 'utf8', str(script), '--project', str(self.project_file)],
                cwd=str(PACKAGE_ROOT), capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(408, f'{stage} timed out. Review the project and try again.')
        except OSError as exc:
            raise HTTPException(503, f'Cannot launch {stage}: {exc}')
        if completed.returncode:
            detail = (completed.stderr.strip() or completed.stdout.strip() or 'Unknown error')[-2400:]
            raise HTTPException(422, f'{stage} failed: {detail}')
        return completed.stdout

    def _run_em_stage_streaming(self, on_output: Callable[[str], None], timeout: int = 900):
        """Forward actual trainer stdout while it runs; never buffer until completion.

        The EM numerical code and its existing artifacts are left unchanged.
        stderr is merged to avoid a full pipe deadlocking the child process.
        """
        script = CORE_ROOT / '002_EM_Algorithm' / 'EM_Trainer.py'
        if not script.is_file():
            raise HTTPException(503, 'The 002_EM_Algorithm module is not installed.')
        try:
            process = subprocess.Popen(
                [sys.executable, '-X', 'utf8', '-u', str(script), '--project', str(self.project_file)],
                cwd=str(PACKAGE_ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace', bufsize=1,
            )
        except OSError as exc:
            raise HTTPException(503, f'Cannot launch EM: {exc}')
        expired = threading.Event()
        def stop_on_timeout():
            if process.poll() is None:
                expired.set()
                process.kill()
        watchdog = threading.Timer(timeout, stop_on_timeout)
        watchdog.daemon = True
        watchdog.start()
        tail = []
        try:
            for line in process.stdout:
                line = line.rstrip('\r\n')
                tail.append(line)
                if len(tail) > 40:
                    tail.pop(0)
                on_output(line)
            returncode = process.wait()
        finally:
            watchdog.cancel()
            if process.stdout:
                process.stdout.close()
            if process.poll() is None:
                process.kill()
                process.wait()
        if expired.is_set():
            raise HTTPException(408, 'EM training timed out. Review the corpus and EM configuration.')
        if returncode:
            raise HTTPException(422, '002_EM_Algorithm failed: ' + ('\n'.join(tail).strip() or 'Unknown error')[-2400:])
        return '\n'.join(tail)

    def _inspect_corpus(self) -> list[dict]:
        """Single GOLD preflight for Validate, Request Examples and EM."""
        try:
            graphemes = set(read_inventory(self.locate('graphemes'), 'Graphemes.grp', single_character=True))
            phonemes = set(read_inventory(self.locate('phonemes'), 'Phonemes.phn'))
        except (ConfigurationError, ValueError, UnicodeError, OSError) as exc:
            return [{'severity': 'ERROR', 'code': 'CORPUS-E006', 'file': 'Project.cfg',
                     'line': None, 'source': '',
                     'message': 'Cannot read the grapheme or phoneme inventories.',
                     'advice': 'Check Graphemes.grp and Phonemes.phn.', 'technical': str(exc)}]
        return inspect_corpus(self.locate('corpus'), graphemes, phonemes)

    def _ensure_corpus_valid(self):
        """Prevent opaque failures in stage 001 or EM; never mutate inputs."""
        diagnostics = self._inspect_corpus()
        if diagnostics:
            raise HTTPException(422, detail={
                'code': 'CORPUS-E001',
                'message': f'Corpus has {len(diagnostics)} error(s). Review Diagnostics for every affected line.',
                'diagnostics': diagnostics,
            })

    def validate_corpus(self):
        """Report ALL GOLD input errors before running coverage analysis."""
        with self.lock:
            diagnostics = self._inspect_corpus()
            advice = ('Use a literal TAB to separate word and GOLD transcription. '
                      'Keep each word only once; use declared graphemes and phonemes.')
            if diagnostics:
                return {'valid': False, 'message': validation_message(diagnostics),
                        'advice': advice, 'diagnostics': diagnostics}
            try:
                check = self.analyze_corpus(include_rule_evidence=False)
            except (HTTPException, ConfigurationError, ValueError, UnicodeError, OSError) as exc:
                technical = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
                details = {'severity': 'ERROR', 'code': 'CORPUS-E006',
                           'file': 'Corpus.cfg', 'line': None, 'source': '',
                           'message': 'Corpus analysis configuration or execution failed.',
                           'advice': 'Review Corpus.cfg and the project configuration.',
                           'technical': technical}
                return {'valid': False, 'message': details['message'],
                        'advice': details['advice'], 'diagnostics': [details]}
            return {'valid': True, 'message': 'Corpus validated successfully.',
                    'summary': check['summary'], 'inventory_missing': check['inventory_missing'],
                    'targeted_missing': check['targeted_missing'],
                    'targeted_total': check['targeted_total'], 'diagnostics': []}

    def analyze_corpus(self, *, include_rule_evidence=True):
        """Run stage 001. Requests are based on the actual corpus and declared targets."""
        with self.lock:
            self._ensure_corpus_valid()
            output = self._run_stage('001_Corpus_Validation', 'Corpus_Validator.py', 120)
            settings, _ = load_project(self.project_file)
            folder = project_path(self.base, settings['CORPUS_RESULTS_DIR'], 'CORPUS_RESULTS_DIR')
            def rows(name):
                path = folder / name
                if not path.is_file():
                    return []
                with path.open(encoding='utf-8-sig', newline='') as fh:
                    return list(csv.DictReader(fh, delimiter='\t'))
            inventory = [row for row in rows('inventory_coverage.tsv') if int(row.get('missing') or 0) > 0]
            targeted = [row for row in rows('targeted_coverage.tsv') if int(row.get('missing') or 0) > 0]
            total_targeted = len(rows('targeted_coverage.tsv'))
            summary = (folder / 'summary.txt').read_text(encoding='utf-8') if (folder / 'summary.txt').is_file() else output
            requests = (folder / 'coverage_requests.txt').read_text(encoding='utf-8') if (folder / 'coverage_requests.txt').is_file() else ''
            all_cases = rows('targeted_coverage.tsv')
            rule_evidence = self.rule_evidence(for_collection=True) if include_rule_evidence else None
            return {'ok': True, 'summary': summary, 'requests': requests,
                    'rule_evidence': rule_evidence,
                    'targeted_all': all_cases,
                    'inventory_missing': inventory, 'targeted_missing': targeted,
                    'targeted_total': total_targeted, 'report': 'reports/corpus/index.html',
                    'message': 'Corpus analysis complete. No words or pronunciations were generated automatically.'}

    def discover_rules(self, on_progress=None, cancelled=None, search=None, on_performance=None):
        """Read-only, explicitly requested candidate discovery using the actual G2P engine.

        Never invokes EM, writes a report, modifies Rulipop, or updates saved
        evaluation snapshots. Every single-rule delta is measured against
        the currently saved GOLD. The user must copy/review changes manually.
        """
        with self.lock:
            started = perf_counter()
            hashes = self.unused_input_hashes()
            rules_path = self.locate('rules')
            corpus_path = self.locate('corpus')
            source = rules_path.read_text(encoding='utf-8-sig')
            current, diagnostics = self._fresh_engine(source)
            if current is None:
                raise HTTPException(422, {'message': 'Fix the Rulipop rules before discovering candidates.',
                                          'diagnostics': diagnostics[:12]})
            entries = read_words(corpus_path, None)
            if not entries or not any(gold for _, gold, _ in entries):
                raise HTTPException(422, 'Add transcribed GOLD words before using Rule Discovery.')
            if any(gold is None for _,gold,_ in entries):
                raise HTTPException(422, 'Rule Discovery requires GOLD transcriptions for all entries.')
            phonemes = set(current.phonemes)
            bad = [(word, token) for word,gold,_ in entries for token in gold if token not in phonemes]
            if bad:
                raise HTTPException(422, 'GOLD contains a phoneme outside Phonemes.phn, e.g. '+repr(bad[0]))
            existing = source.rstrip() + '\n'
            parent_compile_seconds = 0.0
            def timed_compile(text):
                nonlocal parent_compile_seconds
                start = perf_counter()
                try:return compile_snapshot(current, text)
                finally:parent_compile_seconds += perf_counter()-start
            def factory(instruction):
                return timed_compile(existing + instruction + '\n')
            def parse_candidate_rule(instruction):
                # The real Rulipop parser, including inventory, context and
                # boundary validation, is used for discovery slot identity.
                parsed = RLSValidator(instruction, current.compiled['grapheme_inventory'], current.phonemes,
                                      current.compiled['empty_symbol'])
                if not parsed.validate() or len(parsed.rules) != 1:
                    return None
                return parsed.rules[0]
            if search and search['mode'] != 'exploratory':
                search={k:v for k,v in search.items() if k!='max_risk_words'}
            if search and search['mode'] == 'safe':
                search = {**search, 'include_pairs':True, 'algorithms':['standard','extended','phoneme','multi']}
            elif search and search['mode'] not in ('quick','deep'):
                search = {k:v for k,v in search.items() if k != 'algorithms'}
            workers = worker_count(len(entries))
            phases = {}
            last_phase = ['initializing', started]
            def timed_progress(phase, done=0, total=0):
                # Collapse iterative progress into the underlying work phase.
                label = phase.split(':')[4] if phase.startswith('iterative:') else phase
                if label != last_phase[0]:
                    now = perf_counter()
                    if last_phase[0] is not None:
                        phases[last_phase[0]] = phases.get(last_phase[0],0)+now-last_phase[1]
                    last_phase[:] = [label,now]
                if on_progress:on_progress(phase,done,total)
            # A private repository for simulated branches; keep the saved-state
            # repository separate so Deep never poisons later manual searches.
            iterative = search and search['mode'] in ('iterative','hybrid','quick','deep','safe','exploratory')
            reuse = None if os.environ.get('SWEETG2P_RDA_REUSE') == '0' else (CandidateReuse() if iterative else self._rda_reuse)
            if reuse: reuse.start()
            processes = RDAProcesses(workers)
            with processes as parallel:
                if search and search['mode'] == 'exploratory':
                    report = discover_exploratory(current, entries, source, timed_compile, search=search,
                                                  parse_instruction=parse_candidate_rule, on_progress=timed_progress,
                                                  cancelled=cancelled, parallel=parallel, reuse=reuse)
                elif search and search['mode'] == 'multi':
                    report = discover_pairs(current, entries, source, factory, search=search,
                                            parse_instruction=parse_candidate_rule, on_progress=timed_progress, cancelled=cancelled, parallel=parallel, reuse=reuse)
                elif search and search['mode'] in ('iterative','hybrid','quick','deep','safe'):
                    def compile_source(text):
                        return timed_compile(text)
                    algorithm = discover_iterative if search['mode'] == 'iterative' else discover_hybrid
                    report = algorithm(current, entries, source, compile_source,
                                                search=search, parse_instruction=parse_candidate_rule,
                                                on_progress=timed_progress, cancelled=cancelled, parallel=parallel, reuse=reuse)
                else:
                    extra = {'search': {k:v for k,v in search.items() if k not in ('max_steps','include_pairs')}} if search and (search['mode'] in ('extended','phoneme') or search.get('max_candidates',1) is None) else {}
                    report = discover_rule_candidates(current, entries, source, factory,
                                                       on_progress=timed_progress, cancelled=cancelled,
                                                       parse_instruction=parse_candidate_rule, reuse=reuse, **({'parallel':parallel} if parallel else {}), **extra)
            if hashes != self.unused_input_hashes():
                self._rda_reuse = CandidateReuse()
                raise HTTPException(409,'Project inputs changed during discovery. Run again.')
            now = perf_counter()
            phases[last_phase[0]] = phases.get(last_phase[0],0)+now-last_phase[1]
            elapsed = now-started
            performance = {'workers': workers, 'requested': os.environ.get('SWEETG2P_RDA_WORKERS','auto'),
                                     'elapsed_seconds': round(elapsed,6), 'phase_seconds': phases,
                                     'worker_phase_seconds': processes.seconds,
                                     'worker_compute_seconds_sum': processes.compute_seconds,
                                     'worker_compile_seconds_sum': processes.compile_seconds,
                                     'parent_compile_seconds': parent_compile_seconds,
                                     'reuse': dict(reuse.stats) if reuse else None}
            if on_performance:on_performance(performance)
            report['rules_sha'] = digest(rules_path.read_bytes())
            report['corpus_sha'] = digest(corpus_path.read_bytes())
            if search and search['mode'] in ('safe','exploratory'):
                report['input_hashes'] = hashes
                report['rules_active_sha'] = _rda_active_rules_digest(source.encode('utf-8'))
            return report

    def recheck_exploratory_discovery(self, data: ExploratoryRecheckRequest):
        with self.lock:
            if data.safety_policy_version != RDA_SAFETY_POLICY_VERSION:
                raise HTTPException(409,'RDA safety criteria changed. Analyze rules again.')
            if data.project != str(self.project_file):
                raise HTTPException(409,'The selected project changed.')
            hashes=self.unused_input_hashes()
            if set(data.input_hashes)!=set(hashes) or any(data.input_hashes[k]!=hashes[k] for k in hashes if k!='rules'):
                raise HTTPException(409,'Other saved project inputs changed. Analyze rules again.')
            active=_rda_active_rules_digest(self.locate('rules').read_bytes())
            if active!=data.rules_active_sha:
                raise HTTPException(409,'Active Rulipop instructions changed. Analyze rules again.')
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Saved inputs changed during verification.')
            return {'input_hashes':hashes,'rules_active_sha':active,'safety_policy_version':RDA_SAFETY_POLICY_VERSION,'verification':'unchanged' if hashes==data.input_hashes else 'comments'}

    def recheck_safe_discovery(self, data: SafeDiscoveryRecheckRequest):
        """Refresh retained Safe Discovery results after cosmetic Rulipop edits."""
        with self.lock:
            report = data.report.model_dump()
            if report['safety_policy_version'] != RDA_SAFETY_POLICY_VERSION:
                raise HTTPException(409,'RDA safety criteria changed. Analyze rules again.')
            if data.project != str(self.project_file):
                raise HTTPException(409,'The selected project has changed.')
            hashes = self.unused_input_hashes()
            old = report['input_hashes']
            if set(old) != set(hashes) or any(old[k] != hashes[k] for k in hashes if k != 'rules'):
                raise HTTPException(409,'Other saved project inputs changed. Analyze rules again.')
            raw = self.locate('rules').read_bytes()
            active_sha = _rda_active_rules_digest(raw)
            if hashes['rules'] == old['rules']:
                verification = 'unchanged'
            elif report['rules_active_sha'] is not None:
                if active_sha != report['rules_active_sha']:
                    raise HTTPException(409,'Active Rulipop instructions changed. Analyze rules again.')
                verification = 'comments'
            else:
                # 066DI reports have only raw hashes. The old active source is
                # unavailable; re-certify the selected additions, not the search.
                if not report['accepted_rules']:
                    raise HTTPException(409,'No retained rules to recheck. Analyze rules again.')
                source = raw.decode('utf-8-sig')
                engine, diagnostics = self._fresh_engine(source)
                if engine is None:
                    raise HTTPException(409,'Fix the saved Rulipop before rechecking.')
                entries = read_words(self.locate('corpus'),None)
                if not entries or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                    raise HTTPException(409,'Saved GOLD is not valid for rechecking.')
                if sum(len(step['rules']) for step in report['steps']) != report['accepted_rules']:
                    raise HTTPException(422,'Invalid retained sequence.')
                for step in report['steps']:
                    for rule in step['rules']:
                        if not rule or len(rule)>2000 or '#' in rule or rule.splitlines()!=[rule]:
                            raise HTTPException(422,'Invalid retained rule.')
                        validator=RLSValidator(rule, engine.compiled['grapheme_inventory'], engine.phonemes,
                                               engine.compiled['empty_symbol'])
                        if not validator.validate() or len(validator.rules)!=1 or validator.rules[0]['kind']!='MAP':
                            raise HTTPException(409,'A retained instruction is no longer a valid MAP rule.')
                try:
                    verify_safe_sequence(engine, entries, source, lambda text:compile_snapshot(engine,text), report)
                except ValueError as exc:
                    raise HTTPException(409,str(exc)) from exc
                verification = 'sequence'
            if hashes != self.unused_input_hashes():
                raise HTTPException(409,'Saved inputs changed during recheck. Recheck again.')
            return {'input_hashes':hashes,'rules_active_sha':active_sha,'safety_policy_version':RDA_SAFETY_POLICY_VERSION,'verification':verification}

    def refine_rules(self, on_progress=None, cancelled=None, search=None, on_performance=None, compatible_block=False):
        started=perf_counter()
        with self.lock:
            hashes=self.unused_input_hashes()
            rp, cp = self.locate('rules'), self.locate('corpus')
            source = rp.read_text(encoding='utf-8-sig')
            engine, diagnostics = self._fresh_engine(source)
            if engine is None:
                raise HTTPException(422, {'message':'Fix Rulipop before refinement.', 'diagnostics':diagnostics[:12]})
            entries = read_words(cp, None)
            if not entries or len(entries)>ASSISTANT_MAX_GOLD or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422, f'Refinement requires 1–{ASSISTANT_MAX_GOLD:,} entries with valid GOLD transcriptions.')
            perf={}
            phases={}
            last=['initializing',started]
            def timed_progress(phase,done=0,total=0):
                if compatible_block and phase=='completed': phase='refinement_ranked'
                if phase!=last[0]:
                    now=perf_counter()
                    phases[last[0]]=phases.get(last[0],0)+now-last[1]
                    last[:]=[phase,now]
                if on_progress:on_progress(phase,done,total)
            options = dict(search or {})
            max_replacements = options.pop("max_replacements", 200)
            report = refine(engine, entries, source, lambda text:compile_snapshot(engine,text),
                            on_progress=timed_progress, cancelled=cancelled,
                            on_performance=perf.update, eligible_only=compatible_block, **options)
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Project inputs changed during analysis. Run again.')
            report.update(rules_sha=hashes['rules'],corpus_sha=hashes['corpus'],input_hashes=hashes)
            if compatible_block:
                indices=[i for i,c in enumerate(report['candidates']) if c['safe']]
                proposals=[{k:report['candidates'][i][k] for k in ('line','original','replacement','kind')} for i in indices]
                if proposals:
                    # Internal measured proposals are not an untrusted request body. The
                    # external endpoint retains its original 2,000-item guard.
                    review=RefinementCompatibleRequest.model_construct(project=str(self.project_file),
                        input_hashes=hashes,replacements=[RefinementReplacement(**p) for p in proposals])
                    block=self.preview_refinement_compatible(review,on_progress=timed_progress,cancelled=cancelled,max_replacements=max_replacements)
                    # Stable IDs refer to the complete original search, not a filtered list.
                    block['included']=[indices[i] for i in block['included']]
                    block['excluded']=[dict(x,index=indices[x['index']]) for x in block['excluded']]
                else:
                    timed_progress('refinement_final',0,0)
                    block={'count':0,'included':[],'excluded':[]}
                block['max_replacements']=max_replacements
                report['compatible_block']=block
                timed_progress('refinement_finished',1,1)
            now=perf_counter()
            phases[last[0]]=phases.get(last[0],0)+now-last[1]
            if on_performance:on_performance(dict(perf,elapsed_seconds=round(now-started,6),phase_seconds=phases))
            return report

    def preview_refinement_batch(self, data):
        with self.lock:
            self._refinement_preview = None
            hashes = self.unused_input_hashes()
            if data.project != str(self.project_file) or data.input_hashes != hashes:
                raise HTTPException(409,'Saved inputs changed. Recheck or analyze again.')
            source = self.locate('rules').read_text(encoding='utf-8-sig')
            replacements = [r.model_dump() for r in data.replacements]
            line_map = {}
            proposed, new_lines = build_source(source,replacements,line_map=line_map)
            engine, diagnostics = self._fresh_engine(source)
            if engine is None: raise HTTPException(422,'Fix Rulipop before reviewing replacements.')
            trial = compile_snapshot(engine,proposed)
            if trial is None:
                _, details = self._fresh_engine(proposed)
                raise HTTPException(422, {'message':'The combined Rulipop does not validate.', 'diagnostics':details[:5]})
            entries = read_words(self.locate('corpus'),None)
            if not entries or len(entries)>ASSISTANT_MAX_GOLD or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422,f'Review requires 1–{ASSISTANT_MAX_GOLD:,} entries with valid GOLD transcriptions.')
            result = measure(engine,trial,entries,replacements,new_lines)
            if hashes != self.unused_input_hashes():
                raise HTTPException(409,'Saved inputs changed during verification.')
            result.update(token=uuid.uuid4().hex, proposed_source=proposed, count=len(replacements), input_hashes=hashes, line_map=line_map, replaced_lines=new_lines)
            self._refinement_preview = result
            return result

    def preview_refinement_compatible(self, data, on_progress=None, cancelled=None, max_replacements=200):
        """Greedy, deterministic block from the existing search; never writes rules."""
        with self.lock:
            self._refinement_preview = None
            hashes = self.unused_input_hashes()
            if data.project != str(self.project_file) or data.input_hashes != hashes:
                raise HTTPException(409,'Saved inputs changed. Recheck or analyze again.')
            source = self.locate('rules').read_text(encoding='utf-8-sig')
            engine, diagnostics = self._fresh_engine(source)
            if engine is None: raise HTTPException(422,'Fix Rulipop before reviewing replacements.')
            entries = read_words(self.locate('corpus'),None)
            if not entries or len(entries)>ASSISTANT_MAX_GOLD or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422,f'Review requires 1–{ASSISTANT_MAX_GOLD:,} entries with valid GOLD transcriptions.')
            proposals = [r.model_dump() for r in data.replacements]
            accepted, included, excluded = [], [], []
            accepted_lines=set()
            current, current_map = engine, {i:i for i in range(1,len(source.splitlines())+1)}
            last = None
            def progress(phase,done=0,total=0):
                if cancelled and cancelled():raise InterruptedError('Analysis cancelled.')
                if on_progress:on_progress(phase,done,total)
            from sweetg2p.refinement_batch import BlockRows
            cache = None
            for i, r in enumerate(proposals):
                progress('refinement_block',i,len(proposals))
                if max_replacements is not None and len(accepted)>=max_replacements:
                    excluded.append({'index':i,'reason':f'Block limit ({max_replacements} replacements); not tested.'});continue
                if r['line'] in accepted_lines:
                    excluded.append({'index':i,'reason':'Alternative for an already accepted original rule.'});continue
                try:
                    mapping = {}
                    candidate = accepted+[r]
                    text, replaced = build_source(source,candidate,line_map=mapping)
                    trial = compile_snapshot(engine,text)
                    if trial is None:
                        _, details = self._fresh_engine(text)
                        reason = '; '.join(f"{d.get('code','')} · line {d.get('line','?')}: {d.get('message','')}" for d in details[:3])
                        excluded.append({'index':i,'reason':'Incompatible Rulipop: '+(reason or 'Compilation failed.')});continue
                    # Check the individual step against the preceding accepted state,
                    # then the entire block against its original baseline.
                    step = dict(r,line=current_map[r['line']])
                    if cache is None:
                        cache = BlockRows(engine,entries,cancelled)
                    rows = cache.next_rows(current,trial,step['line'],replaced[r['line']])
                    step_result = measure(current,trial,entries,[step],{step['line']:replaced[r['line']]},
                                          cancelled=cancelled,rows=(cache.current,rows))
                    result = measure(engine,trial,entries,candidate,replaced,cancelled=cancelled,
                                     rows=(cache.initial,rows)) if accepted else step_result
                    if step_result['risky'] or result['risky']:
                        excluded.append({'index':i,'reason':'Measured adverse change or insufficient improvement evidence.', 'metrics':step_result['metrics'] if step_result['risky'] else result['metrics']});continue
                except (ValueError,KeyError) as exc:
                    excluded.append({'index':i,'reason':str(exc)});continue
                cache.current = rows
                accepted.append(r);accepted_lines.add(r['line']);included.append(i);current=trial;current_map=mapping
                last=(result,text,mapping,replaced)
            progress('refinement_final',0,0)
            if last is not None:
                result,text,mapping,replaced=last
                # Independent final complete GOLD audit of the exact returned source.
                final_trial=compile_snapshot(engine,text)
                if final_trial is None:raise HTTPException(422,'Final compatible Rulipop does not compile.')
                final_result=measure(engine,final_trial,entries,accepted,replaced,cancelled=cancelled)
                if final_result['risky'] or final_result!=result:raise HTTPException(422,'Final block verification disagrees with the cumulative measurements.')
                last=(final_result,text,mapping,replaced)
            if hashes != self.unused_input_hashes():
                raise HTTPException(409,'Saved inputs changed during verification.')
            if last is None:return {'count':0,'included':included,'excluded':excluded}
            result,text,mapping,replaced=last
            if len(text)>2_000_000 or len(text.encode('utf-8'))>2_500_000:
                raise HTTPException(422,'Proposed Rulipop exceeds the editor file size limit. Reduce the replacement budget.')
            result.update(token=uuid.uuid4().hex, proposed_source=text, count=len(accepted), input_hashes=hashes,
                          line_map=mapping,replaced_lines=replaced,included=included,excluded=excluded)
            self._refinement_preview=result
            return result

    def refinement_batch_action(self,data,apply=False):
        if apply:raise HTTPException(405,'RRA is read-only. Copy the reviewed Rulipop and edit it manually.')
        with self.lock:
            preview=self._refinement_preview
            if data.project!=str(self.project_file) or not preview or data.token!=preview['token'] or preview['input_hashes']!=self.unused_input_hashes():
                raise HTTPException(409,'Verified review expired or saved inputs changed. Verify the selection again.')
            if preview['risky'] and not data.allow_risk:
                raise HTTPException(422,'Acknowledge the measured risks before proceeding.')
            return {'proposed_source':preview['proposed_source']}

    def maintain_rules(self, on_progress=None, cancelled=None, search=None):
        from sweetg2p.maintenance import analyze
        with self.lock:
            hashes=self.unused_input_hashes()
            options=MaintenanceRequest(**(search or {})).model_dump()
            previous=options.pop('safe_job',None)
            if options.get('explore'):
                if not previous or self._maintenance_safe != (previous,hashes,options['max_candidates']):
                    raise HTTPException(409,'Run safe Conflict Resolution on the current saved inputs first.')
            source=self.locate('rules').read_text(encoding='utf-8-sig')
            engine, diagnostics=self._fresh_engine(source)
            if engine is None:
                raise HTTPException(422,{'message':'Fix Rulipop before rule set maintenance.','diagnostics':diagnostics[:12]})
            entries=read_words(self.locate('corpus'),None)
            if not entries or len(entries)>ASSISTANT_MAX_GOLD or any(not g or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422,f'Rule set maintenance requires 1–{ASSISTANT_MAX_GOLD:,} entries with valid GOLD transcriptions.')
            report=analyze(engine,entries,source,on_progress=on_progress,cancelled=cancelled,**options)
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Project inputs changed during analysis. Analyze again.')
            if report.get('can_explore'):
                token=uuid.uuid4().hex
                self._maintenance_safe=(token,hashes,options['max_candidates'])
                report['safe_job']=token
            return dict(report,input_hashes=hashes,project=str(self.project_file),settings=options)

    def unused_input_hashes(self):
        with self.lock:
            return {key:digest(self.locate(key).read_bytes()) for key in
                    ('rules','corpus','graphemes','phonemes','exceptions','g2p_cfg')} | {'project_cfg':digest(self.project_file.read_bytes())}

    def unused_rules(self, on_progress=None, cancelled=None, search=None):
        with self.lock:
            hashes=self.unused_input_hashes()
            source=self.locate('rules').read_text(encoding='utf-8-sig')
            engine, diagnostics=self._fresh_engine(source)
            if engine is None:
                raise HTTPException(422, {'message':'Fix Rulipop before unused rule analysis.', 'diagnostics':diagnostics[:12]})
            entries=read_words(self.locate('corpus'),None)
            if not entries or len(entries)>4000 or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422,'Unused rule analysis requires 1–4000 entries with valid GOLD transcriptions.')
            report=analyze_unused(engine,entries,source,lambda text:self._fresh_engine(text)[0],
                                 on_progress=on_progress,cancelled=cancelled,**(search or {}))
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Project inputs changed during analysis. Run again.')
            report['input_hashes']=hashes
            return report

    def rule_redundancy(self, on_progress=None, cancelled=None, search=None):
        with self.lock:
            hashes=self.unused_input_hashes()
            source=self.locate('rules').read_text(encoding='utf-8-sig')
            engine, diagnostics=self._fresh_engine(source)
            if engine is None:
                raise HTTPException(422, {'message':'Fix Rulipop before rule redundancy analysis.', 'diagnostics':diagnostics[:12]})
            entries=read_words(self.locate('corpus'),None)
            if not entries or len(entries)>4000 or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422,'Rule redundancy analysis requires 1–4000 entries with valid GOLD transcriptions.')
            report=analyze_unused(engine,entries,source,lambda text:self._fresh_engine(text)[0],
                                 on_progress=on_progress,cancelled=cancelled,applied_only=True,**({"max_trials":100}|(search or {})))
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Project inputs changed during analysis. Run again.')
            report['input_hashes']=hashes
            return report

    def lexical_exception_analysis(self, on_progress=None, cancelled=None):
        with self.lock:
            hashes=self.unused_input_hashes()
            engine, diagnostics=self._fresh_engine(self.locate('rules').read_text(encoding='utf-8-sig'))
            if engine is None:
                raise HTTPException(422, {'message':'Fix Rulipop or existing lexical exceptions before analysis.', 'diagnostics':diagnostics[:12]})
            entries=read_words(self.locate('corpus'),None)
            if not entries or len(entries)>4000:
                raise HTTPException(422,'Lexical exception analysis requires 1–4000 corpus entries.')
            original=self.locate('exceptions').read_text(encoding='utf-8-sig')
            def make_trial(additions):
                # Validate actual TSV syntax with the production lexicon loader.
                with tempfile.TemporaryDirectory() as td:
                    path=Path(td)/'trial.lst'
                    path.write_text(original.rstrip()+'\n'+'\n'.join(w+'\t'+' '.join(g) for w,g in additions.items())+'\n',encoding='utf-8')
                    lex, lines, errors=load_lexicon(path,engine.alphabet,engine.phonemes,engine.compiled['empty_symbol'])
                    if any(d['severity']=='ERROR' for d in errors):
                        raise ValueError('Proposed lexical exceptions failed validation.')
                    return RuleEngine(engine.compiled,lex,lines)
            report=analyze_lexical_exceptions(engine,entries,make_trial,on_progress=on_progress,cancelled=cancelled)
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Project inputs changed during analysis. Run again.')
            report['input_hashes']=hashes
            return report

    def conflict_resolution(self, on_progress=None, cancelled=None, search=None):
        with self.lock:
            hashes=self.unused_input_hashes()
            source=self.locate('rules').read_text(encoding='utf-8-sig')
            engine, diagnostics=self._fresh_engine(source)
            if engine is None:
                raise HTTPException(422, {'message':'Fix Rulipop before conflict resolution.', 'diagnostics':diagnostics[:12]})
            entries=read_words(self.locate('corpus'),None)
            if not entries or len(entries)>4000 or any(g is None or any(t not in engine.phonemes for t in g) for _,g,_ in entries):
                raise HTTPException(422,'Conflict resolution requires 1–4000 entries with valid GOLD transcriptions.')
            report=resolve_conflicts(engine,entries,source,lambda text:self._fresh_engine(text)[0],
                                 on_progress=on_progress,cancelled=cancelled,**(search or {}))
            if hashes!=self.unused_input_hashes():
                raise HTTPException(409,'Project inputs changed during analysis. Run again.')
            report['input_hashes']=hashes
            return report

    def _rule_evidence_key(self):
        # Raw hashes, not semantic hashes: even comments can shift source line
        # numbers. All dependencies and the partition identity are included.
        paths = self.paths()
        inputs = tuple((key, digest(paths[key].read_bytes()) if paths[key].is_file() else 'MISSING')
                       for key in self._view_inputs['evaluation'] if key in paths)
        # The most recent live evaluation may not have fit the disk snapshot.
        # A new evaluation explicitly invalidates the cache in remember_view.
        if self._evaluation_entry is not None:
            revision = ('live', id(self._evaluation_entry))
        else:
            path = self._view_file()
            try:
                stat = path.stat()
                revision = ('disk', stat.st_dev, stat.st_ino, stat.st_size,
                            stat.st_mtime_ns, stat.st_ctime_ns)
            except FileNotFoundError:
                revision = ('no-evaluation',)
        return inputs, partitions.identity(self), revision

    @staticmethod
    def _deferred_rule_evidence():
        # Example Requests no longer renders rule evidence. Retain its legacy
        # payload for smaller projects without duplicating huge reports into
        # workspace_views.json. The actual evidence is always in Rule Evaluation.
        return {'available': False, 'deferred': True,
                'reason': 'Rule evidence is available in Rule Evaluation, not embedded in large Example Requests reports.'}

    def rule_evidence(self, *, page=None, status='all', search='', for_collection=False):
        """Classify exact spelling candidates; use only current measured traces.

        Keep one complete, sample-bounded report in memory. Interactive page
        and search queries reuse it; no retranscription, writes or truncated
        global totals. Legacy callers may still request the full report.
        """
        with self.lock:
            key = self._rule_evidence_key()
            cached = self._rule_evidence_cache
            if cached is not None and cached[0] == key:
                _, revision, report = cached
            else:
                # Never keep evidence of an older revision while rebuilding.
                self._rule_evidence_cache = None
                content = self.locate('rules').read_text(encoding='utf-8-sig')
                try:
                    engine, diagnostics = self._fresh_engine(content)
                except (ValueError, ConfigurationError, OSError, UnicodeError) as exc:
                    return {'available': False, 'reason': 'Cannot inspect Rulipop rules: '+str(exc)}
                if engine is None:
                    return {'available': False, 'reason': 'Fix Rulipop errors to inspect rule evidence.',
                            'diagnostics': diagnostics[:20]}
                if for_collection and len(engine.rules) > 2000:
                    return self._deferred_rule_evidence()
                corpus, _ = read_corpus(self.locate('corpus'))
                entry = self._evaluation_entry
                if entry is None:
                    entry = self._read_view_file().get('views', {}).get('evaluation')
                if isinstance(entry, dict) and entry.get('partition_id') != partitions.identity(self):
                    entry = None
                fresh = isinstance(entry, dict) and not self._view_is_outdated('evaluation',entry)
                report = describe_rule_evidence(engine, corpus, {
                    'fresh': fresh,
                    'payload': entry.get('payload') if isinstance(entry, dict) else None,
                    'allow_legacy_lines': (fresh and entry.get('semantic_version')!=2),
                }, source_lines=content.splitlines())
                if self._rule_evidence_key() != key:
                    raise HTTPException(409, 'Saved inputs changed while loading rule evidence. Refresh the evidence.')
                revision = uuid.uuid4().hex
                self._rule_evidence_cache = key, revision, report
            if for_collection and len(report.get('rules', ())) > 2000:
                return self._deferred_rule_evidence()
            if page is not None:
                response = evidence_page(report, page, status, search)
                return {**response, 'revision': revision}
            return report

    def train_em(self, on_progress: Callable[[str], None] | None = None):
        """Stage 002 is independent from rule validation and rule-only transcription."""
        with self.lock:
            started=perf_counter()
            self._ensure_corpus_valid()
            partitions.approve_train(self)
            if on_progress is None:
                self._run_stage('002_EM_Algorithm', 'EM_Trainer.py', 900)
            else:
                self._run_em_stage_streaming(on_progress, timeout=900)
            settings, _ = load_project(self.project_file)
            folder = project_path(self.base, settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')
            meta_path = folder / 'training_config.json'
            model_path = folder / 'learned_mappings.csv'
            if not meta_path.is_file() or not model_path.is_file():
                raise HTTPException(500, 'EM reported completion but the learned model is missing.')
            metadata = json.loads(meta_path.read_text(encoding='utf-8'))
            self._capture_em_semantic_provenance()
            elapsed=round(perf_counter()-started,3)
            metadata['elapsed_seconds']=elapsed
            # Stage 002 rewrites training_config.json on each official training,
            # so a previous duration cannot be attached to a new CLI model.
            # Timing persistence is best effort, not a condition for a valid model.
            try:
                if not meta_path.is_symlink():
                    fd,tmp=tempfile.mkstemp(prefix='.training-time-',dir=str(folder))
                    try:
                        with os.fdopen(fd,'w',encoding='utf-8') as stream:
                            json.dump(metadata,stream,ensure_ascii=False,indent=2)
                            stream.write('\n')
                        os.replace(tmp,meta_path)
                    finally:
                        if os.path.exists(tmp):os.unlink(tmp)
            except OSError:
                pass
            return {'ok': True, 'elapsed_seconds':elapsed, 'word_count': metadata.get('word_count', 0),
                    'candidates': metadata.get('candidate_count', 0),
                    'iterations': metadata.get('num_iterations', 0),
                    'computation': metadata.get('computation'),
                    'corpus_sha256': metadata.get('corpus_sha256'),
                    'report': 'reports/em/index.html',
                    'message': 'EM training complete. Learned mappings are ready to review; no Rulipop rules were changed.'}

    # Last successful views are project data, not browser caches. Store snapshots
    # separately from the scientific reports so older engines remain untouched.
    _view_inputs = {
        'evaluation': ('rules', 'corpus', 'graphemes', 'phonemes', 'exceptions', 'project_cfg', 'g2p_cfg'),
        'requests': ('corpus', 'graphemes', 'phonemes', 'corpus_cfg'),
        'validation': ('corpus', 'graphemes', 'phonemes', 'corpus_cfg'),
    }

    def _em_semantic_file(self) -> Path:
        return self.base / 'results' / 'sweetg2p' / 'em_semantic_provenance.json'

    def _em_semantic_signature(self) -> dict:
        paths=self.paths()
        return {'corpus': _semantic_input_digest('corpus',paths['corpus'].read_bytes()),
                'em_cfg': _semantic_input_digest('em_cfg',paths['em_cfg'].read_bytes())}

    def _em_metadata(self) -> dict | None:
        settings,_=load_project(self.project_file)
        folder=project_path(self.base,settings['EM_RESULTS_DIR'],'EM_RESULTS_DIR')
        meta=folder/'training_config.json'
        model=folder/'learned_mappings.csv'
        if not meta.is_file() or not model.is_file():return None
        try:
            data=json.loads(meta.read_text(encoding='utf-8'))
            return data if isinstance(data,dict) else None
        except (ValueError,UnicodeError,OSError):return None

    def _em_raw_is_current(self, meta: dict) -> bool:
        settings,_=load_project(self.project_file)
        return (meta.get('corpus_sha256') == digest(self.locate('corpus').read_bytes())
                and meta.get('em_config_sha256') == digest(self.locate('em_cfg').read_bytes())
                and meta.get('empty_symbol','∅') == settings['EMPTY_SYMBOL'])

    def _capture_em_semantic_provenance(self) -> None:
        """Protect legacy EM metadata without changing its training hashes."""
        meta=self._em_metadata()
        if not meta or not self._em_raw_is_current(meta):return
        path=self._em_semantic_file()
        if path.is_symlink():return
        signature={'schema':1,'training_sha':meta['corpus_sha256'],
                   'em_training_sha':meta['em_config_sha256'],
                   'semantic':self._em_semantic_signature()}
        path.parent.mkdir(parents=True,exist_ok=True)
        raw=(json.dumps(signature,ensure_ascii=False,sort_keys=True)+'\n').encode('utf-8')
        fd,tmp=tempfile.mkstemp(prefix='.em-provenance-',dir=str(path.parent))
        try:
            with os.fdopen(fd,'wb') as stream:stream.write(raw)
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

    def _em_is_current(self, meta: dict) -> bool:
        if self._em_raw_is_current(meta):return True
        path=self._em_semantic_file()
        try:
            if not path.is_file() or path.is_symlink() or path.stat().st_size>5000:
                return False
            saved=json.loads(path.read_text(encoding='utf-8'))
            settings,_=load_project(self.project_file)
            return (saved.get('schema')==1
                    and saved.get('training_sha')==meta.get('corpus_sha256')
                    and saved.get('em_training_sha')==meta.get('em_config_sha256')
                    and meta.get('empty_symbol','∅')==settings['EMPTY_SYMBOL']
                    and saved.get('semantic')==self._em_semantic_signature())
        except (ValueError,OSError,UnicodeError,KeyError):return False

    def _view_file(self) -> Path:
        return self.base / 'results' / 'sweetg2p' / 'workspace_views.json'

    def _view_hashes(self, kind: str) -> dict[str, str]:
        paths = self.paths()
        return {key: _semantic_input_digest(key, paths[key].read_bytes()) if paths[key].is_file() else 'MISSING'
                for key in self._view_inputs[kind] if key in paths}

    def _legacy_view_hashes(self, kind: str) -> dict[str, str]:
        paths=self.paths()
        # Legacy snapshots stored raw byte hashes and included old dependencies.
        old = {
            'evaluation': self._view_inputs['evaluation'],
            'requests': ('corpus','graphemes','phonemes','corpus_cfg','project_cfg','rules','exceptions','g2p_cfg'),
            'validation': ('corpus','graphemes','phonemes','corpus_cfg','project_cfg'),
        }[kind]
        return {key: digest(paths[key].read_bytes()) if paths[key].is_file() else 'MISSING'
                for key in old if key in paths}

    def _migrate_legacy_views(self) -> None:
        """Upgrade exact-match legacy snapshots before editing; no false freshness."""
        data=self._read_view_file()
        changed=False
        for kind,entry in data.get('views',{}).items():
            if kind not in self._view_inputs or not isinstance(entry,dict) or entry.get('semantic_version')==2:
                continue
            if entry.get('hashes') == self._legacy_view_hashes(kind):
                # Preserve ordinal identity across later comment/blank-line edits.
                if kind=='evaluation' and entry.get('payload',{}).get('valid') and 'rule_lines' not in entry['payload']:
                    engine,_=self._fresh_engine(self.locate('rules').read_text(encoding='utf-8-sig'))
                    if engine is not None:
                        entry['payload']['rule_lines']=[r['line'] for r in engine.rules]
                entry['hashes']=self._view_hashes(kind)
                entry['semantic_version']=2
                changed=True
        if changed:self._write_view_file(data)

    def _view_is_outdated(self, kind: str, entry: dict) -> bool:
        if entry.get('semantic_version')==2:
            return entry.get('hashes') != self._view_hashes(kind)
        # Old snapshots can be trusted only if ALL of their original raw hashes match.
        return entry.get('hashes') != self._legacy_view_hashes(kind)

    def _read_view_file(self) -> dict:
        path = self._view_file()
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 32_000_000:
            return {}
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) and data.get('schema') == 1 else {}
        except (ValueError, OSError, UnicodeError):
            return {}

    def _write_view_file(self, data: dict) -> None:
        path = self._view_file()
        if path.is_symlink():
            raise HTTPException(409, 'Workspace views path must not be a symbolic link.')
        raw = (json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
        if len(raw) > 32_000_000:
            raise HTTPException(413, 'Workspace view snapshot exceeds 32 MB.')
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix='.workspace-views-', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _remember_view_best_effort(self, kind: str, payload: dict) -> None:
        try:
            self.remember_view(kind, payload)
        except (OSError, HTTPException, ValueError, TypeError) as exc:
            # The ability to evaluate is more important than restoring a view.
            print('SweetG2P workspace snapshot not saved:', exc, file=sys.stderr)

    def remember_view(self, kind: str, payload: dict) -> None:
        if kind not in self._view_inputs:
            raise ValueError('Unknown workspace view.')
        with self.lock:
            data = self._read_view_file()
            data.setdefault('schema', 1)
            data.setdefault('views', {})[kind] = {
                'payload': payload, 'hashes': self._view_hashes(kind), 'semantic_version': 2,
                'partition_id': partitions.identity(self),
                'saved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            }
            if kind == 'evaluation':
                # The live session retains exact trace evidence even when the
                # 32 MB on-disk view budget prevents restoring it on restart.
                self._evaluation_entry = data['views'][kind]
                self._rule_evidence_cache = None
            self._write_view_file(data)

    def remember_ui(self, tab: str, file_key: str, editor_positions: dict | None = None, editor_zoom: int | None = None) -> None:
        if tab not in ('words','requests','mappings','evaluation','diagnostics','progress'):
            raise HTTPException(422, 'Invalid tab.')
        if file_key not in (*FILE_KEYS, 'project_cfg'):
            raise HTTPException(422, 'Invalid project file.')
        with self.lock:
            data = self._read_view_file()
            data.setdefault('schema', 1)
            ui=data.get('ui') if isinstance(data.get('ui'), dict) else {}
            ui.update({'tab': tab, 'file': file_key})
            if editor_zoom is not None:
                if type(editor_zoom) is not int or not (80 <= editor_zoom <= 200) or editor_zoom % 10:
                    raise HTTPException(422, 'Editor zoom must be 80–200%, in 10% steps.')
                ui['editor_zoom'] = editor_zoom
            if editor_positions is not None:
                allowed=set(FILE_KEYS) - set(CONFIG_KEYS)
                if len(editor_positions)>len(allowed):
                    raise HTTPException(422, 'Too many editor positions.')
                positions={}
                for key, position in editor_positions.items():
                    if key not in allowed or not isinstance(position, dict) or set(position)!={'start','end','top','left'}:
                        raise HTTPException(422, 'Invalid editor position.')
                    if any(type(v) is not int or v<0 or v>10_000_000 for v in position.values()):
                        raise HTTPException(422, 'Invalid editor position value.')
                    if position['end']<position['start']:
                        raise HTTPException(422, 'Invalid editor selection range.')
                    positions[key]=position.copy()
                ui['editor_positions']=positions
            data['ui']=ui
            self._write_view_file(data)

    def _legacy_evaluation(self) -> dict | None:
        """Read previous rule-engine artifacts without running evaluation again.

        Older workspaces have reports but no GUI snapshots. Reconstructed metrics
        intentionally stay OUTDATED, because full input provenance may be absent.
        """
        folder = self.base / 'results' / 'g2p' / 'rule_engine'
        summary, words = folder / 'summary.json', folder / 'word_results.csv'
        if not (summary.is_file() and words.is_file()):
            return None
        try:
            if words.stat().st_size > 15_000_000 or summary.stat().st_size > 100_000:
                return None
            summary_data = json.loads(summary.read_text(encoding='utf-8'))
            if not summary_data.get('valid'):
                return None
            parsed = []
            with words.open(encoding='utf-8-sig', newline='') as stream:
                for index, row in enumerate(csv.DictReader(stream)):
                    if index >= 50_000:
                        return None
                    edits = row.get('edit_distance', '')
                    item = {
                        'word': row['word'], 'source': row.get('source', 'rules'),
                        'status': row.get('status', 'UNCOVERED'),
                        'reference': row.get('reference', '').split() or None,
                        'phonemes': row.get('predicted', '').split(),
                        'edits': int(edits) if edits.strip() else None,
                        'diagnostics': [], 'trace': [],
                    }
                    parsed.append(item)
            decorate(parsed)
            metrics = metrics_for(parsed)
            return {'valid': True, 'stage': 'restored-report', 'metrics': metrics,
                    'rows': parsed, 'diagnostics': [], 'history': self.history(),
                    'message': 'Historical evaluation recovered from saved report. Evaluate Rules to refresh detailed traces and partial reach.'}
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, csv.Error):
            return None

    def _legacy_requests(self) -> dict | None:
        """Restore historical coverage tables, never generate a new request."""
        try:
            settings, _ = load_project(self.project_file)
            folder = project_path(self.base, settings['CORPUS_RESULTS_DIR'], 'CORPUS_RESULTS_DIR')
            summary = folder / 'summary.txt'
            if not summary.is_file():
                return None
            def read_table(filename):
                path = folder / filename
                if not path.is_file() or path.stat().st_size > 4_000_000:
                    return []
                with path.open(encoding='utf-8-sig', newline='') as stream:
                    return list(csv.DictReader(stream, delimiter='\t'))
            inventory = [r for r in read_table('inventory_coverage.tsv') if int(r.get('missing') or 0) > 0]
            targeted = read_table('targeted_coverage.tsv')
            return {'ok': True, 'summary': summary.read_text(encoding='utf-8'),
                    'inventory_missing': inventory,
                    'targeted_missing': [r for r in targeted if int(r.get('missing') or 0) > 0],
                    'targeted_total': len(targeted),
                    'message': 'Historical coverage analysis; refresh with Request Examples.'}
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, csv.Error):
            return None

    def restored_views(self) -> dict:
        with self.lock:
            data = self._read_view_file()
            result = {'ui': data.get('ui', {}), 'views': {}}
            partition_id = partitions.identity(self)
            for kind in self._view_inputs:
                entry = data.get('views', {}).get(kind)
                # Prefer the latest live trace-bearing evaluation. The on-disk
                # view may be older if the latest snapshot exceeded its limit.
                if kind == 'evaluation' and self._evaluation_entry is not None:
                    entry = self._evaluation_entry
                if not isinstance(entry, dict) or not isinstance(entry.get('payload'), dict):
                    continue
                if entry.get('partition_id') != partition_id:
                    continue
                result['views'][kind] = {
                    'payload': evaluation_per_snapshot(entry['payload']) if kind == 'evaluation' else entry['payload'],
                    'outdated': self._view_is_outdated(kind,entry),
                    'saved_at': entry.get('saved_at'),
                }
            if not partition_id and 'evaluation' not in result['views']:
                historic = self._legacy_evaluation()
                if historic:
                    result['views']['evaluation'] = {
                        'payload': historic, 'outdated': True, 'saved_at': None,
                    }
            if not partition_id and 'requests' not in result['views']:
                historic = self._legacy_requests()
                if historic:
                    result['views']['requests'] = {
                        'payload': historic, 'outdated': True, 'saved_at': None,
                    }
            return result

    def restored_em_progress(self) -> dict | None:
        # This is display-only: the model's real availability/staleness is still
        # verified independently by GET /api/mappings.
        try:
            settings, _ = load_project(self.project_file)
            folder = project_path(self.base, settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')
            meta_path, model = folder / 'training_config.json', folder / 'learned_mappings.csv'
            if not meta_path.is_file() or not model.is_file():
                return None
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            n = int(meta.get('num_iterations', 0))
            last = None
            history = folder / 'diagnosticos' / 'historial_iteraciones.csv'
            if history.is_file():
                with history.open(encoding='utf-8-sig', newline='') as stream:
                    for line in csv.DictReader(stream):
                        last = line
            return {'status': 'completed', 'job_id': 'restored-model',
                    'iteration': n, 'total_iterations': n, 'progress_percent': 100,
                    'sum_log_z': float(last['suma_log_Z']) if last else None,
                    'max_delta_p': float(last['cambio_maximo_probabilidades']) if last else None,
                    'workers': (meta.get('computation') or {}).get('workers'),
                    'elapsed_seconds':meta.get('elapsed_seconds'),
                    'message': 'Stored EM training results restored. Check mappings for model freshness.'}
        except (OSError, ValueError, KeyError, TypeError, UnicodeError):
            return None

    def history(self):
        path = self.base / 'results' / 'sweetg2p' / 'history.json'
        try:
            rows = json.loads(path.read_text(encoding='utf-8'))[-80:] if path.is_file() else []
        except (OSError, ValueError):
            return []
        Workspace._recover_history_per(self, rows)
        return [row for row in rows if row.get('partition_id') == partitions.identity(self)]

    @staticmethod
    def _recover_history_per(workspace, rows):
        # Recover the last saved evaluation only when its semantic provenance
        # identifies a matching revision. Older aggregate counts cannot imply PER.
        changed = False
        try:
            entry = workspace._read_view_file().get('views', {}).get('evaluation', {})
            hashes = entry.get('hashes', {})
            if entry.get('semantic_version') != 2 or not all(isinstance(hashes.get(k), str) for k in ('rules','corpus','exceptions')):
                return False
            key = ':'.join(hashes[k] for k in ('rules','corpus','exceptions'))
            payload = evaluation_per_snapshot(entry.get('payload', {}))
            if not payload.get('valid'):
                return False
            summary = payload.get('metrics') or {}
            fields = Workspace._history_per_fields(summary)
            for row in rows:
                if (row.get('input_key') == key and 'per_on_completed' not in row and
                        Workspace._history_matches_metrics(row, summary)):
                    additions = {k:v for k,v in fields.items() if k not in row}
                    row.update(additions)
                    changed = changed or bool(additions)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass
        return changed

    def _fresh_engine(self, content):
        settings, paths = load_project(self.project_file)
        base = resolve_base(self.project_file, settings['PROJECT_BASE_DIR'])
        lexfile = project_path(base, settings['LEXICAL_EXCEPTIONS_FILE'], 'LEXICAL_EXCEPTIONS_FILE')
        graphemes = read_inventory(paths['GRAPHEMES_FILE'], 'Graphemes.grp', single_character=True)
        phonemes = read_inventory(paths['PHONEMES_FILE'], 'Phonemes.phn')
        validator = RLSValidator(content, graphemes, phonemes, settings['EMPTY_SYMBOL'])
        is_valid = validator.validate()
        if not is_valid:
            return None, [{**vars(d), 'file': paths['G2P_RULES_FILE'].name} for d in validator.diagnostics]
        lexicon, lex_lines, lex_errors = load_lexicon(lexfile, graphemes, phonemes, settings['EMPTY_SYMBOL'])
        if any(d['severity'] == 'ERROR' for d in lex_errors):
            return None, lex_errors
        compiled = {'categories': validator.categories, 'rules': validator.rules,
                    'grapheme_inventory': graphemes, 'phoneme_inventory': phonemes,
                    'empty_symbol': settings['EMPTY_SYMBOL']}
        return RuleEngine(compiled, lexicon, lex_lines), []

    def validate_rule_for_clipboard(self, instruction: str):
        """Check a proposed Rulipop instruction without saving or running GOLD evaluation.

        This endpoint supports the single EM mapping proposal's Copy Rule action.
        The explicit Preview impact action remains the only way to simulate
        word-level changes; merely copying cannot invalidate any result.
        """
        if not instruction or '\n' in instruction or '\r' in instruction or '#' in instruction:
            return {'valid': False, 'message': 'Enter one complete Rulipop instruction without comments.'}
        current = self.locate('rules').read_text(encoding='utf-8-sig')
        if _canonical_rlp_instruction(instruction) in _existing_rlp_instructions(current):
            return {'valid': False, 'message': 'This instruction is already in your Rulipop file.'}
        engine, diagnostics = self._fresh_engine(current.rstrip() + '\n' + instruction + '\n')
        if engine is None:
            return {'valid': False, 'message': 'The instruction does not validate.',
                    'diagnostics': diagnostics}
        return {'valid': True, 'message': 'Rulipop syntax and inventories validated. No files changed.'}

    def preview_rule(self, instruction: str):
        if '\n' in instruction or '\r' in instruction or '#' in instruction:
            raise HTTPException(422, 'Enter one complete Rulipop instruction without comments.')
        original = self.locate('rules').read_text(encoding='utf-8-sig')
        baseline, errors = self._fresh_engine(original)
        if baseline is None:
            return {'valid': False, 'diagnostics': errors, 'message': 'Current rules are invalid.'}
        trial, errors = self._fresh_engine(original.rstrip() + '\n' + instruction + '\n')
        if trial is None:
            return {'valid': False, 'diagnostics': errors, 'message': 'Proposed instruction is invalid.'}
        entries = read_words(self.locate('corpus'), None)
        improved, worsened, examples = 0, 0, []
        before_counts = {'correct': 0, 'incorrect': 0, 'uncovered': 0, 'conflicts': 0, 'complete': 0}
        after_counts = dict.fromkeys(before_counts, 0)
        new_incorrect = 0
        new_incorrect_examples = []
        char_gain, char_loss, words_with_more_reach = 0, 0, 0
        local_gain, local_loss = 0, 0
        for word, gold, line in entries:
            first = baseline.transcribe(word)
            second = trial.transcribe(word)
            old_correct = first['status'] == 'OK' and gold is not None and first['phonemes'] == gold
            new_correct = second['status'] == 'OK' and gold is not None and second['phonemes'] == gold
            def category(result, correct):
                if result['status'] == 'OK':
                    return 'correct' if correct else 'incorrect'
                return 'conflicts' if result['status'] == 'CONFLICT' else 'uncovered'
            old_category = category(first, old_correct)
            new_category = category(second, new_correct)
            before_counts[old_category] += 1
            after_counts[new_category] += 1
            before_counts['complete'] += int(first['status'] == 'OK')
            after_counts['complete'] += int(second['status'] == 'OK')
            if new_category == 'incorrect' and old_category in ('uncovered', 'conflicts'):
                new_incorrect += 1
                new_incorrect_examples.append(word)
            old_prefix = reachable_prefix_length(baseline, word, first['status'] == 'OK')
            new_prefix = reachable_prefix_length(trial, word, second['status'] == 'OK')
            before_local = locally_matched_characters(baseline, word, first['status'] == 'OK')
            after_local = locally_matched_characters(trial, word, second['status'] == 'OK')
            local_gain += max(0, after_local-before_local)
            local_loss += max(0, before_local-after_local)
            char_gain += max(0, new_prefix-old_prefix)
            char_loss += max(0, old_prefix-new_prefix)
            words_with_more_reach += int(new_prefix > old_prefix)
            if new_correct and not old_correct:
                improved += 1
            if old_correct and not new_correct:
                worsened += 1
            if ((first['status'], first['phonemes']) != (second['status'], second['phonemes'])
                    or old_prefix != new_prefix or before_local != after_local):
                kind = ('regression' if old_correct and not new_correct else
                        'new_incorrect' if new_category == 'incorrect' and old_category in ('uncovered', 'conflicts') else
                        'improved' if new_correct and not old_correct else 'other')
                examples.append({'word': word,
                                 'before': ' '.join(first['phonemes']) if first['status'] == 'OK' else first['status'],
                                 'after': ' '.join(second['phonemes']) if second['status'] == 'OK' else second['status'],
                                 'gold': ' '.join(gold or []), 'old_correct': old_correct,
                                 'new_correct': new_correct, 'old_prefix': old_prefix,
                                 'new_prefix': new_prefix, 'old_local': before_local,
                                 'new_local': after_local, 'word_length': len(word), 'kind': kind})
        examples.sort(key=lambda row: ({'regression': 0, 'new_incorrect': 1, 'improved': 2, 'other': 3}[row['kind']], row['word']))
        return {'valid': True, 'impact_schema_version': 2, 'gold_words': len(entries),
                'improved': improved, 'worsened': worsened,
                'before': before_counts, 'after': after_counts,
                'new_incorrect': new_incorrect,
                'new_incorrect_words': new_incorrect_examples[:20],
                'partial_char_gain': char_gain, 'partial_char_loss': char_loss,
                'words_with_more_reach': words_with_more_reach,
                'potential_match_gain': local_gain, 'potential_match_loss': local_loss,
                'examples': examples[:30],
                'message': 'Full GOLD simulation only. No files changed. Partial reach is not accuracy.'}

    def exception_gold(self, word):
        entries = read_words(self.locate('corpus'), None)
        matches = [(w, gold, line) for w, gold, line in entries if w == word]
        if len(matches) != 1 or not matches[0][1]:
            raise HTTPException(422, 'An unambiguous GOLD transcription is required in the corpus.')
        gold = matches[0][1]
        phonemes = read_inventory(self.locate('phonemes'), 'Phonemes.phn')
        if any(p not in set(phonemes) for p in gold):
            raise HTTPException(422, 'GOLD transcription has tokens outside Phonemes.phn.')
        return {'word': word, 'gold': ' '.join(gold), 'line': matches[0][2],
                'entry': word + '\t' + ' '.join(gold)}


def _fresh_untitled_project(storage_root: Path) -> Path:
    """Create an initially blank workspace inside a *temporary session directory*.

    The caller owns the TemporaryDirectory lifetime. Nothing is created in
    ~/SweetG2P_Projects unless the user explicitly saves a project there.
    """
    root = Path(storage_root)
    root.mkdir(parents=True, exist_ok=True)
    # A packaged blank project, independent of writable user projects.
    destination = root / 'Untitled'
    shutil.copytree(PACKAGE_ROOT / 'template', destination, copy_function=shutil.copyfile)
    return destination / 'project' / 'Project.cfg'



def _mapping_matches_query(row: dict[str, str], search: str, scope: str) -> bool:
    """Filter learned EM mappings, not the GOLD corpus or Rulipop rules.

    Grapheme/output are exact correspondences (one token or multicharacter
    mapping), while evidence searches words by substring, ignoring the numeric
    expected counts attached to each word in the training report.
    """
    query = unicodedata.normalize('NFC', search.strip()).casefold()
    if not query:
        return True
    left = unicodedata.normalize('NFC', row.get('entrada', '')).casefold()
    right = unicodedata.normalize('NFC', row.get('salida', '')).casefold()
    evidence = row.get('ejemplos_y_conteos', '') or ''
    if scope == 'either':
        return left == query or right == query
    if scope == 'grapheme':
        return left == query
    if scope == 'output':
        return right == query
    if scope == 'evidence':
        # EM stores evidence as "word (weight); otherword (weight)".
        # Search the word only: searching "0.001" must not match weights.
        words = (part.strip().rsplit(' (', 1)[0] for part in evidence.split(';') if part.strip())
        return any(query in unicodedata.normalize('NFC', word).casefold() for word in words)
    # Backward compatible API default for existing callers without scope.
    return query in (left + ' ' + right + ' ' + unicodedata.normalize('NFC', evidence).casefold())


def create_app(project_file: Path | str | None = None):
    temporary_session = (tempfile.TemporaryDirectory(prefix='sweetg2p-session-')
                         if project_file is None else None)
    selected = (Path(project_file) if project_file is not None
                else _fresh_untitled_project(Path(temporary_session.name)))
    workspace = Workspace(_resolve_project_entry(selected))
    workspace_entry = (selected.resolve() if selected.suffix.casefold() == '.sgp'
                       else _project_entry_for_cfg(workspace.project_file))
    em_training = EMTrainingController()
    discovery_training = RuleDiscoveryController()
    # Lifespan is supported by recent and older FastAPI releases; do not use
    # add_event_handler(), which is absent in some installations.
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if temporary_session is not None:
                temporary_session.cleanup()

    api = FastAPI(title='SweetG2P — local GUI', version=__version__, lifespan=lifespan)
    api.state.workspace = workspace
    api.state.temporary_session = temporary_session
    api.state.em_training = em_training
    api.state.discovery_training = discovery_training

    mutation_gate = asyncio.Lock()

    @api.exception_handler(RequestValidationError)
    async def partition_request_validation(request, exc):
        if request.url.path.startswith('/api/partitions/'):
            return JSONResponse({'detail':'Invalid partition request. Check sizes, options and confirmations.'},status_code=422)
        return await request_validation_exception_handler(request,exc)


    @api.middleware('http')
    async def local_only(request: Request, call_next):
        # The pilot runs on loopback. Cross-origin writes are never allowed.
        origin = request.headers.get('origin')
        host = request.headers.get('host', '')
        if origin and origin != 'http://' + host:
            return __import__('fastapi').responses.JSONResponse({'detail': 'Cross-origin requests are disabled.'}, status_code=403)
        if host != 'testserver' and not re.fullmatch(r'(?:127[.]0[.]0[.]1|localhost)(?::[0-9]{1,5})?', host):
            return __import__('fastapi').responses.JSONResponse({'detail': 'Use localhost. This preview does not support remote access.'}, status_code=403)
        async def guarded_request():
            if request.url.path.startswith('/api/') and (lea.journal(workspace)/'pending.json').exists():
                return __import__('fastapi').responses.JSONResponse(
                    {'detail':'Migration in progress or interrupted. If this persists, restart SweetG2P to recover.'}, status_code=409)
            # Prevent changes to corpus, EM configuration, or project identity while
            # a child process is training from those inputs. Status stays readable.
            if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and request.url.path not in ('/api/em/start', '/api/workspace/ui', '/api/notes') and em_training.running():
                return __import__('fastapi').responses.JSONResponse(
                    {'detail': 'EM training is running. Finish training before changing the project.'}, status_code=409)
            # Analyze a stable saved project while discovery is running. Its polling
            # and cancellation remain available; unrelated GET requests are unaffected.
            if (request.method in ('POST', 'PUT', 'PATCH', 'DELETE')
                    and request.url.path not in ('/api/rules/discover/cancel', '/api/workspace/ui', '/api/notes')
                    and discovery_training.running()):
                return __import__('fastapi').responses.JSONResponse(
                    {'detail': 'An assistant is analyzing saved GOLD. Cancel or finish before editing project inputs.'}, status_code=409)
            path = request.url.path
            # All ordinary analyses consume only the configured TRAIN corpus.
            # Fail closed if frozen files changed or TRAIN overlaps. Editors,
            # navigation and status remain usable so the owner can repair it.
            if path.startswith('/api/') and partitions.present(workspace):
                allowed = (path.startswith(('/api/partitions/', '/api/file/', '/api/config/'))
                           or path in ('/api/bootstrap','/api/workspace/ui','/api/notes',
                                       '/api/fs/browse','/api/dialog/select','/api/editor/keyboard',
                                       '/api/project/open','/api/project/close','/api/project/new',
                                       '/api/project/import-files','/api/project/import-legacy',
                                       '/api/em/status','/api/rules/discover/cancel'))
                if not allowed:
                    try:
                        partitions.check(workspace)
                    except HTTPException as exc:
                        return __import__('fastapi').responses.JSONResponse({'detail':exc.detail}, status_code=exc.status_code)
                    except (ValueError, OSError, TypeError, KeyError):
                        return __import__('fastapi').responses.JSONResponse({'detail':'Partition state is invalid. Restore the original project files.'},status_code=409)
            return await call_next(request)
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and request.url.path not in ('/api/rules/discover/cancel', '/api/workspace/ui'):
            async with mutation_gate:
                response = await guarded_request()
        else:
            response = await guarded_request()
        # Local previews change frequently. Do not reuse stale HTML, JS, CSS
        # or API data from a previous version served on this same localhost port.
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
        return response

    @api.get('/')
    def index():
        return FileResponse(STATIC / 'index.html')

    api.mount('/static', StaticFiles(directory=str(STATIC)), name='static')

    @api.get('/api/bootstrap')
    def bootstrap():
        try:
            partition_state = partitions.status(workspace)
            valid = partition_state['valid']
            return {'partitions':partition_state,'project': workspace.settings.get('PROJECT_NAME', 'G2P project'),
                    'language': workspace.settings.get('PROJECT_LANGUAGE', ''),
                    'empty_symbol': workspace.settings.get('EMPTY_SYMBOL', '∅'),
                    'base': str(workspace.base), 'project_cfg': str(workspace.project_file),
                    'project_entry': str(workspace_entry) if workspace_entry else None,
                    'file_tree': workspace.file_tree(),
                    'result': workspace._last if valid else None, 'history': workspace.history() if valid else [],
                    'restored': workspace.restored_views() if valid else {'ui':{},'views':{}},
                    'stored_em_progress': workspace.restored_em_progress() if valid and partitions.model_safe(workspace) else None,
                    'ready_for_evaluation': valid and workspace.has_corpus_and_inventories(),
                    'temporary': bool(temporary_session and
                                      Path(temporary_session.name) in workspace.project_file.parents)}
        except (ConfigurationError, OSError, ValueError) as exc:
            raise friendly_exception(exc)

    @api.get('/api/partitions/status')
    def partition_status():
        return partitions.status(workspace)

    @api.post('/api/partitions/preview')
    def partition_preview(data: PartitionSetupRequest):
        with workspace.lock:
            try:
                return partitions.plan(workspace,data.method,data.train_percent,data.dev_percent,
                    data.seed,data.dev_text,data.test_text)[0]
            except (ConfigurationError, OSError, ValueError, UnicodeError):
                raise HTTPException(422,'Could not validate saved corpus and inventories.')

    @api.post('/api/partitions/create')
    def partition_create(data: PartitionSetupRequest):
        if not data.confirmed or not data.token:
            raise HTTPException(422,'Preview and confirm the partition setup first.')
        with workspace.lock:
            try:
                result=partitions.install(workspace,data.method,data.train_percent,data.dev_percent,
                    data.seed,data.dev_text,data.test_text,data.token)
            except (ConfigurationError, OSError, ValueError, UnicodeError):
                raise HTTPException(409,'Could not safely create partitions. Check the project and restart if setup was interrupted.')
            workspace._rda_reuse=CandidateReuse()
            workspace._maintenance_safe=None
            workspace._refinement_preview=None
            workspace._lea_reports.clear()
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return result

    @api.post('/api/partitions/evaluate')
    def partition_evaluate(data: PartitionEvaluationRequest):
        try:
            return partitions.evaluate(workspace,data.target,data.confirmed,expected_system=data.expected_system)
        except (ConfigurationError, OSError, ValueError, UnicodeError):
            raise HTTPException(422,'Could not evaluate the reserved partition against the saved system.')

    @api.post('/api/partitions/reveal-dev')
    def partition_reveal_dev(data: PartitionRevealRequest):
        try:
            return partitions.evaluate(workspace,'dev',data.confirmed,data.evaluation_id,reveal=True)
        except (ConfigurationError, OSError, ValueError, UnicodeError):
            raise HTTPException(422,'Could not reproduce the DEVELOPMENT evaluation.')

    @api.post('/api/workspace/ui')
    def remember_workspace_ui(data: WorkspaceUIRequest):
        if Path(data.project).resolve() != workspace.project_file:
            raise HTTPException(409, 'This workspace is no longer the active project.')
        if discovery_training.running():
            return {'ok': True, 'deferred': True}
        workspace.remember_ui(data.tab, data.file, data.editor_positions, data.editor_zoom)
        return {'ok': True}

    @api.get('/api/notes')
    def get_research_notes():
        # Lazy initialization keeps older .sgp projects readable and reversible.
        current = workspace
        with current.notes_lock:
            path = current.ensure_notes()
            raw = path.read_bytes()
            if len(raw) > 2_500_000:
                raise HTTPException(413, 'Notes.txt exceeds the supported 2.5 MB size.')
            return {'name': NOTES_FILENAME, 'content': raw.decode('utf-8-sig'),
                    'sha': digest(raw), 'project': str(current.project_file)}

    @api.get('/api/collection-brief')
    def get_collection_brief():
        with workspace.lock:
            path = workspace.collection_brief_path()
            if not path.is_file():
                raise HTTPException(404, 'Collection brief has not been generated. Open Example Requests and choose Generate Collection Brief.')
            raw = path.read_bytes()
            if len(raw) > 2_500_000:
                raise HTTPException(413, 'Collection brief exceeds the supported size.')
            return {'name': COLLECTION_BRIEF_FILENAME, 'content': raw.decode('utf-8-sig'),
                    'sha': digest(raw), 'project': str(workspace.project_file)}

    @api.post('/api/collection-brief/generate')
    def generate_collection_brief(data: CollectionBriefGenerate):
        if data.project != str(workspace.project_file):
            raise HTTPException(409, 'The active project changed. Reopen Example Requests.')
        try:
            return workspace.generate_collection_brief()
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.put('/api/notes')
    def save_research_notes(data: NotesSave):
        current = workspace
        with current.notes_lock:
            if data.project != str(current.project_file):
                raise HTTPException(409, 'The active project changed. Reopen Notes.txt.')
            path = current.ensure_notes()
            sha = current.saved_bytes(path, data.content, data.expected_sha,
                                      backup=False, invalidate_result=False, update_metadata=False)
            return {'ok': True, 'sha': sha, 'project': str(current.project_file)}

    @api.get('/api/file/{key}')
    def get_file(key: str):
        path = workspace.locate(key)
        raw = path.read_bytes()
        return {'key': key, 'name': path.name, 'content': raw.decode('utf-8-sig'),
                'sha': digest(raw), 'form': key in CONFIG_KEYS}

    @api.get('/api/editor/keyboard')
    def editor_keyboard():
        """Read the active project's validated inventories, in their original order.

        The keyboard is a presentation aid: no invented or hard-coded symbols,
        no writes, no change to the grapheme/phoneme engines or rules.
        Invalid inventories are reported independently so the other tab can work.
        """
        response = {}
        with workspace.lock:
            for key, filename, single in (
                ('phonemes', 'Phonemes.phn', False),
                ('graphemes', 'Graphemes.grp', True),
            ):
                try:
                    response[key] = read_inventory(workspace.locate(key), filename,
                                                   single_character=single)
                except (ConfigurationError, OSError, UnicodeError):
                    response[key] = []
                    response[key + '_error'] = ('Could not read ' + filename +
                                               '. Fix its inventory entries and try again.')
        return response

    @api.put('/api/file/{key}')
    def save_file(key: str, data: FileSave):
        if key in CONFIG_KEYS:
            raise HTTPException(400, 'Open configuration files using the dedicated form.')
        with workspace.lock:
            path = workspace.locate(key)
            before = _semantic_input_digest(key, path.read_bytes())
            sha = workspace.saved_bytes(path, data.content, data.expected_sha)
            return {'ok': True, 'sha': sha,
                    'semantic_changed': before != _semantic_input_digest(key, path.read_bytes())}

    @api.post('/api/file/{key}/rename')
    def rename_file(key: str, data: RenameRequest):
        try:
            return workspace.rename_project_file(key,data.new_name,data.expected_sha)
        except (ConfigurationError,OSError,ValueError) as exc:
            raise friendly_exception(exc)

    @api.get('/api/fs/browse')
    def browse_local_folders(path: str | None = None):
        """Directory-only browser for the localhost workspace picker.

        Never reads arbitrary file contents, never creates/changes anything,
        and advertises Project.cfg only if present in a conventional layout.
        The existing project/open endpoint still validates the chosen project.
        """
        try:
            directory = Path(path).expanduser().resolve() if path else Path.home().resolve()
            if not directory.is_dir():
                raise ValueError('Choose an existing directory, not a file.')
            if not os.access(directory, os.R_OK | os.X_OK):
                raise PermissionError('You do not have permission to browse this directory.')

            def project_cfg(folder: Path) -> str | None:
                for candidate in (folder / 'project' / 'Project.cfg', folder / 'Project.cfg'):
                    if candidate.is_file():
                        return str(candidate)
                return None

            entries = []
            limited = False
            # Cap traversal on very large directories, keeping the interface
            # responsive on mounted drives. Only directory names are exposed.
            with os.scandir(directory) as listing:
                for entry in listing:
                    try:
                        if entry.name.startswith('.') or not entry.is_dir(follow_symlinks=True):
                            continue
                        folder = Path(entry.path)
                        entries.append({'name': entry.name,
                                        'path': str(folder),
                                        'project_cfg': project_cfg(folder)})
                        if len(entries) >= 500:
                            limited = True
                            break
                    except (OSError, PermissionError):
                        continue
            entries.sort(key=lambda e: (e['project_cfg'] is None, e['name'].casefold()))
            library = Path.home() / 'SweetG2P_Projects'
            return {
                'path': str(directory),
                'parent': str(directory.parent) if directory.parent != directory else None,
                'home': str(Path.home()),
                'library': str(library) if library.is_dir() else None,
                'current_project_cfg': project_cfg(directory),
                'directories': entries,
                'limited': limited,
            }
        except (OSError, ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/dialog/select')
    def select_local_path(data: NativeFileDialogRequest):
        try:
            selected = _native_file_dialog(data.mode, data.initial_path)
            return {'cancelled': selected is None, 'path': selected}
        except (RuntimeError, OSError, ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/open')
    def open_project(data: ProjectPathRequest):
        nonlocal workspace, workspace_entry
        try:
            requested = Path(data.project_cfg).expanduser()
            candidate = Workspace(_resolve_project_entry(requested))
            workspace = candidate
            workspace_entry = (requested.resolve() if requested.suffix.casefold() == '.sgp'
                               else _project_entry_for_cfg(candidate.project_file))
            api.state.workspace=candidate
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return {'ok':True,'project':candidate.settings.get('PROJECT_NAME','Unnamed project')}
        except (ConfigurationError,OSError,ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/close')
    def close_project():
        """Leave the current project without changing any of its on-disk files.

        The browser stays open; use a disposable blank workspace until the next
        Open / Import / New operation. This is NOT Save Project As, and never
        creates a permanent Untitled_NNN directory in the user's home.
        """
        nonlocal workspace, workspace_entry, temporary_session
        if em_training.running():
            raise HTTPException(409, 'Finish EM training before closing the project.')
        fresh_session = None
        session = temporary_session
        if session is None:
            fresh_session = tempfile.TemporaryDirectory(prefix='sweetg2p-session-')
            session = fresh_session
        try:
            scratch_dir = Path(session.name) / ('closed-' + uuid.uuid4().hex)
            target = _fresh_untitled_project(scratch_dir)
            candidate = Workspace(target)
        except Exception:
            if fresh_session is not None:
                fresh_session.cleanup()
            raise
        previous_file = workspace.project_file
        workspace = candidate
        workspace_entry = None
        temporary_session = session
        api.state.workspace = candidate
        api.state.temporary_session = session
        em_training.reset()
        with discovery_training.lock:
            discovery_training.snapshot={'status':'idle'}
        # Discard the previous *session-owned* scratch folder only. Imported,
        # opened and saved persistent projects must NEVER be removed here.
        owned_root = Path(session.name).resolve()
        previous_root = previous_file.parent.parent if previous_file.parent.name == 'project' else previous_file.parent
        if previous_root.is_relative_to(owned_root) and previous_root != candidate.base:
            shutil.rmtree(previous_root, ignore_errors=True)
        return {'ok': True, 'closed': True, 'temporary': True,
                'message': 'Project closed. Temporary blank workspace ready.'}

    @api.post('/api/project/import-files')
    def import_project_files(data: ProjectPathRequest):
        nonlocal workspace, workspace_entry
        try:
            entry = _import_project_files(Path(data.project_cfg))
            candidate = Workspace(_resolve_project_entry(entry))
            workspace = candidate
            workspace_entry = entry
            api.state.workspace = candidate
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return {'ok': True, 'project': candidate.settings.get('PROJECT_NAME', 'Unnamed project'),
                    'entry': str(entry)}
        except (ConfigurationError, OSError, ValueError, zipfile.BadZipFile) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/import-legacy')
    def import_legacy(data: ProjectPathRequest):
        nonlocal workspace, workspace_entry
        try:
            entry = _attach_entry_to_legacy(Path(data.project_cfg))
            candidate = Workspace(_resolve_project_entry(entry))
            workspace = candidate
            workspace_entry = entry
            api.state.workspace = candidate
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return {'ok': True, 'project': candidate.settings.get('PROJECT_NAME', 'Unnamed project'),
                    'entry': str(entry)}
        except (ConfigurationError, OSError, ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/new')
    def new_project(data: ProjectCreateRequest):
        nonlocal workspace, workspace_entry
        try:
            folder, name = _new_project_folder(data)
            target = _stage_project(workspace, folder, name, data.language.strip() or 'Unspecified', blank=True)
            for dirname in ('results', 'reports', 'logs'):
                (folder / dirname).mkdir(exist_ok=True)
            candidate = Workspace(target)
            workspace = candidate
            workspace_entry = folder / (name + '.sgp')
            api.state.workspace = workspace
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return {'ok':True,'project':name,'path':str(target),'entry':str(workspace_entry)}
        except (ConfigurationError,OSError,ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/save-as')
    def save_as(data: ProjectCreateRequest):
        nonlocal workspace, workspace_entry
        try:
            folder, name = _new_project_folder(data)
            with workspace.lock:
                target = _stage_full_project(workspace, folder, name)
            candidate = Workspace(target)
            workspace = candidate
            workspace_entry = folder / (name + '.sgp')
            api.state.workspace = workspace
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return {'ok':True,'project':name,'path':str(target),'entry':str(workspace_entry)}
        except (ConfigurationError,OSError,ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/rename')
    def rename_project(data: ProjectRenameRequest):
        nonlocal workspace, workspace_entry
        if data.expected_project != str(workspace.project_file):
            raise HTTPException(409, 'The active project changed. Reopen Rename Project.')
        if temporary_session and Path(temporary_session.name) in workspace.project_file.parents:
            raise HTTPException(400, 'Save the temporary project with Save Project As first.')
        try:
            with workspace.lock, workspace.notes_lock:
                candidate, entry = _rename_full_project(workspace, workspace_entry, data.name)
            workspace = candidate
            workspace_entry = entry
            api.state.workspace = candidate
            em_training.reset()
            with discovery_training.lock:
                discovery_training.snapshot={'status':'idle'}
            return {'ok': True, 'project': candidate.settings['PROJECT_NAME'],
                    'path': str(candidate.project_file), 'entry': str(entry)}
        except (ConfigurationError, OSError, ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/export-configuration')
    def export_project_configuration():
        try:
            with workspace.lock:
                payload = _export_project_configuration(workspace)
                filename = _configuration_zip_name(workspace)
            return StreamingResponse(io.BytesIO(payload), media_type='application/zip',
                headers={'Content-Disposition': _attachment_header(filename)})
        except (ConfigurationError, OSError, ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/download-full')
    def download_full_project():
        """Download a portable complete workspace, not only its configuration."""
        try:
            with workspace.lock:
                output = _export_full_project_archive(workspace)
                filename = _full_project_zip_name(workspace)
            return FileResponse(output, media_type='application/zip',
                headers={'Content-Disposition': _attachment_header(filename)},
                background=BackgroundTask(lambda: output.unlink(missing_ok=True)))
        except (ConfigurationError, OSError, ValueError, zipfile.BadZipFile) as exc:
            raise friendly_exception(exc)

    @api.post('/api/project/download')
    def download_project():
        try:
            with workspace.lock:
                payload=_download_project_files(workspace)
            return StreamingResponse(io.BytesIO(payload),media_type='application/zip',headers={
                'Content-Disposition':'attachment; filename="SweetG2P_project.zip"'})
        except (ConfigurationError,OSError,ValueError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/export/g2p')
    def export_g2p():
        try:
            with workspace.lock:
                source=CORE_ROOT/'006_G2P_Export'/'G2P_Exporter.py'
                spec=spec_from_file_location('sweetg2p_standalone_export',source)
                module=module_from_spec(spec)
                spec.loader.exec_module(module)
                valid,archive,report,manifest,message=module.export_project(workspace.project_file)
                if not valid:
                    raise HTTPException(422,'Standalone export failed validation: '+message[:1000])
                return FileResponse(archive,media_type='application/zip',filename=archive.name)
        except HTTPException:
            raise
        except (ConfigurationError,OSError,ValueError) as exc:
            raise friendly_exception(exc)

    @api.get('/api/config/{key}')
    def get_config(key: str):
        if key not in CONFIG_KEYS:
            raise HTTPException(404, 'Not a configuration file.')
        path = workspace.locate(key)
        raw = path.read_bytes()
        try:
            module = ast.parse(raw.decode('utf-8-sig'), mode='exec')
            fields = []
            for node in module.body:
                if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                    continue
                name = node.targets[0].id
                value = ast.literal_eval(node.value)
                field_type = COMPLEX_CONFIG_TYPES.get(key, {}).get(name)
                if field_type:
                    converted = _form_value(value, field_type)
                else:
                    field_type = ('bool' if isinstance(value, bool) else
                                  'number' if isinstance(value, (int, float)) else
                                  'string' if isinstance(value, str) else 'advanced')
                    converted = value if field_type != 'advanced' else repr(value)
                editable = field_type != 'advanced' and (key != 'project_cfg' or name in ('PROJECT_NAME', 'PROJECT_LANGUAGE', 'EMPTY_SYMBOL'))
                fields.append({'name': name, 'value': converted, 'type': field_type,
                               'editable': editable,
                               'integer': type(value) is int,
                               'tooltip': FORM_HINTS.get(name, 'Parameter used by the configured processing stage.'),
                               'line': node.lineno})
        except (ValueError, TypeError, SyntaxError, UnicodeError) as exc:
            raise HTTPException(422, f'Invalid configuration: {exc}')
        return {'key': key, 'name': path.name, 'sha': digest(raw), 'fields': fields}

    @api.patch('/api/config/{key}')
    def patch_config(key: str, changes: ConfigUpdate):
        if key not in CONFIG_KEYS:
            raise HTTPException(404, 'Not a configuration file.')
        with workspace.lock:
            current = get_config(key)
            editable = {field['name']: field for field in current['fields'] if field['editable']}
            if not set(changes.changes).issubset(editable):
                raise HTTPException(422, 'One or more configuration values are not editable in the form.')
            if current['sha'] != changes.expected_sha:
                raise HTTPException(409, 'Configuration changed elsewhere. Reload before saving.')
            path = workspace.locate(key)
            code = path.read_text(encoding='utf-8-sig')
            module = ast.parse(code)
            lines = code.splitlines(keepends=True)
            spans = {}
            for node in module.body:
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    spans[node.targets[0].id] = (node.lineno, node.end_lineno)
            converted = {}
            try:
                for name, proposed in changes.changes.items():
                    field = editable[name]
                    if field['type'] in ('string_list','operations','operation_weights','mapping_pairs','coverage_cases'):
                        proposed = _structured_config_value(field['type'], proposed, name)
                    elif field['type'] == 'bool' and type(proposed) is not bool:
                        raise ValueError(f'{name} must be a boolean.')
                    elif field['type'] == 'number':
                        if (type(proposed) not in (int, float) or not math.isfinite(proposed)
                                or not -1e10 < proposed < 1e10 or (field['integer'] and type(proposed) is not int)):
                            raise ValueError(f'{name} must be a valid {"integer" if field["integer"] else "number"}.')
                    elif field['type'] == 'string' and (not isinstance(proposed, str) or len(proposed) > 512):
                        raise ValueError(f'{name} must be a string of at most 512 characters.')
                    converted[name] = proposed
                if key == 'project_cfg' and 'EMPTY_SYMBOL' in converted:
                    proposed = validate_empty_symbol(converted['EMPTY_SYMBOL'])
                    phonemes = read_inventory(workspace.locate('phonemes'), 'Phonemes.phn')
                    validate_empty_symbol(proposed, phonemes)
                    old = next(field['value'] for field in current['fields'] if field['name'] == 'EMPTY_SYMBOL')
                    if proposed != old:
                        refs = _empty_symbol_references(workspace, old)
                        if refs:
                            raise ValueError('EMPTY_SYMBOL still appears in project inputs: '
                                + ', '.join(refs[:12])
                                + '. Update those references manually before changing the symbol. No files were modified.')
                # EM alignment tables must use the same operation keys to remain trainable.
                if key == 'em_cfg' and any(n in converted for n in ('ALLOWED_OPERATIONS','OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS')):
                    original = {node.targets[0].id: ast.literal_eval(node.value)
                                for node in module.body if isinstance(node, ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0], ast.Name)}
                    merged = {**original, **converted}
                    operation_keys = set(merged['ALLOWED_OPERATIONS'])
                    if (set(merged['OPERATION_FACTORS']) != operation_keys or
                            set(merged['INITIAL_OPERATION_WEIGHTS']) != operation_keys):
                        raise ValueError('EM operation list, factors and initial weights must contain exactly the same operations. Edit all three before saving.')
                for name in sorted(converted, key=lambda n: spans[n][0], reverse=True):
                    proposed = converted[name]
                    # Replace only this assignment; keep all other comments and parameter lines.
                    literal = (pprint.pformat(proposed, width=92, sort_dicts=False, compact=False)
                               if isinstance(proposed, (list, dict)) else repr(proposed))
                    start, end = spans[name]
                    lines[start-1:end] = [name + ' = ' + literal + '\n']
                updated = ''.join(lines)
                # The parser will never execute code read from .cfg files.
                test_module = ast.parse(updated)
                for node in test_module.body:
                    if not isinstance(node, ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0], ast.Name):
                        raise ValueError('Only literal configuration assignments are permitted.')
                    ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError, OverflowError) as exc:
                raise HTTPException(422, str(exc))
            before = _semantic_input_digest(key, path.read_bytes())
            sha = workspace.saved_bytes(path, updated, current['sha'])
            semantic_changed = before != _semantic_input_digest(key, path.read_bytes())
            if key == 'project_cfg':
                # Refresh cached name/language/EMPTY_SYMBOL after a form save.
                workspace.settings, _ = load_project(workspace.project_file)
            return {'ok': True, 'sha': sha, 'semantic_changed': semantic_changed}

    # 066BD — EM Configuration Assistant. Read-only advice unless explicitly applied.
    def _em_assistant_meta_path():
        return workspace.base / 'results' / 'sweetg2p' / 'em_assistant.json'

    def _em_assistant_metadata():
        path = _em_assistant_meta_path()
        try:
            if not path.is_file() or path.is_symlink() or path.stat().st_size > 10000:
                return {}
            content = json.loads(path.read_text(encoding='utf-8'))
            return content if isinstance(content, dict) else {}
        except (ValueError, OSError, UnicodeError):
            return {}

    def _save_em_assistant_metadata(payload):
        path = _em_assistant_meta_path()
        if path.is_symlink():
            raise HTTPException(409, 'Assistant metadata cannot be a symbolic link.')
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        fd, temp = tempfile.mkstemp(prefix='.em-assistant-', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'wb') as file:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _em_assistant_report():
        from Corpus_Validator import read_corpus
        records, warnings = read_corpus(workspace.locate('corpus'))
        config = get_config('em_cfg')
        fields = {entry['name']: entry['value'] for entry in config['fields']}
        ops = [(entry['graphemes'], entry['phonemes']) for entry in fields['ALLOWED_OPERATIONS']]
        weights = {(entry['graphemes'], entry['phonemes']): entry['weight']
                   for entry in fields['INITIAL_OPERATION_WEIGHTS']}
        factors = {(entry['graphemes'], entry['phonemes']): entry['weight']
                   for entry in fields['OPERATION_FACTORS']}
        if len(ops) != len(set(ops)) or set(ops) != set(weights) or set(ops) != set(factors):
            raise ValueError('EM.cfg has inconsistent operation lists. Fix EM.cfg before using the assistant.')
        report = analyze_em_initialization(records, ops, factors, weights)
        report.update({'available': True, 'config_sha': config['sha'],
                       'corpus_sha': digest(workspace.locate('corpus').read_bytes()),
                       'trained_model': workspace._em_metadata() is not None,
                       'warnings': warnings[:5],
                       'previous_application': _em_assistant_metadata().get('applied_at')})
        return report

    @api.post('/api/em-assistant/experiment/start')
    def start_emca(data: EMCAExperimentRequest):
        if data.configurations not in (0, 12, 24, 48):
            raise HTTPException(422, 'Choose Auto, 12, 24 or 48 configurations.')
        return discovery_training.start(workspace, {'emca': data.model_dump()})

    @api.get('/api/em-assistant/experiment/status')
    def emca_status():
        job=discovery_training.status()
        report=job.get('result',{})
        if (job.get('status')!='completed' or report.get('emca_version')!=emca.VERSION
                or report.get('project')!=str(workspace.project_file)):
            return {'status':'unavailable'}
        try:
            with workspace.lock:
                valid=(report['project']==str(workspace.project_file) and
                       report['fingerprints']==emca.fingerprints(workspace))
        except (OSError,ValueError,KeyError,HTTPException,SyntaxError):
            valid=False
        return {**job,'valid':valid}

    @api.post('/api/em-assistant/experiment/clear')
    def clear_emca(data: EMCAExperimentApply):
        with discovery_training.lock:
            job=discovery_training.snapshot
            if job.get('status')=='completed' and job.get('job_id')==data.job_id and job.get('result',{}).get('emca_version')==emca.VERSION:
                discovery_training.snapshot={'status':'idle'}
        return {'ok':True}

    @api.post('/api/em-assistant/experiment/apply')
    def apply_emca(data: EMCAExperimentApply):
        with workspace.lock:
            job = discovery_training.status()
            report = job.get('result', {})
            if (job.get('status') != 'completed' or job.get('job_id') != data.job_id
                    or report.get('emca_version') != emca.VERSION
                    or report.get('project') != str(workspace.project_file)):
                raise HTTPException(409, 'This experimental report is no longer available. Analyze again.')
            try:
                valid=report['fingerprints']==emca.fingerprints(workspace)
            except (OSError,ValueError,KeyError,HTTPException,SyntaxError):
                valid=False
            if not valid:
                raise HTTPException(409, 'Saved EM inputs changed after analysis. Analyze again.')
            candidate = next((r for r in report['candidates'] if r['id'] == data.candidate_id
                              and r['id'] in report['finalists']), None)
            if candidate is None:
                raise HTTPException(422, 'Select a fully evaluated finalist.')
            ops = [{k: r[k] for k in ('graphemes','phonemes')} for r in candidate['operations']]
            factors = [{**op,'weight':r['factor']} for op,r in zip(ops,candidate['operations'])]
            weights = [{**op,'weight':r['weight']} for op,r in zip(ops,candidate['operations'])]
            changes = {'ALLOWED_OPERATIONS':ops,'OPERATION_FACTORS':factors,
                       'INITIAL_OPERATION_WEIGHTS':weights,'SMOOTHING':candidate['smoothing'],
                       'NUM_ITERATIONS':candidate['iterations']}
            config_sha=report['fingerprints']['em_cfg']
            current=get_config('em_cfg')
            existing={r['name']:r['value'] for r in current['fields']}
            # No-op if numeric values and operation sets are unchanged (order
            # is not a recommendation). Preserve source bytes in that case.
            def canonical(value):
                if isinstance(value,list) and all(isinstance(r,dict) and 'graphemes' in r for r in value):
                    return sorted(value,key=lambda r:(r['graphemes'],r['phonemes']))
                return value
            changes={k:v for k,v in changes.items() if canonical(v)!=canonical(existing[k])}
            if not changes:
                return {'ok':True,'changed':False,'sha':config_sha}
            backups=workspace.base/'results'/'sweetg2p'/'backups'
            pattern=workspace.locate('em_cfg').name+'.*.bak'
            before={p.name for p in backups.glob(pattern)}
            saved=patch_config('em_cfg',ConfigUpdate(changes=changes,expected_sha=config_sha))
            created=sorted(p.name for p in backups.glob(pattern) if p.name not in before)
            meta=_em_assistant_metadata()
            meta.update(dismissed=True,applied_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                        last_backup=created[-1] if created else None,corpus_sha=report['fingerprints']['corpus'],
                        changed=list(changes))
            try:
                _save_em_assistant_metadata(meta)
            except OSError as exc:
                print('EMCA backup exists but metadata could not be saved:',exc,file=sys.stderr)
                return {'ok':True,'changed':True,'sha':saved['sha'],'backup_created':bool(created),
                        'warning':'Backup created; automatic restoration metadata could not be saved.'}
            return {'ok':True,'changed':True,'sha':saved['sha'],'backup_created':bool(created)}

    @api.get('/api/em-assistant/status')
    def em_assistant_status():
        with workspace.lock:
            meta = _em_assistant_metadata()
            trained = workspace._em_metadata() is not None
            ready = False
            try:
                read_corpus(workspace.locate('corpus'))
                ready = True
            except (OSError, ValueError, HTTPException):
                pass
            backup_name = meta.get('last_backup')
            backup_dir = workspace.base / 'results' / 'sweetg2p' / 'backups'
            can_restore = (isinstance(backup_name, str) and
                           bool(re.fullmatch(re.escape(workspace.locate('em_cfg').name) + r'\.\d{8}_\d{6}_\d+\.bak', backup_name)) and
                           (backup_dir / backup_name).is_file() and
                           not (backup_dir / backup_name).is_symlink())
            return {'invite': bool(ready and not trained and not meta.get('dismissed')),
                    'corpus_available': ready, 'trained_model': trained,
                    'dismissed': bool(meta.get('dismissed')), 'can_restore': can_restore,
                    'applied_at': meta.get('applied_at')}

    @api.post('/api/em-assistant/dismiss')
    def dismiss_em_assistant():
        with workspace.lock:
            meta = _em_assistant_metadata()
            meta['dismissed'] = True
            _save_em_assistant_metadata(meta)
        return {'ok': True}

    @api.get('/api/em-assistant/analyze')
    def em_assistant_analyze():
        try:
            with workspace.lock:
                started = perf_counter()
                report = _em_assistant_report()
                return {**report, 'elapsed_seconds': round(perf_counter()-started, 3)}
        except (OSError, ValueError, SyntaxError, KeyError, TypeError) as exc:
            raise HTTPException(422, str(exc))

    @api.post('/api/em-assistant/apply')
    def em_assistant_apply(data: EMAssistantApply):
        with workspace.lock:
            current_cfg = get_config('em_cfg')
            if current_cfg['sha'] != data.expected_config_sha:
                raise HTTPException(409, 'EM.cfg changed after analysis. Analyze again before applying.')
            if digest(workspace.locate('corpus').read_bytes()) != data.expected_corpus_sha:
                raise HTTPException(409, 'GOLD changed after analysis. Analyze again before applying.')
            report = _em_assistant_report()
            by_key = {row['key']: row for row in report['operations']}
            if len(set(data.selected_operations)) != len(data.selected_operations):
                raise HTTPException(422, 'Each operation may only be selected once.')
            if not set(data.selected_operations).issubset(by_key):
                raise HTTPException(422, 'Unknown or unsupported operation selection.')
            fields = {row['name']: row['value'] for row in current_cfg['fields']}
            operations = list(fields['ALLOWED_OPERATIONS'])
            factors = list(fields['OPERATION_FACTORS'])
            weights = list(fields['INITIAL_OPERATION_WEIGHTS'])
            index = {(row['graphemes'], row['phonemes']): i for i, row in enumerate(operations)}
            changes = []
            for key in data.selected_operations:
                proposed = by_key[key]
                op = (proposed['graphemes'], proposed['phonemes'])
                if op in index:
                    entry = next(row for row in weights if (row['graphemes'], row['phonemes']) == op)
                    if abs(entry['weight'] - proposed['suggested_weight']) > 1e-9:
                        entry['weight'] = proposed['suggested_weight']
                        changes.append(key + ' initial weight')
                else:
                    if not proposed['recommended']:
                        raise HTTPException(422, 'Cannot enable an unsupported operation.')
                    operations.append({'graphemes':op[0], 'phonemes':op[1]})
                    factors.append({'graphemes':op[0], 'phonemes':op[1], 'weight':proposed['new_factor']})
                    weights.append({'graphemes':op[0], 'phonemes':op[1], 'weight':proposed['suggested_weight']})
                    changes.append(key + ' operation')
            if not changes:
                return {'ok': True, 'changed': False, 'message': 'No configuration changes selected.'}
            backups = workspace.base / 'results' / 'sweetg2p' / 'backups'
            backup_glob = workspace.locate('em_cfg').name + '.*.bak'
            previous = set(f.name for f in backups.glob(backup_glob)) if backups.is_dir() else set()
            saved = patch_config('em_cfg', ConfigUpdate(
                changes={'ALLOWED_OPERATIONS': operations,
                         'OPERATION_FACTORS': factors,
                         'INITIAL_OPERATION_WEIGHTS': weights},
                expected_sha=data.expected_config_sha))
            created = sorted((f.name for f in backups.glob(backup_glob)
                              if f.name not in previous))
            meta = _em_assistant_metadata()
            meta.update({'dismissed': True,
                         'applied_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                         'last_backup': created[-1] if created else meta.get('last_backup'),
                         'corpus_sha': data.expected_corpus_sha,
                         'changed': changes})
            try:
                _save_em_assistant_metadata(meta)
            except OSError as exc:
                print('EM assistant: unable to save advisory metadata:', exc, file=sys.stderr)
            return {'ok': True, 'changed': True, 'sha': saved['sha'],
                    'changes': changes, 'backup_created': bool(created)}

    @api.post('/api/em-assistant/restore')
    def em_assistant_restore(data: EMAssistantRestore):
        with workspace.lock:
            meta = _em_assistant_metadata()
            name = meta.get('last_backup')
            if not isinstance(name, str) or not re.fullmatch(re.escape(workspace.locate('em_cfg').name) + r'\.\d{8}_\d{6}_\d+\.bak', name):
                raise HTTPException(404, 'No previous assistant configuration available.')
            backup = workspace.base / 'results' / 'sweetg2p' / 'backups' / name
            if not backup.is_file() or backup.is_symlink():
                raise HTTPException(404, 'The original EM.cfg backup is missing.')
            cfg = workspace.locate('em_cfg')
            if digest(cfg.read_bytes()) != data.expected_config_sha:
                raise HTTPException(409, 'EM.cfg changed since the dialog opened. Reload before restoring.')
            content = backup.read_text(encoding='utf-8-sig')
            try:
                tree = ast.parse(content)
                assignments = {}
                for node in tree.body:
                    if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                        raise ValueError('Invalid backup configuration.')
                    assignments[node.targets[0].id] = ast.literal_eval(node.value)
                ops = set(assignments['ALLOWED_OPERATIONS'])
                if not ops or ops != set(assignments['OPERATION_FACTORS']) or ops != set(assignments['INITIAL_OPERATION_WEIGHTS']):
                    raise ValueError('Backup operation tables are inconsistent.')
            except (ValueError, TypeError, SyntaxError, KeyError) as exc:
                raise HTTPException(422, 'Cannot restore this backup: ' + str(exc))
            sha = workspace.saved_bytes(cfg, content, data.expected_config_sha)
            meta['dismissed'] = True
            meta['restored_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
            meta.pop('last_backup', None)
            try:
                _save_em_assistant_metadata(meta)
            except OSError as exc:
                print('EM assistant: unable to save restore metadata:', exc, file=sys.stderr)
            return {'ok': True, 'sha': sha}

    @api.get('/api/mappings')
    def mappings(search: str = '', operation: str = '', limit: int = 130, offset: int = 0,
                 scope: Literal['all', 'either', 'grapheme', 'output', 'evidence'] = 'all',
                 prob_op: Literal['gt', 'lt', 'gte', 'lte', 'eq'] = 'gte',
                 prob_value: float | None = None, expected_min: float | None = None,
                 exclude_existing: bool = False,
                 sort_mode: Literal['legacy', 'probability', 'expected'] = 'legacy'):
        # 066I: the new UI requests explicit criteria and global ranking. Keep
        # legacy defaults for callers of the existing /api/mappings contract.
        if prob_value is not None and (not math.isfinite(prob_value) or not 0 <= prob_value <= 100):
            raise HTTPException(422, 'Probability threshold must be between 0 and 100 percent.')
        if expected_min is not None and (not math.isfinite(expected_min) or expected_min < 0):
            raise HTTPException(422, 'Minimum expected count must be a nonnegative finite number.')
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        settings, _ = load_project(workspace.project_file)
        folder = project_path(workspace.base, settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')
        source = folder / 'learned_mappings.csv'
        if not partitions.model_safe(workspace):
            return {'available':False,'rows':[],'total':0,'message':'EM model provenance does not match approved TRAIN. Retrain on TRAIN to use it.'}
        if not source.is_file():
            return {'available': False, 'rows': [], 'total': 0,
                    'message': 'No EM model in this project. Rule-only development works without EM.'}
        # 066AM: keep the historical EM snapshot visible even after its inputs
        # change. Staleness affects interpretation, not access to saved evidence.
        # EM is optional in the Rulipop workflow: do not force retraining.
        meta_path = folder / 'training_config.json'
        stale_reasons = []
        meta = {}
        if meta_path.is_file():
            try:
                loaded = json.loads(meta_path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    meta = loaded
                else:
                    stale_reasons.append('Training metadata has an unexpected format.')
            except (OSError, ValueError) as exc:
                stale_reasons.append('Training metadata could not be read: ' + str(exc))
        else:
            stale_reasons.append('Training metadata is missing; model provenance cannot be checked.')
        try:
            corpus_sha = digest(workspace.locate('corpus').read_bytes())
            config_sha = digest(workspace.locate('em_cfg').read_bytes())
            current_empty = load_project(workspace.project_file)[0]['EMPTY_SYMBOL']
            if not workspace._em_is_current(meta):
                if meta.get('corpus_sha256') != corpus_sha:
                    stale_reasons.append('GOLD corpus differs from the one used for EM training.')
                if meta.get('em_config_sha256') != config_sha:
                    stale_reasons.append('EM configuration differs from the one used for training.')
                if meta.get('empty_symbol', '∅') != current_empty:
                    stale_reasons.append('EMPTY_SYMBOL differs from the training setting.')
        except (OSError, ValueError, KeyError) as exc:
            stale_reasons.append('Current EM inputs could not be verified: ' + str(exc))
        stale = bool(stale_reasons)
        # 066G: the operation selector is generated from the *trained* model,
        # not a hard-coded set in the browser or an unsaved EM.cfg draft.
        # Retain even operations with zero learned rows so they remain selectable.
        trained_operations = []
        for pair in meta.get('allowed_operations', []):
            if (isinstance(pair, (list, tuple)) and len(pair) == 2
                    and all(type(n) is int and 0 <= n <= 100 for n in pair)
                    and pair[0] > 0):
                op = f'{pair[0]}->{pair[1]}'
                if op not in trained_operations:
                    trained_operations.append(op)
        # Read current Rulipop source: these badges describe what is written,
        # not what EM validated or what any context actually matches.
        annotations = _mapping_rule_annotations(
            workspace.locate('rules').read_text(encoding='utf-8-sig'))
        items = []
        with source.open('r', encoding='utf-8-sig', newline='') as fh:
            for row in csv.DictReader(fh):
                if not _mapping_matches_query(row, search, scope):
                    continue
                if operation and row['tipo'] != operation:
                    continue
                try:
                    probability = float(row['p_final'])
                    expected = float(row['conteo_esperado'])
                except (ValueError, TypeError):
                    continue
                if not (math.isfinite(probability) and math.isfinite(expected)):
                    continue
                if prob_value is not None:
                    # Comparisons operate in the familiar 0..100 percentage scale.
                    # Compare the same two-decimal percentage the user sees.
                    percent = float(f'{probability * 100:.2f}')
                    matches = {'gt': percent > prob_value, 'lt': percent < prob_value,
                               'gte': percent >= prob_value, 'lte': percent <= prob_value,
                               'eq': math.isclose(percent, prob_value, abs_tol=1e-9, rel_tol=0)}
                    if not matches[prob_op]:
                        continue
                if expected_min is not None and expected < expected_min:
                    continue
                pair = (' '.join(row['entrada'].split()), ' '.join(row['salida'].split()))
                status = annotations.get(pair, 'none')
                # Contextual rules are NOT enough to mark this literal pair as
                # completed. Only explicit unconditional rules and FORBIDs are.
                if exclude_existing and status in ('direct', 'forbid'):
                    continue
                items.append({'input': row['entrada'], 'output': row['salida'], 'operation': row['tipo'],
                              'probability': probability, 'expected': expected,
                              'examples': row.get('ejemplos_y_conteos', ''),
                              'rule_status': status})
        # Global rankings apply before slicing pages, so both the display and
        # Select next 50 receive the same deterministic, duplicate-free order.
        if sort_mode == 'expected':
            items.sort(key=lambda r: (-r['expected'], -r['probability'], r['input'], r['output'], r['operation']))
        elif sort_mode == 'probability':
            items.sort(key=lambda r: (-r['probability'], -r['expected'], r['input'], r['output'], r['operation']))
        else:
            # Backward compatibility: original operation priority on old API calls.
            items.sort(key=lambda r: (0 if (not operation and r['operation']=='1->1') else 1,
                                      -r['probability'], -r['expected'], r['input'], r['output']))
        # Backward compatibility for old reports lacking allowed_operations:
        # collect all operation types from CSV, not only the filtered/current page.
        if not trained_operations:
            with source.open('r', encoding='utf-8-sig', newline='') as fh:
                trained_operations = sorted({row['tipo'] for row in csv.DictReader(fh)
                                             if row.get('tipo') and row['tipo'].count('->') == 1},
                                            key=lambda x: tuple(int(n) if n.isdigit() else 999
                                                                for n in x.split('->')))
        return {'available': True, 'stale': stale,
                'stale_reason': ' '.join(stale_reasons) if stale else '',
                'rows': items[offset:offset+limit], 'total': len(items),
                'operations': trained_operations,
                'offset': offset, 'limit': limit, 'has_more': offset+limit<len(items),
                'message': ('Historical EM snapshot: probabilities and expected counts refer to the training inputs, '
                            'not the current GOLD corpus or EM configuration. Retraining is optional.'
                            if stale else 'Learned mapping probabilities are EM evidence, not confirmed rules.')}

    @api.get('/api/mappings/evidence')
    def mapping_gold_evidence(input: str, output: str):
        """All per-word EM contributions and their actual GOLD pronunciations.

        Read only the trained diagnostic CSV. Orthographic substrings are NOT
        evidence. A fresh model and diagnostic file are required; never infer
        missing contributions from the first five examples on an EM card.
        """
        if not input.strip() or not output.strip() or len(input)>500 or len(output)>500:
            raise HTTPException(422, 'Specify a valid EM input and output mapping.')
        with workspace.lock:
            if not partitions.model_safe(workspace):
                raise HTTPException(409,'EM model provenance does not match approved TRAIN.')
            settings, _ = load_project(workspace.project_file)
            folder = project_path(workspace.base, settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')
            metadata_file = folder / 'training_config.json'
            model_file = folder / 'learned_mappings.csv'
            if not model_file.is_file() or not metadata_file.is_file():
                raise HTTPException(409, 'No complete EM model exists. Train EM before reviewing GOLD evidence.')
            try:
                meta = json.loads(metadata_file.read_text(encoding='utf-8'))
                corpus_path = workspace.locate('corpus')
                if not workspace._em_is_current(meta):
                    raise HTTPException(409, 'The EM model is outdated. Retrain before reviewing its evidence.')
            except (OSError, ValueError, KeyError) as exc:
                raise HTTPException(409, 'Cannot verify EM model provenance: ' + str(exc))
            diagnostics = folder / 'diagnosticos' / 'evidencias_por_palabra.csv'
            if not diagnostics.is_file():
                return {'available': False, 'reason': 'Per-word EM diagnostics are unavailable. Enable SAVE_DIAGNOSTICS in EM.cfg and retrain EM to see the evidence; no GOLD words were inferred.',
                        'rows': [], 'total': 0}
            corpus, _ = read_corpus(corpus_path)
            left = ' '.join(unicodedata.normalize('NFC', input).split())
            right = ' '.join(unicodedata.normalize('NFC', output).split())
            records = {}
            try:
                with diagnostics.open('r', encoding='utf-8-sig', newline='') as fh:
                    for row in csv.DictReader(fh):
                        if (' '.join(unicodedata.normalize('NFC', row['entrada']).split()) != left
                                or ' '.join(unicodedata.normalize('NFC', row['salida']).split()) != right):
                            continue
                        word = unicodedata.normalize('NFC', row['palabra'].strip())
                        expected = float(row['conteo_esperado_en_palabra'])
                        if not math.isfinite(expected) or expected < 0:
                            continue
                        # Defensive aggregation if a report contains multiple
                        # lines for the same pair and word.
                        records[word] = records.get(word, 0.0) + expected
            except (OSError, UnicodeError, ValueError, KeyError, csv.Error) as exc:
                raise HTTPException(422, 'Cannot read EM evidence diagnostics: ' + str(exc))
            rows = [{'word': word, 'gold': ' '.join(corpus[word]) if word in corpus else None,
                     'expected': weight}
                    for word, weight in sorted(records.items(), key=lambda item: (-item[1], item[0]))]
            return {'available': True, 'input': input, 'output': output, 'total': len(rows),
                    'missing_gold': sum(r['gold'] is None for r in rows), 'rows': rows,
                    'message': 'Per-word expected counts from the trained EM diagnostics; not word frequencies.'}

    @api.post('/api/coverage/preview')
    def quick_coverage_preview(data: QuickCoveragePreview):
        """Read-only coverage preview using the existing GOLD and stage-001 position rules."""
        with workspace.lock:
            workspace._ensure_corpus_valid()
            config = get_config('corpus_cfg')
            fields = {f['name']: f['value'] for f in config['fields']}
            sequence = unicodedata.normalize('NFC', data.graphemes.strip())
            if not sequence or any(ch.isspace() for ch in sequence):
                raise HTTPException(422, 'Enter an orthographic sequence without whitespace, e.g. zz or ch.')
            graphemes = set(read_inventory(workspace.locate('graphemes'), 'Graphemes.grp', single_character=True))
            unknown = sorted(set(sequence) - graphemes)
            if unknown:
                raise HTTPException(422, 'Sequence contains graphemes not listed in Graphemes.grp: '+', '.join(unknown))
            records, _ = read_corpus(workspace.locate('corpus'))
            matches = sorted(w for w in records if contains_pattern(w, sequence, data.position))
            existing = next((c for c in fields['TARGETED_COVERAGE_CASES']
                             if c['graphemes'] == sequence and c['grapheme_position'] == data.position
                             and c['phonemes'] == '*' and c['phoneme_position'] == 'ANYWHERE'), None)
            # 066AE: preview ALL matching GOLD words; the UI has its own fixed-height
            # scroll region. MAX_EXAMPLES remains reserved for corpus reporting.
            samples = [{'word': w, 'gold': ' '.join(records[w])} for w in matches]
            # 066D: copying uses the complete GOLD matches as plain TSV.
            # Plain TSV uses the exact GOLD phoneme tokens (not rule predictions).
            # Keep it out of the displayed HTML; it is only used on a copy click.
            copy_tsv = ''.join(w + '\t' + ' '.join(records[w]) + '\n' for w in matches)
            return {'sequence': sequence, 'position': data.position, 'words': len(matches),
                    'min_words': data.min_words, 'missing': max(0, data.min_words - len(matches)),
                    'examples': samples, 'copy_tsv': copy_tsv,
                    'already_tracked': existing is not None,
                    'existing_target': existing['min_words'] if existing else None,
                    'config_sha': config['sha'],
                    'cases': fields['TARGETED_COVERAGE_CASES']}

    def advanced_coverage_case(data: AdvancedCoverageQuery):
        """Validate a guided case with the existing stage-001 schema/inventories."""
        raw = data.model_dump() if hasattr(data, 'model_dump') else data.dict()
        raw['phonemes'] = ' '.join(raw['phonemes'].split()) if raw['phonemes'].strip() else '*'
        if raw['phonemes'] == '*':
            raw['phoneme_position'] = 'ANYWHERE'  # Position without phonemes has no meaning.
        raw['request'] = raw['request'].strip() or (
            'Collect real words containing '+raw['graphemes'].strip()+' with reviewed GOLD transcriptions.'
        )
        raw['examples'] = [unicodedata.normalize('NFC', item.strip()) for item in raw['examples']]
        try:
            case = _structured_config_value('coverage_cases', [raw], 'TARGETED_COVERAGE_CASES')[0]
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        sequence = case['graphemes']
        if any(ch.isspace() for ch in sequence):
            raise HTTPException(422, 'Enter a spelling sequence without whitespace, e.g. x or zz.')
        graphemes = set(read_inventory(workspace.locate('graphemes'), 'Graphemes.grp', single_character=True))
        phonemes = set(read_inventory(workspace.locate('phonemes'), 'Phonemes.phn'))
        unknown = sorted(set(sequence) - graphemes)
        if unknown:
            raise HTTPException(422, 'Unknown graphemes in Graphemes.grp: '+', '.join(unknown))
        if case['phonemes'] != '*':
            unknown_phones = sorted(set(case['phonemes'].split()) - phonemes)
            if unknown_phones:
                raise HTTPException(422, 'Unknown phoneme tokens in Phonemes.phn: '+', '.join(unknown_phones))
        return case

    def check_advanced_duplicates(case, cases):
        """Do not silently replace or double-track an existing collection goal."""
        if any(x['name'].casefold() == case['name'].casefold() for x in cases):
            raise HTTPException(409, 'A collection goal already uses this name. Choose another name or edit the existing goal in Corpus.cfg.')
        match_keys = ('graphemes','grapheme_position','phonemes','phoneme_position')
        duplicate = next((x for x in cases if all(x.get(key)==case[key] for key in match_keys)), None)
        if duplicate:
            raise HTTPException(409, f'This spelling/phoneme condition is already tracked as {duplicate["name"]!r}. Edit its target in Corpus.cfg instead.')

    @api.post('/api/coverage/advanced/preview')
    def advanced_coverage_preview(data: AdvancedCoverageQuery):
        """Stage-001 case_matches(), without generating words or modifying files."""
        with workspace.lock:
            workspace._ensure_corpus_valid()
            config = get_config('corpus_cfg')
            fields = {f['name']: f['value'] for f in config['fields']}
            case = advanced_coverage_case(data)
            check_advanced_duplicates(case, fields['TARGETED_COVERAGE_CASES'])
            records, _ = read_corpus(workspace.locate('corpus'))
            spelling_only = sorted(w for w in records if contains_pattern(w, case['graphemes'], case['grapheme_position']))
            matches = [w for w in spelling_only if case_matches(w, records[w], case)]
            # 066AE: the advanced preview also returns every GOLD match;
            # its existing panel scrolls without increasing dialog height.
            return {'case': case, 'words': len(matches), 'spelling_words': len(spelling_only),
                    'missing': max(0, case['min_words']-len(matches)),
                    'examples': [{'word': w, 'gold': ' '.join(records[w])} for w in matches],
                    'config_sha': config['sha'],
                    'corpus_sha': digest(workspace.locate('corpus').read_bytes()),
                    'note': ('The phoneme restriction is checked in the same word; '
                             'this does not establish grapheme–phoneme alignment.')}

    @api.post('/api/coverage/advanced/track')
    def advanced_coverage_track(data: AdvancedCoverageTrack):
        """Confirm and append one goal; protect the preview and existing config."""
        with workspace.lock:
            workspace._ensure_corpus_valid()
            config = get_config('corpus_cfg')
            if config['sha'] != data.expected_config_sha:
                raise HTTPException(409, 'Corpus.cfg changed since preview. Check coverage again before tracking.')
            if digest(workspace.locate('corpus').read_bytes()) != data.expected_corpus_sha:
                raise HTTPException(409, 'GOLD corpus changed since preview. Check coverage again before tracking.')
            case = advanced_coverage_case(data.case)
            cases = next(f['value'] for f in config['fields'] if f['name']=='TARGETED_COVERAGE_CASES')
            check_advanced_duplicates(case, cases)
            # patch_config performs the same type validation, expected-SHA check,
            # backed-up atomic replacement and project-safe literal serialization.
            result = patch_config('corpus_cfg', ConfigUpdate(
                changes={'TARGETED_COVERAGE_CASES': [*cases, case]}, expected_sha=config['sha']))
            return {'ok': True, 'name': case['name'], 'sha': result['sha']}

    @api.post('/api/corpus/validate')
    def validate_corpus():
        started=perf_counter()
        result = workspace.validate_corpus()
        result['elapsed_seconds']=round(perf_counter()-started,3)
        workspace._remember_view_best_effort('validation', result)
        return result

    @api.get('/api/workspace/freshness')
    def workspace_freshness():
        with workspace.lock:
            views=workspace.restored_views().get('views',{})
            return {'views': {kind: {'exists': kind in views,
                                      'outdated': views.get(kind,{}).get('outdated',False)}
                              for kind in workspace._view_inputs}}

    @api.get('/api/rules/evidence')
    def current_rule_evidence(
        page: int | None = Query(default=None, ge=1),
        known_revision: str = Query(default='', max_length=64),
        status: Literal['all','no-input','no-context','not-applied','supporting','with-support','not-evaluated','observed','constraint'] = 'all',
        search: str = Query(default='', max_length=4000),
    ):
        """Read rule evidence without running collection analysis or EM.

        Usage counts come only from the latest CURRENT Evaluate Rules snapshot.
        The endpoint does not modify GOLD or launch an evaluation.
        """
        try:
            result = workspace.rule_evidence(page=page, status=status, search=search)
            if page is not None and known_revision and result.get('revision') == known_revision:
                result.pop('support_by_word', None)
            return result
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/corpus/analyze')
    def analyze_corpus():
        try:
            started=perf_counter()
            result = workspace.analyze_corpus()
            result['elapsed_seconds']=round(perf_counter()-started,3)
            workspace._remember_view_best_effort('requests', result)
            return result
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/em/start')
    def start_em():
        return em_training.start(workspace)

    @api.get('/api/em/status')
    def em_status():
        return em_training.status()

    @api.post('/api/em/train')
    def train_em():
        try:
            return workspace.train_em()
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/exceptions/analysis/start')
    def start_lexical_exception_analysis(strategy: Literal['discovery','migration'] | None=None, budget:int=500):
        if strategy is None:return discovery_training.start(workspace,{'lexical':True})
        if budget not in (130,500,1000,2000):raise HTTPException(422,'Invalid search budget.')
        return discovery_training.start(workspace,{'lea_strategy':strategy,'budget':budget})

    @api.get('/api/exceptions/inputs')
    def lea_inputs():
        with workspace.lock:return lea.inputs(workspace)

    @api.post('/api/exceptions/selection')
    def lea_selection(data: LEASelection):
        with workspace.lock:
            try:
                if data.confirmation is not None:
                    if data.strategy!='migration':raise ValueError('Only migrations can be applied.')
                    return lea.commit(workspace,data.token,data.words,data.confirmation)
                return lea.preview(workspace,data.strategy,data.token,data.words)
            except (OSError,ValueError) as error:
                raise HTTPException(409,str(error))

    @api.post('/api/rules/conflicts/start')
    def start_conflict_resolution(data: ConflictResolutionRequest):
        return discovery_training.start(workspace,{**data.model_dump(),'conflict':True})

    @api.post('/api/rules/redundancy/start')
    def start_rule_redundancy(data: RedundancyRequest):
        return discovery_training.start(workspace,{**data.model_dump(),'redundancy':True})

    @api.post('/api/rules/unused/start')
    def start_unused_rules(data: UnusedRulesRequest):
        return discovery_training.start(workspace,{**data.model_dump(),'unused':True})

    @api.get('/api/rules/unused/inputs')
    def unused_inputs():
        if discovery_training.running():
            raise HTTPException(409,'Finish the current analysis first.')
        return workspace.unused_input_hashes()

    @api.post('/api/rules/refine/batch/preview')
    def preview_refinement_batch(data: RefinementBatchRequest):
        try:return workspace.preview_refinement_batch(data)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:raise friendly_exception(exc)

    @api.post('/api/rules/refine/batch/compatible')
    def preview_refinement_compatible(data: RefinementCompatibleRequest):
        try:return workspace.preview_refinement_compatible(data)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:raise friendly_exception(exc)

    @api.post('/api/rules/refine/batch/copy')
    def copy_refinement_batch(data: RefinementBatchAction):
        return workspace.refinement_batch_action(data)

    @api.post('/api/rules/refine/batch/apply')
    def apply_refinement_batch(data: RefinementBatchAction):
        try:return workspace.refinement_batch_action(data,apply=True)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:raise friendly_exception(exc)

    @api.post('/api/rules/maintenance/start')
    def start_maintenance(data: MaintenanceRequest):
        return discovery_training.start(workspace,{**data.model_dump(),'maintenance':True})

    @api.post('/api/rules/refine/start')
    def start_rule_refinement(data: RuleRefinementRequest):
        return discovery_training.start(workspace, {**data.model_dump(), 'refinement':True})

    @api.post('/api/rules/refine')
    def refine_rules(data: RuleRefinementRequest):
        try:
            return workspace.refine_rules(search=data.model_dump(exclude={'compatible_block'}),compatible_block=data.compatible_block)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/rules/discover/start')
    def start_rule_discovery(data: RuleDiscoveryRequest | None = None):
        return discovery_training.start(workspace, data.model_dump() if data else None)

    @api.post('/api/rules/discover/recheck')
    def recheck_rule_discovery(data: SafeDiscoveryRecheckRequest):
        if discovery_training.running():
            raise HTTPException(409,'Wait for the current analysis to finish.')
        try:
            return workspace.recheck_safe_discovery(data)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/rules/discover/exploratory/recheck')
    def recheck_exploratory_rule_discovery(data: ExploratoryRecheckRequest):
        if discovery_training.running():
            raise HTTPException(409,'Wait for the current analysis to finish.')
        try:
            return workspace.recheck_exploratory_discovery(data)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.get('/api/rules/discover/status')
    def rule_discovery_status():
        return discovery_training.status()

    @api.post('/api/rules/discover/cancel')
    def cancel_rule_discovery():
        return discovery_training.cancel()

    def _phoneme_replacement_preview(source: str, target: str):
        texts = {}
        paths = {}
        hashes = {}
        for key in PHONEME_SOURCE_KEYS:
            if key not in workspace.paths():
                continue
            path = workspace.locate(key)
            if path.is_symlink() or not path.is_file():
                raise HTTPException(422, f'{key}: symbolic links and non-files are not permitted.')
            raw = path.read_bytes()
            if len(raw) > 2_500_000:
                raise HTTPException(413, f'{path.name}: file too large to replace safely.')
            texts[key] = raw.decode('utf-8-sig')
            paths[key] = path
            hashes[key] = digest(raw)
        report = propose_phoneme_replacement(texts, source, target)
        report['hashes'] = hashes
        report['project'] = str(workspace.project_file)
        for row in report['files']:
            row['filename'] = paths[row['key']].name
        report['changed_keys'] = list(report['changed'])
        # A report never includes edited contents; apply recomputes the same
        # transform from freshly read and SHA-verified sources.
        report.pop('changed')
        return report

    def _validate_phoneme_replacement(updated: dict[str, str]):
        with tempfile.TemporaryDirectory(prefix='sweetg2p-phoneme-check-') as folder:
            paths = {}
            for key in ('phonemes', 'corpus', 'exceptions'):
                source = workspace.locate(key)
                dest = Path(folder) / source.name
                dest.write_text(updated.get(key, source.read_text(encoding='utf-8-sig')), encoding='utf-8')
                paths[key] = dest
            phones = read_inventory(paths['phonemes'], 'Phonemes.phn')
            graphemes = read_inventory(workspace.locate('graphemes'), 'Graphemes.grp', single_character=True)
            records, _ = read_corpus(paths['corpus'])
            allowed = set(phones)
            missing = [(w, p) for w, pron in records.items() for p in pron if p not in allowed]
            if missing:
                raise ValueError(f'GOLD would contain an undeclared phoneme: {missing[0]!r}.')
            settings, _ = load_project(workspace.project_file)
            marker = settings.get('EMPTY_SYMBOL', '∅')
            validate_empty_symbol(marker, phones)
            rules = updated.get('rules', workspace.locate('rules').read_text(encoding='utf-8-sig'))
            validator = RLSValidator(rules, graphemes, phones, marker)
            if not validator.validate():
                issue = next(d for d in validator.diagnostics if d.severity == 'ERROR')
                raise ValueError(f'Rulipop validation failed at line {issue.line}: {issue.message}')
            _, _, errors = load_lexicon(paths['exceptions'], graphemes, phones, marker)
            first = next((d for d in errors if d['severity'] == 'ERROR'), None)
            if first:
                raise ValueError('Lexical exceptions validation failed: ' + first['message'])
            for key in ('corpus_cfg', 'em_cfg'):
                if key in updated:
                    cfg = ast.parse(updated[key])
                    if key == 'em_cfg':
                        for node in cfg.body:
                            if (isinstance(node, ast.Assign) and len(node.targets)==1 and
                                isinstance(node.targets[0], ast.Name) and
                                node.targets[0].id in ('FORBIDDEN_MAPPINGS','VALIDATED_MAPPINGS')):
                                pairs = ast.literal_eval(node.value)
                                if len(set(map(tuple, pairs))) != len(pairs):
                                    raise ValueError(node.targets[0].id + ' would contain duplicate mappings after merging.')

    @api.post('/api/phonemes/replace/preview')
    def phoneme_replace_preview(data: PhonemeReplacePreview):
        if partitions.present(workspace):
            raise HTTPException(409,'Project-wide phoneme replacement is unavailable with frozen partitions. Edit TRAIN and system inputs explicitly; reserved GOLD cannot be rewritten.')
        with workspace.lock:
            if data.project != str(workspace.project_file):
                raise HTTPException(409, 'The project changed. Reopen the phoneme assistant.')
            try:
                report = _phoneme_replacement_preview(data.source, data.target)
                if report['changed_keys']:
                    # Validate before showing an apparently safe proposal.
                    current = {key: workspace.locate(key).read_text(encoding='utf-8-sig') for key in PHONEME_SOURCE_KEYS if key in workspace.paths()}
                    staged = propose_phoneme_replacement(current, data.source, data.target)['changed']
                    _validate_phoneme_replacement(staged)
                report['valid'] = True
                return report
            except HTTPException:
                raise
            except (ValueError, ConfigurationError, UnicodeError, OSError, SyntaxError) as exc:
                raise HTTPException(422, str(exc))

    @api.post('/api/phonemes/replace/apply')
    def phoneme_replace_apply(data: PhonemeReplaceApply):
        if partitions.present(workspace):
            raise HTTPException(409,'Project-wide phoneme replacement is unavailable with frozen partitions.')
        with workspace.lock:
            if data.project != str(workspace.project_file):
                raise HTTPException(409, 'The project changed. Reopen the assistant.')
            paths = {key: workspace.locate(key) for key in PHONEME_SOURCE_KEYS if key in workspace.paths()}
            current = {key: path.read_bytes() for key, path in paths.items()}
            signatures = {key: digest(raw) for key, raw in current.items()}
            if signatures != data.expected_hashes:
                raise HTTPException(409, 'A project file changed after preview. Analyze again before applying.')
            try:
                texts = {key: raw.decode('utf-8-sig') for key,raw in current.items()}
                proposal = propose_phoneme_replacement(texts, data.source, data.target)
                updated = proposal['changed']
                if any(len(text.encode('utf-8')) > 2_500_000 for text in updated.values()):
                    raise HTTPException(413, 'A modified source file would exceed the 2.5 MB safety limit.')
                if not updated:
                    return {'ok': True, 'changed': False, 'message':'No phonemic occurrences require changing.'}
                _validate_phoneme_replacement(updated)
            except (ValueError, ConfigurationError, UnicodeError, OSError, SyntaxError) as exc:
                raise HTTPException(422, str(exc))
            workspace._migrate_legacy_views()
            if 'corpus' in updated:
                workspace._capture_em_semantic_provenance()
            # A single backup folder captures every original input before ANY
            # replacement.  No user-controlled filesystem paths are accepted.
            backup_root = workspace.base / 'results' / 'sweetg2p' / 'phoneme-replacement-backups'
            backup_root.mkdir(parents=True, exist_ok=True)
            backup_dir = backup_root / (datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_' + uuid.uuid4().hex[:8])
            backup_dir.mkdir()
            try:
                for key in updated:
                    (backup_dir / (key + '.before')).write_bytes(current[key])
                manifest = {'project':str(workspace.project_file), 'source':proposal['source'], 'target':proposal['target'],
                            'merged':proposal['merge'], 'files':[{ 'key':key, 'filename':paths[key].name,
                            'sha256_before':signatures[key]} for key in updated],
                            'created':datetime.now(timezone.utc).isoformat(timespec='seconds')}
                (backup_dir / 'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
                staged = {}
                try:
                    for key, content in updated.items():
                        fd, tmp = tempfile.mkstemp(prefix='.phoneme-replace-', suffix='.tmp', dir=paths[key].parent)
                        with os.fdopen(fd, 'wb') as stream:
                            stream.write((b'\xef\xbb\xbf' if current[key].startswith(b'\xef\xbb\xbf') else b'') + content.encode('utf-8'))
                            stream.flush(); os.fsync(stream.fileno())
                        staged[key] = tmp
                    committed = []
                    try:
                        for key, tmp in staged.items():
                            os.replace(tmp, paths[key]); committed.append(key)
                    except OSError:
                        for key in reversed(committed):
                            fd, tmp = tempfile.mkstemp(prefix='.phoneme-rollback-',dir=paths[key].parent)
                            with os.fdopen(fd,'wb') as fh:fh.write(current[key])
                            os.replace(tmp,paths[key])
                        raise
                finally:
                    for tmp in staged.values():
                        if os.path.exists(tmp):os.unlink(tmp)
            except OSError as exc:
                raise HTTPException(500, f'Could not safely commit phoneme replacement: {exc}. Check backups before continuing.')
            workspace._last = None
            return {'ok':True, 'changed':True, 'files':list(updated),
                    'backup':str(backup_dir.relative_to(workspace.base)),
                    'occurrences':proposal['total_occurrences'],
                    'project':str(workspace.project_file)}

    @api.post('/api/rules/discover')
    def discover_rules(data: RuleDiscoveryRequest | None = None):
        try:
            return workspace.discover_rules(search=data.model_dump() if data else None)
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/run')
    def evaluate():
        try:
            return workspace.evaluate()
        except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
            raise friendly_exception(exc)

    @api.post('/api/transcribe')
    def transcribe_word(data: SingleWordRequest):
        with workspace.lock:
            if any(ch.isspace() for ch in data.word):
                raise HTTPException(422, 'Enter a single word without spaces.')
            try:
                source = workspace.locate('rules').read_text(encoding='utf-8-sig')
                engine, diagnostics = workspace._fresh_engine(source)
            except ConfigurationError as exc:
                # read_inventory labels inventories by type even after a file rename.
                for label, key, symbol in (('Graphemes.grp', 'graphemes', 'grapheme'),
                                           ('Phonemes.phn', 'phonemes', 'phoneme')):
                    if str(exc).startswith(f'{label} is empty:'):
                        name = workspace.locate(key).name
                        raise HTTPException(
                            422, f'{name} is empty. Add one {symbol} per line, save the file and try again.'
                        ) from exc
                raise friendly_exception(exc) from exc
            except UnicodeDecodeError as exc:
                raise HTTPException(422, 'Check that the project files are saved as UTF-8.') from exc
            except OSError as exc:
                raise HTTPException(400, 'Cannot read the project files. Check their locations and permissions.') from exc
            if engine is None:
                return {'valid': False, 'diagnostics': diagnostics}
            result = engine.transcribe(data.word)
            return {'valid': True, 'result': result}

    @api.post('/api/rule/validate')
    def validate_rule_for_clipboard(proposal: RuleProposal):
        """Read-only syntax check for the single-mapping Copy Rule workflow."""
        with workspace.lock:
            try:
                return workspace.validate_rule_for_clipboard(proposal.instruction.strip())
            except (ConfigurationError, ValueError, OSError, UnicodeError) as exc:
                raise friendly_exception(exc)

    @api.post('/api/rule/preview')
    def preview_rule(proposal: RuleProposal):
        with workspace.lock:
            return workspace.preview_rule(proposal.instruction.strip())

    @api.post('/api/rule/accept')
    def accept_rule(proposal: RuleProposal):
        if not proposal.expected_sha:
            raise HTTPException(422, 'The current rules version is required.')
        with workspace.lock:
            path = workspace.locate('rules')
            raw = path.read_bytes()
            if digest(raw) != proposal.expected_sha:
                raise HTTPException(409, 'Rules changed elsewhere. Reload before adding this instruction.')
            instruction = proposal.instruction.strip()
            if '\n' in instruction or '\r' in instruction or '#' in instruction:
                raise HTTPException(422, 'Enter a single Rulipop instruction without comments.')
            text = raw.decode('utf-8-sig')
            if _canonical_rlp_instruction(instruction) in _existing_rlp_instructions(text):
                raise HTTPException(422, 'Rule already exists: ' + instruction)
            preview = workspace.preview_rule(instruction)
            if not preview['valid']:
                raise HTTPException(422, 'The proposed instruction does not validate.')
            # Single and multiple proposals share the same duplicate policy.
            sha = workspace.saved_bytes(path, text.rstrip() + '\n' + instruction + '\n', proposal.expected_sha)
            return {'ok': True, 'sha': sha, 'result': workspace.evaluate()}

    @api.post('/api/rules/batch/accept')
    def accept_rule_batch(proposal: RuleBatchProposal):
        """Validate all selected mappings as one DSL compilation, then save atomically.

        No partial writes. No EM probability implies automatic acceptance:
        the user must explicitly select and confirm the displayed rules.
        """
        with workspace.lock:
            path = workspace.locate('rules')
            raw = path.read_bytes()
            if digest(raw) != proposal.expected_sha:
                raise HTTPException(409, 'Rules changed elsewhere. Reload before adding the selected mappings.')
            instructions = [item.strip() for item in proposal.instructions]
            if any(not item or len(item) > 300 or '\n' in item or '\r' in item or '#' in item for item in instructions):
                raise HTTPException(422, 'Each proposed rule must be one nonempty Rulipop instruction without comments.')
            normalized = [_canonical_rlp_instruction(item) for item in instructions]
            if len(set(normalized)) != len(normalized):
                raise HTTPException(422, 'The selected batch contains duplicate rules; remove the duplicates first.')
            text = raw.decode('utf-8-sig')
            existing = _existing_rlp_instructions(text)
            repeated = [item for item in normalized if item in existing]
            if repeated:
                raise HTTPException(422, 'Rule already exists: ' + repeated[0])
            candidate = text.rstrip() + '\n' + '\n'.join(instructions) + '\n'
            engine, diagnostics = workspace._fresh_engine(candidate)
            if engine is None:
                first = next((d for d in diagnostics if d.get('severity') == 'ERROR'), diagnostics[0] if diagnostics else {})
                raise HTTPException(422, 'The batch is invalid; no rules were saved. ' + str(first.get('message', 'Review the selected instructions.')))
            sha = workspace.saved_bytes(path, candidate, proposal.expected_sha)
            return {'ok': True, 'sha': sha, 'added': len(instructions), 'result': workspace.evaluate()}

    def checked_exception_batch(words: list[str]):
        # Called under the workspace lock. No file is changed while preparing
        # the preview, and accepting always revalidates against the live GOLD.
        if len(words) > 200 or not words:
            raise HTTPException(422, 'Select between 1 and 200 GOLD words.')
        normalized = [unicodedata.normalize('NFC', word.strip()) for word in words]
        if any(not word or len(word) > 200 for word in normalized):
            raise HTTPException(422, 'Every selected GOLD word must be nonempty.')
        if len(set(normalized)) != len(normalized):
            raise HTTPException(422, 'The selected words contain duplicates.')
        path = workspace.locate('exceptions')
        graphemes = read_inventory(workspace.locate('graphemes'), 'Graphemes.grp', single_character=True)
        phonemes = read_inventory(workspace.locate('phonemes'), 'Phonemes.phn')
        lexicon, _lines, diagnostics = load_lexicon(path, graphemes, phonemes)
        if any(d['severity'] == 'ERROR' for d in diagnostics):
            raise HTTPException(422, 'Correct existing lexical exceptions before adding new entries.')
        repeated = [word for word in normalized if word in lexicon]
        if repeated:
            raise HTTPException(409, 'Already in lexical exceptions: ' + ', '.join(repeated[:5]))
        return [workspace.exception_gold(word) for word in normalized]

    @api.post('/api/exceptions/batch/preview')
    def preview_exception_batch(data: ExceptionBatchRequest):
        with workspace.lock:
            entries = checked_exception_batch(data.words)
            return {'valid': True, 'entries': entries, 'count': len(entries),
                    'corpus_sha': digest(workspace.locate('corpus').read_bytes()),
                    'message': 'Preview only. Nothing was added to lexical exceptions.'}

    @api.post('/api/exceptions/batch/accept')
    def accept_exception_batch(data: ExceptionBatchRequest):
        if not data.expected_sha or not data.expected_corpus_sha:
            raise HTTPException(422, 'The reviewed corpus and lexical exceptions versions are required.')
        with workspace.lock:
            if digest(workspace.locate('corpus').read_bytes()) != data.expected_corpus_sha:
                raise HTTPException(409, 'GOLD corpus changed after preview. Review the batch again before accepting.')
            path = workspace.locate('exceptions')
            original = path.read_bytes()
            if digest(original) != data.expected_sha:
                raise HTTPException(409, 'Lexical exceptions changed elsewhere. Review the batch and try again.')
            entries = checked_exception_batch(data.words)
            text = original.decode('utf-8-sig').rstrip() + '\n' +                 '\n'.join(item['entry'] for item in entries) + '\n'
            sha = workspace.saved_bytes(path, text, data.expected_sha)
            return {'ok': True, 'sha': sha, 'added': len(entries), 'entries': entries,
                    'result': workspace.evaluate()}

    @api.post('/api/exception/preview')
    def preview_exception(data: ExceptionRequest):
        with workspace.lock:
            return workspace.exception_gold(unicodedata.normalize('NFC', data.word.strip()))

    @api.post('/api/exception/accept')
    def accept_exception(data: ExceptionRequest):
        if not data.expected_sha:
            raise HTTPException(422, 'The exception file version is required.')
        with workspace.lock:
            info = workspace.exception_gold(unicodedata.normalize('NFC', data.word.strip()))
            path = workspace.locate('exceptions')
            graphemes = read_inventory(workspace.locate('graphemes'), 'Graphemes.grp', single_character=True)
            phonemes = read_inventory(workspace.locate('phonemes'), 'Phonemes.phn')
            lexicon, lines, diagnostics = load_lexicon(path, graphemes, phonemes)
            if any(d['severity'] == 'ERROR' for d in diagnostics):
                raise HTTPException(422, 'Existing lexical exceptions must be corrected before adding another.')
            if info['word'] in lexicon:
                raise HTTPException(409, 'Word already exists in the exception file. Please review the existing entry.')
            text = path.read_text(encoding='utf-8-sig').rstrip() + '\n' + info['entry'] + '\n'
            sha = workspace.saved_bytes(path, text, data.expected_sha)
            return {'ok': True, 'sha': sha, 'result': workspace.evaluate()}

    return api
