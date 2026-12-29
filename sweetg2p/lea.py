"""Evidence and verified selection for the Lexical Exception Assistant."""
from collections import Counter, defaultdict
from contextlib import contextmanager
import csv
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid
from .maintenance import counts, signature, without
from .rda_parallel import compile_snapshot
from .rule_discovery import _one_gap_candidates
from G2P_Engine import RuleEngine, load_lexicon


def measure(engine, entries, rows):
    return dict(counts(engine, rows, entries), exceptions=len(engine.lexicon))


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def inputs(w):
    from .server import project_path
    folder = project_path(w.base, w.settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')
    hashes = w.unused_input_hashes()
    for path in (folder/'learned_mappings.csv', folder/'training_config.json',
                 w._em_semantic_file(), w.locate('em_cfg')):
        hashes[path.name] = fingerprint(path.read_bytes()) if path.is_file() else ''
    return hashes


def mappings(w):
    from .server import project_path
    from .partitions import model_safe
    if not model_safe(w):
        return {}
    meta = w._em_metadata()
    if not meta or not w._em_is_current(meta):
        return {}
    folder = project_path(w.base, w.settings['EM_RESULTS_DIR'], 'EM_RESULTS_DIR')
    try:
        with (folder/'learned_mappings.csv').open(encoding='utf-8-sig') as f:
            return {(r['entrada'], r['salida']): float(r['p_final'])
                    for r in csv.DictReader(f) if 0 <= float(r['p_final']) <= 1}
    except (OSError, ValueError, KeyError, TypeError, csv.Error):
        return {}


def probes(w, budget, tick, cancelled, engine, source, entries, rows):
    from .server import RuleDiscoveryRequest
    evidence = defaultdict(list)
    summary = []
    for name, run, params in [
        ('RDA', w.discover_rules, RuleDiscoveryRequest(mode='extended', max_candidates=budget,
                                                       include_singletons=True).model_dump()),
        ('RRA', w.refine_rules, dict(max_candidates=budget))]:
        def progress(phase, done=0, total=0):
            tick(name+' '+phase, done, total)
        r = run(on_progress=progress, cancelled=cancelled, search=params)
        summary.append(f"{name} {r['tested']} tested / {r['generated']} generated")
        for i,c in enumerate(r['candidates'],1):
            if cancelled and cancelled():raise InterruptedError('Cancelled')
            if not c['gain']:
                continue
            adverse = sum(c.get(k,0) for k in ('regressions','new_incorrect','lost_covered',
                                               'new_conflicts','phoneme_worsened_words'))
            change = c.get('rule') or c['replacement']
            if name == 'RRA':
                change = 'L'+str(c['line'])+' → '+change
            improved = {x['word'] for x in c['examples'] if x['after']==x['gold'] and x['before']!=x['gold']}
            # Discovery truncates its displayed examples. Recover omitted gains before classification.
            if name=='RDA' and len(improved)<c['gain']:
                trial=compile_snapshot(engine,source.rstrip()+'\n'+change+'\n')
                if trial:
                    for (word,gold,_),row in zip(entries,rows):
                        if row['status']=='OK' and row['phonemes']==gold:continue
                        p=trial.transcribe(word)
                        if p['status']=='OK' and p['phonemes']==gold:improved.add(word)
            for word in improved:
                evidence[word].append(dict(tool=name,change=change,gain=len(improved),
                    harmful=bool(adverse),regressions=c['regressions']))
    return evidence, summary


def contexts(word, pos, size):
    left, right = '['+word[:pos], word[pos+size:]+']'
    for n,m in ((1,0),(0,1),(1,1),(2,0),(0,2),(1,2),(2,1)):
        if len(left)>=n and len(right)>=m:
            yield (left[-n:] if n else '', right[:m])


def classify(engine, entries, rows, report, em, probes_by_word, tick, valid):
    # Index attested trace segments only in exact, unambiguous reference words.
    index = defaultdict(dict)
    freq = Counter(w for w,_,_ in entries)
    for (word,gold,_),p in zip(entries,rows):
        if freq[word]!=1 or p['status']!='OK' or p['phonemes']!=gold:
            continue
        for t in p['trace']:
            for l,r in contexts(word,t['position'],len(t['input'])):
                key = t['input'],l,r
                index[key].setdefault(word,set()).add(tuple(t['output']))
    items = report['candidates']
    report['candidates'] = []
    report['other'] = []
    # Independent evidence of a shared unresolved mapping argues for rule work.
    rows_by_word = {w:p for (w,_,_),p in zip(entries,rows)}
    gold_by_word = {w:" ".join(g or []) for w,g,_ in entries}
    gaps = {}
    support = defaultdict(set)
    for i,c in enumerate(items,1):
        tick('mapping',i,len(items))
        word = c['word']
        gaps[word] = sorted(_one_gap_candidates(engine,word,c['gold'].split(),4,4))
        for mapping,pos in gaps[word]:
            support[mapping].add(word)
    for i,c in enumerate(items,1):
        tick('context',i,len(items))
        word = c['word']
        attempts = sorted(probes_by_word[word],key=lambda a:(a['harmful'],-a['gain']))
        c['attempts'] = attempts[:4]
        solutions = [a for a in attempts if not a['harmful'] and a['gain']>1]
        options = []
        for (x,y),pos in gaps[word]:
            for l,r in contexts(word,pos,len(x)):
                peers = index.get((x,l,r),{})
                votes = Counter(next(iter(v)) for v in peers.values() if len(v)==1)
                if not votes or len(votes)!=1 or y in votes:
                    continue
                dominant,n = votes.most_common(1)[0]
                if n!=len(peers):
                    continue
                # Demand a measured divergence at this exact trace position.
                trace_match = any(t['input']==x and t['position']==pos and
                                  tuple(t['output'])==dominant for t in rows_by_word[word]['trace'])
                options.append(((trace_match,min(n,4),len(l)+len(r),n),x,y,l,r,dominant,peers))
        level = 'Insufficient evidence'
        reason = 'No consistent comparable pattern established.'
        if options:
            (matched,_,_,n),x,y,l,r,dom,peers = max(options,key=lambda o:o[0])
            target = ' '.join(y) or engine.compiled['empty_symbol']
            normal = ' '.join(dom) or engine.compiled['empty_symbol']
            c.update(pattern=f'{x} / {l} _ {r}', expected=target, typical=normal,
                     peers=[[p,gold_by_word[p]] for p in sorted(peers)],
                     em=em.get((x,target)), typical_em=em.get((x,normal)))
            shared = len(support[x,y])>1
            contrary_em = (c['em'] is not None and c['typical_em'] is not None and c['em']>=c['typical_em'])
            if n>=2:
                level = 'Possible candidate'
                reason = 'Comparable exact words agree. The inferred mapping needs review.'
            if contrary_em and n>=2:
                reason = 'Comparable words agree, but EM does not favor their mapping over the inferred alternative.'
            if shared:
                reason = 'Other unresolved words share this mapping hypothesis. Investigate a rule first.'
                level = 'Insufficient evidence'
            elif valid and matched and not contrary_em and n>=4 and any(a['harmful'] for a in attempts) and not any(
                    not a['harmful'] for a in attempts):
                level = 'Strong candidate'
                reason = 'Consistent peers and an observed adverse effect from a tested rule solution.'
        if solutions:
            level = 'Rule-based solution'
            reason = 'Review '+solutions[0]['tool']+' first. A tested change improved multiple words without measured harm.'
        c.update(level=level,reason=reason)
        report['candidates' if level in ('Strong candidate','Possible candidate') else 'other'].append(c)
    report['candidates'].sort(key=lambda c:(c['level']!='Strong candidate',c['word']))


def detect(engine, entries, rows, source, tick):
    uses = defaultdict(set)
    refs = defaultdict(list)
    for (word,gold,line),p in zip(entries,rows):
        refs[word].append((gold,line,p))
        for t in p['trace']:
            uses[t['line']].add(word)
    candidates,review = [],[]
    for i,r in enumerate(engine.mapping_rules,1):
        tick('detect',i,len(engine.mapping_rules))
        line = r['line']
        if len(uses[line])!=1:
            continue
        word, = uses[line]
        left,right = r['left'],r['right']
        anchored = (left and right and left[0]['value']=='START' and right[-1]['value']=='END'
                    and left[0]['type']==right[-1]['type']=='boundary'
                    and all(a['type']=='literal' for a in left[1:]+right[:-1]))
        if not anchored:
            if r['input']==word:
                review.append(dict(word=word,reason='Unanchored spelling may extend to other words.',rule=source.splitlines()[line-1]))
            continue
        gold,n,p = refs[word][0]
        if len(refs[word])!=1 or not gold or word in engine.lexicon or p['status']!='OK' or p['phonemes']!=gold:
            review.append(dict(word=word,reason='Requires one exact GOLD pronunciation.'))
            continue
        if signature(without(engine,line).transcribe(word))==signature(p):
            continue
        candidates.append(dict(word=word,line=line,rule=source.splitlines()[line-1],
            gold=' '.join(gold),entry=word+'\t'+' '.join(gold),level='Migration candidate',
            reason='Both word boundaries fixed. One distinct GOLD word depends on this rule.'))
    duplicate = Counter(c['word'] for c in candidates)
    return dict(lexical_version=1,candidates=[c for c in candidates if duplicate[c['word']]==1],
                other=[],blocked=review+[dict(word=k,reason='Multiple dependent rules for one spelling.')
                                        for k,v in duplicate.items() if v>1],total=len(entries))


def run(w, strategy, budget, progress, cancelled):
    from .server import read_words
    def tick(phase,done,total):
        if cancelled and cancelled():raise InterruptedError('Cancelled')
        if progress:progress(phase,done,total)
    with w.lock:
        before = inputs(w)
        entries = read_words(w.locate('corpus'),None)
        source = w.locate('rules').read_text(encoding='utf-8-sig')
        engine = w._fresh_engine(source)[0]
        if not engine or not 1<=len(entries)<=4000:
            raise ValueError('Requires valid rules, exceptions and 1–4000 entries.')
        rows = []
        for i,(word,g,_) in enumerate(entries,1):
            tick('prepare',i,len(entries))
            rows.append(engine.transcribe(word))
        valid = all(g and all(t in engine.phonemes for t in g) for _,g,_ in entries)
        if strategy=='migration':
            if not valid:raise ValueError('Complete valid GOLD first.')
            report = detect(engine,entries,rows,source,tick)
        else:
            report = w.lexical_exception_analysis(lambda p,d,t:tick('audit',d,t),cancelled)
            evidence,summary = defaultdict(list),[]
            if valid and report['candidates']:
                evidence,summary = probes(w,budget,tick,cancelled,engine,source,entries,rows)
            em = mappings(w)
            report.update(search_summary=summary,em_available=bool(em),valid_gold=bool(valid))
            classify(engine,entries,rows,report,em,evidence,tick,valid)
        if before!=inputs(w):raise ValueError('Inputs changed. Analyze again.')
        report.update(strategy=strategy,token=uuid.uuid4().hex, input_hashes=before,
                      baseline=measure(engine,entries,rows) if valid else None)
        w._lea_reports[strategy]=report
        return report


def preview(w, strategy, token, words):
    from .server import read_words
    report = w._lea_reports.get(strategy)
    if not report or token!=report['token'] or inputs(w)!=report['input_hashes']:
        raise ValueError('Inputs or session changed. Analyze again.')
    chosen = [c for c in report['candidates'] if c['word'] in words]
    if not words or len(chosen)!=len(words) or len(set(words))!=len(words):
        raise ValueError('Choose verified candidates from this analysis.')
    migration = strategy=='migration'
    original = {k:w.locate(k).read_bytes().decode('utf8') for k in ('rules','exceptions')}
    lines = original['rules'].removeprefix('\ufeff').splitlines(keepends=True)
    if migration:
        for c in chosen:
            i = c['line']-1
            raw = lines[i].rstrip('\r\n')
            if raw!=c['rule']:raise ValueError('Rule changed.')
            lines[i] = '# '+raw+' # LEA: Migrated to lexical exceptions'+lines[i][len(raw):]
    rules = ('\ufeff' if original['rules'].startswith('\ufeff') else '')+''.join(lines)
    lex = original['exceptions']
    nl = '\r\n' if '\r\n' in lex else '\n'
    additions = nl.join(c['entry'] for c in chosen)+nl
    lex += (nl if lex and not lex.endswith(('\n','\r')) else '')+additions
    engine = w._fresh_engine(original['rules'].removeprefix('\ufeff'))[0]
    trial = w._fresh_engine(rules.removeprefix('\ufeff'))[0]
    if not trial:raise ValueError('Revised rules did not compile.')
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)/'review.lst'
        path.write_bytes(lex.encode())
        mapping,locations,errors = load_lexicon(path,trial.alphabet,trial.phonemes,trial.compiled['empty_symbol'])
    if any(e['severity']=='ERROR' for e in errors) or len(mapping)!=len(engine.lexicon)+len(chosen):
        raise ValueError('Exception validation failed.')
    trial = RuleEngine(trial.compiled,mapping,locations)
    entries = read_words(w.locate('corpus'),None)
    rows = []
    for word,g,_ in entries:
        p = trial.transcribe(word)
        rows.append(p)
        if word in words and (p['source']!='lexicon' or p['status']!='OK' or p['phonemes']!=g):
            raise ValueError('Exception verification failed for '+word)
        if migration or word not in words:
            if signature(p)!=signature(engine.transcribe(word)):
                raise ValueError('Unexpected change for '+word)
    if inputs(w)!=report['input_hashes']:raise ValueError('Project changed during verification.')
    result = dict(after=measure(trial,entries,rows) if report['baseline'] else None,
                  additions=additions,verified=len(rows))
    if migration:
        result.update(rules=rules,exceptions=lex)
        result['confirmation']=fingerprint(json.dumps([token,words,rules,lex]).encode())
    return result


def journal(w):
    return Path.home()/'.sweetg2p'/'lea'/fingerprint(os.fsencode(w.project_file))


def sync_dir(path):
    if os.name=='posix':
        fd=os.open(path,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)


def install(path, data):
    fd,tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():os.chmod(tmp,path.stat().st_mode & 0o777)
        os.replace(tmp,path)
        sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def transaction_lock(w):
    root=journal(w)
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (root/'migration.lock').open('a+b') as guard:
        if os.name=='posix':
            import fcntl
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        elif os.name=='nt':
            import msvcrt
            guard.seek(0)
            msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
        yield


def recover(w):
    if (journal(w)/'pending.json').exists():
        with transaction_lock(w):
            _recover(w)


def _recover(w):
    root=journal(w)
    pending=root/'pending.json'
    if not pending.exists():return
    record=json.loads(pending.read_text(encoding="utf-8"))
    originals={}
    for key in ('rules','exceptions'):
        path=w.locate(key)
        old=(root/record['id']/key).read_bytes()
        hashes=record[key]
        if (str(path)!=hashes['path'] or fingerprint(old)!=hashes['before'] or
                fingerprint(path.read_bytes()) not in (hashes['before'],hashes['after'])):
            raise ValueError('External changes during migration. Review backups at '+str(root))
        originals[path]=old
    for path,old in originals.items():
        if path.read_bytes()!=old:install(path,old)
    pending.unlink()
    sync_dir(root)


def commit(w, token, words, confirmation):
    with transaction_lock(w):
        return _commit(w,token,words,confirmation)


def _commit(w, token, words, confirmation):
    result=preview(w,'migration',token,words)
    if confirmation!=result['confirmation']:raise ValueError('Preview and confirm the current selection.')
    if len({w.locate(k) for k in ('rules','exceptions')})!=2:
        raise ValueError('Separate files required for migration.')
    root=journal(w)
    transaction=uuid.uuid4().hex
    folder=root/transaction
    folder.mkdir(mode=0o700,parents=True)
    pending=root/'pending.json'
    if pending.exists():raise ValueError('Restart to recover the previous migration.')
    record={'id':transaction}
    keys=('exceptions','rules')
    for k in keys:
        path=w.locate(k)
        old=path.read_bytes()
        new=result[k].encode()
        if len(new)>2500000:raise ValueError('Revised file exceeds editor limit.')
        install(folder/k,old)
        record[k]=dict(path=str(path),before=fingerprint(old),after=fingerprint(new))
    sync_dir(root)
    expected=w._lea_reports['migration']['input_hashes']
    if inputs(w)!=expected:raise ValueError('Files changed. Analyze again.')
    manifest=json.dumps(record).encode()
    install(folder/'manifest.json',manifest)
    install(pending,manifest)
    try:
        for k in keys:
            path=w.locate(k)
            if fingerprint(path.read_bytes())!=record[k]['before']:raise ValueError('File changed.')
            install(path,result[k].encode())
        if any(w.locate(k).read_bytes()!=result[k].encode() for k in keys):
            raise ValueError('Could not verify saved files.')
        if any(v!=expected[k] for k,v in inputs(w).items() if k not in keys):
            raise ValueError('GOLD or project configuration changed.')
        pending.unlink()
    except Exception:
        _recover(w)
        raise
    w._last=None
    w._lea_reports.clear()
    sync_dir(root)
    return dict(backup=str(folder),migrated=len(words))
