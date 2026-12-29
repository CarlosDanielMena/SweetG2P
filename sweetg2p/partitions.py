"""Optional frozen evaluation partitions. No access by the normal G2P pipeline."""
from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import tempfile
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from fastapi import HTTPException
from config_loader import project_path, read_inventory
from Rule_Parser import load_project
from G2P_Engine import edit_distance

DEV = 'Dev.cps'
TEST = 'Test.cps'
META = 'Partitions.json'
BACKUP = '.Corpus.before-partition.cps.bak'
JOURNAL = '.sweetg2p-partition-transaction'
MARKER = '# SweetG2P frozen partition experiment: '
NAMES = (DEV, TEST, META, BACKUP)
MAX_CORPUS = 2_500_000
MAX_META = 32_000_000


def fail(message, code=409):
    raise HTTPException(code, message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def directory(w):
    return w.project_file.parent


def marker(w):
    # A comment is understood by all existing core config readers and survives
    # form-based editing/rebasing. Detect deletion of *all* partition files too.
    try:
        found = [line[len(MARKER):].strip() for line in
                 w.project_file.read_text(encoding='utf-8-sig').splitlines() if line.startswith(MARKER)]
        return found[0] if len(found)==1 and found[0] else ('invalid' if found else None)
    except (OSError, UnicodeError):
        return None


def present(w):
    return bool(marker(w)) or any(os.path.lexists(directory(w)/name) for name in (*NAMES, JOURNAL))


def reserved_name(name):
    return name.casefold() in {x.casefold() for x in (*NAMES, JOURNAL)}


def protect_paths(w, paths):
    """Prevent a configured normal input from aliasing a reserved file."""
    for path in paths.values():
        if reserved_name(path.name) or any(reserved_name(p) for p in path.parts):
            fail('A configured project input uses a reserved partition filename.')
        for name in NAMES:
            p = directory(w)/name
            if p.exists() and path.exists() and path.samefile(p):
                fail('A configured project input aliases a reserved partition file.')


def read(path, limit=MAX_CORPUS):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        fail('A partition file is missing, unsafe or too large. Restore the original project files.')
    try:
        return path.read_bytes()
    except OSError:
        fail('Could not read a partition file. Restore the original project files.')


def parse(raw, label):
    """Strict CPS, identity NFC+lower as in Corpus_Validator. Never echo reserved entries."""
    if len(raw) > MAX_CORPUS:
        fail(f'{label}: corpus exceeds the 2.5 MB limit.', 422)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError:
        fail(f'{label}: invalid UTF-8.', 422)
    entries = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        fields = line.split('\t')
        if len(fields) != 2 or not all(f.strip() for f in fields):
            fail(f'{label}: invalid CPS entry (expected word, tab, phoneme tokens).', 422)
        word = unicodedata.normalize('NFC', fields[0].strip())
        key = unicodedata.normalize('NFC', word.lower())
        phones = [unicodedata.normalize('NFC', p) for p in fields[1].split()]
        if any(c.isspace() or unicodedata.category(c).startswith('C') for c in word+''.join(phones)):
            fail(f'{label}: invalid characters in an entry.', 422)
        if key in entries:
            fail(f'{label}: duplicate spellings after normalization. Resolve duplicates before continuing.', 422)
        entries[key] = (word, phones)
    if not entries:
        fail(f'{label}: no GOLD entries.', 422)
    return entries


def inventories(w):
    settings, paths = load_project(w.project_file)
    g = set(read_inventory(paths['GRAPHEMES_FILE'], 'Graphemes.grp', single_character=True))
    p = set(read_inventory(paths['PHONEMES_FILE'], 'Phonemes.phn'))
    return g, p, settings['EMPTY_SYMBOL']


def validate_inventory(entries, label, inventory):
    g, p, empty = inventory
    if any(set(word)-g or set(phones)-p or empty in phones for word, phones in entries.values()):
        fail(f'{label}: entries do not match the saved grapheme/phoneme inventories.', 422)


def disjoint(train, dev, test):
    if train.keys() & dev.keys() or train.keys() & test.keys() or dev.keys() & test.keys():
        fail('TRAIN, DEVELOPMENT and TEST must have disjoint normalized spellings. Reserved entries are not displayed.', 422)


def encoded(entries, keys):
    return ''.join(entries[k][0]+'\t'+' '.join(entries[k][1])+'\n' for k in keys).encode('utf-8')


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2)+'\n').encode('utf-8')


def atomic(path, raw, *, exclusive=False):
    fd, tmp = tempfile.mkstemp(prefix='.partition-write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if exclusive:
            os.link(tmp, path)  # cannot overwrite even if a file appeared after preview
        else:
            os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def sync_dir(path):
    # Directory fsync is supported on Linux; tolerate unsupported filesystems.
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def metadata(w):
    if not present(w):
        return None
    if os.path.lexists(directory(w)/JOURNAL):
        fail('Partition setup was interrupted. Restart SweetG2P to recover, or restore the original project backup.')
    try:
        m = json.loads(read(directory(w)/META, MAX_META))
        if (m['schema'] != 1 or not isinstance(m['id'], str) or
                m['id'] != marker(w) or m['method'] not in ('split', 'import') or not isinstance(m['evaluations'], list) or
                not isinstance(m['reveals'], list) or not isinstance(m['systems'], dict)):
            raise ValueError()
        for name in (DEV, TEST):
            h = m['frozen'][name]
            if not isinstance(h['sha256'], str) or type(h['count']) is not int or h['count'] < 1:
                raise ValueError()
        if m['method'] == 'split':
            # The backup is deliberately NOT a normal input.
            if sha(read(directory(w)/BACKUP)) != m['original_sha256']:
                fail('Original corpus backup is missing or changed. Restore the original backup.')
        return m
    except (KeyError, TypeError, ValueError, UnicodeError):
        fail('Partition metadata is missing or invalid. Restore the original project files.')


def identity(w):
    return metadata(w)['id'] if present(w) else None


def frozen(w, m):
    result = []
    for name, label in ((DEV, 'DEVELOPMENT'), (TEST, 'TEST')):
        raw = read(directory(w)/name)
        if sha(raw) != m['frozen'][name]['sha256']:
            fail(f'{name} changed outside SweetG2P. Restore the originally frozen file.')
        records = parse(raw, label)
        if len(records) != m['frozen'][name]['count']:
            fail('Frozen partition count does not match its metadata.')
        result.append(records)
    return result


def check(w, proposed=None):
    """Fail closed for any training operation; proposed TRAIN may repair a bad edit."""
    m = metadata(w)
    if m is None:
        return None
    dev, test = frozen(w, m)
    train = parse(w.locate('corpus').read_bytes() if proposed is None else proposed, 'TRAIN')
    disjoint(train, dev, test)
    return m, train, dev, test


def em_folder(w):
    settings, _ = load_project(w.project_file)
    return project_path(w.base, settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')


def model_available(w):
    return (em_folder(w)/'learned_mappings.csv').is_file()


def model_safe(w, m=None):
    if not present(w) or not model_available(w):
        return True
    m = m or metadata(w)
    # Official training provenance is the corpus byte digest. An earlier
    # approved TRAIN is still legitimate even after TRAIN grows.
    meta = w._em_metadata()
    return bool(meta and meta.get('corpus_sha256') in m.get('approved_train_sha256', []))


def approve_train(w):
    """Record the exact corpus used by an official training invocation."""
    state = check(w)
    if state is None:
        return
    m = state[0]
    h = sha(w.locate('corpus').read_bytes())
    if h not in m['approved_train_sha256']:
        m['approved_train_sha256'].append(h)
        save_meta(w, m)


def save_meta(w, m):
    raw = json_bytes(m)
    if len(raw) > MAX_META:
        fail('Partition history exceeds the safe metadata limit. No new record was saved.')
    atomic(directory(w)/META, raw)


def ensure_new(w):
    if present(w):
        fail('Partitions or reserved files already exist. They cannot be replaced or reshuffled.')
    protect_paths(w, w.paths())


def split_block_reason(w):
    # Preserve the existing policy and its short-circuit order. Report the first
    # actual blocker instead of implying that development has always occurred.
    if model_available(w):
        return 'A trained EM model already exists.'
    # Conservative: categories and other active instructions also mean work has begun.
    if any(line.split('#',1)[0].strip() for line in w.locate('rules').read_text(encoding='utf-8-sig').splitlines()):
        return 'Rulipop already contains active instructions.'
    if any(line.split('#',1)[0].strip() for line in w.locate('exceptions').read_text(encoding='utf-8-sig').splitlines()):
        return 'The lexical exceptions file already contains active entries.'
    # A prior nonempty evaluation is evidence of development/inspection.
    if any(row.get('coverage', 0) for row in w.history()):
        return 'A previous rule evaluation recorded nonzero coverage.'
    return None


def split_allowed(w):
    return split_block_reason(w) is None


def plan(w, method, train_percent, dev_percent, seed, dev_text, test_text):
    ensure_new(w)
    train_path = w.locate('corpus')
    project_root = directory(w).parent if directory(w).name == 'project' else directory(w)
    if not train_path.is_relative_to(project_root):
        fail('Partition setup requires TRAIN inside the project folder.')
    raw = read(train_path)
    source = parse(raw, 'TRAIN' if method == 'import' else 'Source corpus')
    inventory = inventories(w)
    validate_inventory(source, 'TRAIN' if method == 'import' else 'Source corpus', inventory)
    if method == 'split':
        if not split_allowed(w):
            fail('This project already contains development evidence. Import genuinely independent evaluation partitions instead.')
        if not (1 <= train_percent <= 98 and 1 <= dev_percent <= 98 and train_percent+dev_percent < 100):
            fail('Enter positive percentages totaling 100%.', 422)
        keys = sorted(source)
        random.Random(seed).shuffle(keys)
        n = len(keys)
        # Floor both reserved sizes, keep remainder in TRAIN. No hidden
        # reallocation, even for small corpora.
        d = n*dev_percent//100
        t = n*(100-train_percent-dev_percent)//100
        if not d or not t or n-d-t < 1:
            fail('The selected proportions give an empty partition. Use more words or adjust the percentages.', 422)
        # Retain source order within each group; deterministic membership
        # independent of original order, with exact source archived.
        dev_keys, test_keys = set(keys[:d]), set(keys[d:d+t])
        new_raw = encoded(source, (k for k in source if k not in dev_keys|test_keys))
        dev_raw = encoded(source, (k for k in source if k in dev_keys))
        test_raw = encoded(source, (k for k in source if k in test_keys))
    else:
        new_raw, dev_raw, test_raw = raw, dev_text.encode('utf-8'), test_text.encode('utf-8')
        # Do not accept an old EM model trained on an unidentified corpus.
        # Model-free tooling remains available after project configuration import.
        if model_available(w):
            meta = w._em_metadata()
            if not meta or meta.get('corpus_sha256') != sha(raw):
                fail('The existing EM model cannot be verified against current TRAIN. Use a copy without that model, or retrain on the independent TRAIN before importing.')
    train, dev, test = (parse(data, label) for data, label in zip(
        (new_raw, dev_raw, test_raw), ('TRAIN', 'DEVELOPMENT', 'TEST')))
    for entries, label in ((train,'TRAIN'), (dev,'DEVELOPMENT'), (test,'TEST')):
        validate_inventory(entries, label, inventory)
    disjoint(train, dev, test)
    preview = {'method':method, 'train':len(train), 'dev':len(dev), 'test':len(test),
               'source_sha256':sha(raw), 'seed':seed if method == 'split' else None}
    preview['token'] = sha(json_bytes([preview, sha(new_raw), sha(dev_raw), sha(test_raw)]))
    return preview, raw, new_raw, dev_raw, test_raw


def recover(w):
    """Complete or roll back a pending setup without overwriting unrelated edits."""
    root = directory(w)
    journal = root/JOURNAL
    if not os.path.lexists(journal):
        return
    if journal.is_symlink() or not journal.is_dir():
        fail('Unsafe partition transaction. Restore the original project files.')
    manifest = journal/'manifest.json'
    if not manifest.is_file():
        # Manifest is fsynced BEFORE publishing any file.
        shutil.rmtree(journal)
        return
    try:
        data = json.loads(read(manifest, MAX_META))
        before = read(journal/'original')
        after = read(journal/'train')
        train = w.locate('corpus')
        project_root = root.parent if root.name == 'project' else root
        if not train.is_relative_to(project_root):
            fail('Unsafe partition recovery path. Restore the original project files.')
        files = data['files']
        if not set(files) <= set(NAMES) or sha(before) != data['before'] or sha(after) != data['after']:
            raise ValueError()
        expected = {name: sha(read(journal/name, MAX_META)) for name in files}
        current = sha(read(train))
        config_before, config_after = read(journal/'config.before'), read(journal/'config.after')
        config_current = sha(read(w.project_file))
        if sha(config_before)!=data['config_before'] or sha(config_after)!=data['config_after']:
            raise ValueError()
        complete = current == data['after'] and config_current == data['config_after'] and all(
            (root/name).is_file() and not (root/name).is_symlink() and sha(read(root/name, MAX_META)) == h
            for name,h in expected.items())
        if not complete:
            if current not in (data['before'], data['after']) or config_current not in (data['config_before'],data['config_after']):
                fail('TRAIN changed during interrupted setup. Restore the original project backup.')
            for name, h in expected.items():
                dest = root/name
                if os.path.lexists(dest) and sha(read(dest, MAX_META)) != h:
                    fail('A reserved file changed during setup. Restore the original project backup.')
            if current != data['before']:
                atomic(train, before)
            if config_current != data['config_before']:
                atomic(w.project_file, config_before)
            for name in expected:
                (root/name).unlink(missing_ok=True)
        shutil.rmtree(journal)
        sync_dir(root)
    except (OSError, ValueError, KeyError, TypeError):
        fail('Could not recover partition setup safely. Restore the original project backup.')


def install(w, method, train_percent, dev_percent, seed, dev_text, test_text, token):
    with w.lock:
        summary, original, train, dev, test = plan(w,method,train_percent,dev_percent,seed,dev_text,test_text)
        if token != summary['token']:
            fail('Saved inputs or partition choices changed. Preview again.')
        m = {'schema':1, 'id':uuid.uuid4().hex, 'created_at':now(), 'method':method,
             'seed':summary['seed'], 'initial_train_count':summary['train'],
             'original_sha256':sha(original), 'approved_train_sha256':[sha(train)],
             'percentages': [train_percent,dev_percent,100-train_percent-dev_percent] if method=='split' else None,
             'frozen':{DEV:{'sha256':sha(dev),'count':summary['dev']},
                       TEST:{'sha256':sha(test),'count':summary['test']}},
             'evaluations':[], 'reveals':[], 'systems':{}}
        files = {DEV:dev, TEST:test, META:json_bytes(m)}
        if method == 'split':
            files[BACKUP] = original
        root = directory(w)
        config_before = read(w.project_file)
        config_after = config_before.rstrip(b'\r\n') + b'\n\n' + (MARKER+m['id']+'\n').encode('ascii')
        journal = root/JOURNAL
        journal.mkdir()
        try:
            atomic(journal/'original', original)
            atomic(journal/'train', train)
            atomic(journal/'config.before', config_before)
            atomic(journal/'config.after', config_after)
            for name, raw in files.items():
                atomic(journal/name, raw)
            atomic(journal/'manifest.json', json_bytes({'before':sha(original),'after':sha(train),'files':list(files),'config_before':sha(config_before),'config_after':sha(config_after)}))
            if sha(read(w.locate('corpus'))) != sha(original) or sha(read(w.project_file)) != sha(config_before):
                fail('TRAIN changed during setup. No partition files were published.')
            for name, raw in files.items():
                atomic(root/name, raw, exclusive=True)
            if train != original:
                atomic(w.locate('corpus'), train)
            atomic(w.project_file, config_after)
            recover(w)
        except Exception:
            # If external edits make rollback unsafe, retain journal and block
            # normal operations until manual recovery instead of overwriting them.
            recover(w)
            raise
        w._last = None
        return {'ok':True, 'id':m['id']}


def fingerprint(w):
    settings, _ = load_project(w.project_file)
    # Engine-relevant inputs only; renaming a project or changing EM settings
    # does not change the deterministic G2P system. Raw hashes preserve comments too.
    inputs = {key:sha(w.locate(key).read_bytes()) for key in ('rules','graphemes','phonemes','exceptions')}
    inputs['empty_symbol'] = settings['EMPTY_SYMBOL']
    from sweetg2p.paths import CORE_ROOT as core
    for rel in ('003_G2P_Rule_Format/Rule_Parser.py','004_G2P_Rule_Engine/G2P_Engine.py'):
        inputs[rel] = sha((core/rel).read_bytes())
    return sha(json_bytes(inputs)), inputs


def status(w):
    if not present(w):
        try:
            reason=split_block_reason(w)
            if reason is not None:
                reason += (' Partitioning the existing corpus now could introduce data leakage. '
                           'Import independent evaluation partitions instead.')
        except (HTTPException,OSError,ValueError,UnicodeError,KeyError):
            reason=('SweetG2P could not verify the saved project files or development history. '
                    'Check the project files and reopen Corpus Partitioning.')
        return {'present':False, 'valid':True, 'split_allowed':reason is None,
                'split_block_reason':reason}
    try:
        m, train, dev, test = check(w)
        system, _ = fingerprint(w)
        return {'present':True,'valid':True,'id':m['id'],'method':m['method'],
                'train':len(train),'dev':len(dev),'test':len(test),'created_at':m['created_at'],
                'system':system, 'evaluations':m['evaluations'],'reveals':m['reveals'],
                'model_safe':model_safe(w,m)}
    except (HTTPException, OSError, ValueError, TypeError, KeyError) as exc:
        return {'present':True,'valid':False,'message':exc.detail if isinstance(exc,HTTPException) else
                'Partition state is invalid. Restore the original project files.'}


def evaluate(w, target, confirmed, evaluation_id=None, *, reveal=False, expected_system=None):
    from sweetg2p.server import decorate, metrics_for
    with w.lock:
        started=perf_counter()
        state = check(w)
        if state is None:
            fail('Create evaluation partitions first.')
        m, train, dev, test = state
        if (target == 'test' or reveal) and not confirmed:
            fail('Explicit confirmation is required.', 422)
        current, inputs = fingerprint(w)
        if target == 'test' and expected_system != current:
            fail('Saved system changed or was not confirmed. Refresh Generalization Assessment before evaluating TEST.')
        if reveal:
            record = next((r for r in m['evaluations'] if r['id']==evaluation_id and r['partition']=='dev'), None)
            if target != 'dev' or not record or record['system'] != current:
                fail('Run a new DEVELOPMENT evaluation with the saved system before revealing its errors.')
        selected = dev if target == 'dev' else test
        validate_inventory(selected, 'DEVELOPMENT' if target=='dev' else 'TEST', inventories(w))
        engine, _ = w._fresh_engine(w.locate('rules').read_text(encoding='utf-8-sig'))
        if engine is None:
            fail('Saved Rulipop or lexical exceptions are invalid. Fix them before evaluating.', 422)
        rows = []
        for word, gold in selected.values():
            row = engine.transcribe(word)
            row['reference'] = gold
            row['edits'] = edit_distance(row['phonemes'], gold) if row['status']=='OK' else None
            rows.append(row)
        decorate(rows)
        metrics = metrics_for(rows)
        if fingerprint(w)[0] != current or check(w)[0] != m:
            fail('Saved system or partition metadata changed during evaluation. Run again.')
        if reveal:
            if record['metrics'] != metrics:
                fail('Evaluation no longer reproduces the recorded metrics.')
            # Persist the disclosure before returning any reserved entries.
            m['reveals'].append({'evaluation_id':evaluation_id,'date':now(),'system':current})
            save_meta(w,m)
            return {'errors':[{'word':r['word'],'reference':r['reference'],'phonemes':r['phonemes'],
                               'status':r['assessment'],'edits':r['edits']}
                              for r in rows if r['status']!='OK' or r['edits']!=0]}
        record = {'id':uuid.uuid4().hex,'date':now(),'partition':target,'system':current,
                  'partition_sha256':m['frozen'][DEV if target=='dev' else TEST]['sha256'],
                  'metrics':metrics,'elapsed_seconds':round(perf_counter()-started,3)}
        m['systems'][current] = inputs
        m['evaluations'].append(record)
        save_meta(w,m)
        return {'evaluation':record}
