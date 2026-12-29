"""Explicit, jointly measured RRA replacements. No writes in this module."""
from sweetg2p.rule_discovery import phoneme_distance


def build_source(source, replacements, *, line_map=None):
    lines=source.splitlines()
    chosen={}
    for r in replacements:
        n=r['line']
        if n in chosen:
            raise ValueError('Select only one replacement per original line.')
        if not 1<=n<=len(lines) or lines[n-1]!=r['original']:
            raise ValueError('Original rule no longer matches its recorded line.')
        if len(r['replacement'].splitlines())!=1 or any(c in r['replacement'] for c in '\r\n') or not r['replacement'].split('#',1)[0].strip():
            raise ValueError('Replacement must be one active instruction.')
        chosen[n]=r
    out=[]; new_lines={}
    for n,line in enumerate(lines,1):
        if n not in chosen:
            out.append(line)
            if line_map is not None:line_map[n]=len(out)
            continue
        r=chosen[n]
        if out and out[-1].strip():out.append('')
        label='Context Generalization' if r['kind']=='generalization' else 'Standard Refinement'
        out.append(f'# {line.strip()} # Replaced by RRA — {label}')
        out.append(r['replacement']);new_lines[n]=len(out)
        if n<len(lines) and lines[n].strip():out.append('')
    return '\n'.join(out)+ ('\n' if source.endswith('\n') else ''),new_lines


def measure(engine,trial,entries,replacements,new_lines,*,cancelled=None,rows=None):
    from G2P_Engine import context_matches
    old_rules={r['line']:r for r in engine.mapping_rules}; new_rules={r['line']:r for r in trial.mapping_rules}
    if len(old_rules)!=len(new_rules):raise ValueError('The number of MAP rules must remain unchanged.')
    for r in replacements:
        old=old_rules.get(r['line']); new=new_rules.get(new_lines[r['line']])
        if not old or not new or old['input']!=new['input']:
            raise ValueError('Replacement must preserve the original MAP input.')
        if r['kind']=='generalization' and (old['output']!=new['output'] or not trial.more_specific({**old,'line':-1},new)):
            raise ValueError('Generalization must strictly broaden the original context and preserve its output.')
        if r['kind']=='output' and (old['left']!=new['left'] or old['right']!=new['right'] or old['output']==new['output']):
            raise ValueError('Output refinement must change only the output.')
        if r['kind']=='context' and (old['output']!=new['output'] or not trial.more_specific(new,{**old,'line':-1})):
            raise ValueError('Context refinement must strictly specialize the original context.')
    def counts():return dict(total=len(entries),correct=0,complete=0,conflicts=0,uncovered=0,phoneme_errors=0,gold_phonemes=0)
    before,after=counts(),counts();metrics=dict(gain=0,regressions=0,lost_covered=0,new_incorrect=0,phoneme_errors_reduced=0,phoneme_worsened_words=0,other_changed_words=0)
    evidence={r['line']:set() for r in replacements if r['kind']=='generalization'}; examples=[]
    novel_mapping={line:False for line in evidence}
    for idx,(word,gold,_) in enumerate(entries):
        if cancelled and cancelled():raise InterruptedError('Analysis cancelled.')
        a,b=(engine.transcribe(word),trial.transcribe(word)) if rows is None else (rows[0][idx],rows[1][idx])
        d=[]
        for p,c in ((a,before),(b,after)):
            complete=p['status']=='OK';dist=phoneme_distance(p['phonemes'],gold) if complete else None;d.append(dist)
            c['correct']+=dist==0;c['complete']+=complete;c['conflicts']+=p['status']=='CONFLICT';c['uncovered']+=p['status']=='UNCOVERED'
            if complete:c['phoneme_errors']+=dist;c['gold_phonemes']+=len(gold)
        x,y=d;delta=x-y if x is not None and y is not None else 0
        changed=a['status']!=b['status'] or a['phonemes']!=b['phonemes']
        metrics['gain']+=y==0 and x!=0;metrics['regressions']+=x==0 and y!=0;metrics['lost_covered']+=x is not None and y is None;metrics['new_incorrect']+=x is None and y is not None and y!=0
        metrics['phoneme_errors_reduced']+=delta;metrics['phoneme_worsened_words']+=delta<0;metrics['other_changed_words']+=changed and y!=0 and delta<=0
        if changed:examples.append(dict(word=word,gold=' '.join(gold),before=' '.join(a['phonemes']) if x is not None else a['status'],after=' '.join(b['phonemes']) if y is not None else b['status']))
        if y==0:
            for line,words in evidence.items():
                old_rule=old_rules[line]
                newpos={t['position'] for t in b['trace'] if t['line']==new_lines[line]}
                outside={pos for pos in newpos if not context_matches(word,pos,pos+len(old_rule['input']),old_rule,engine.categories)}
                if outside:
                    words.add(word)
                    oldpos={t['position'] for t in a['trace'] if t['input']==old_rule['input'] and t['output']==old_rule['output']}
                    novel_mapping[line]|=bool(outside-oldpos)
    before.update(incorrect=before['complete']-before['correct'],maps=len(old_rules))
    after.update(incorrect=after['complete']-after['correct'],maps=len(new_rules))
    evidence={str(k):sorted(v) for k,v in evidence.items()}
    risky=any(metrics[k] for k in ('regressions','lost_covered','new_incorrect','phoneme_worsened_words','other_changed_words')) or any(not v for v in evidence.values())
    if any(r['kind']!='generalization' for r in replacements) and not (metrics['gain'] or metrics['phoneme_errors_reduced']>0):risky=True
    # The greedy builder also calls measure for each step against the current
    # block. Do not admit a neutral step that merely reassigns identical MAPs.
    if len(replacements)==1 and novel_mapping and not examples and not any(novel_mapping.values()):risky=True
    return dict(before=before,after=after,metrics=metrics,new_exact_evidence=evidence,risky=bool(risky),examples=examples)


class BlockRows:
    """Read-only prediction cache for ONE greedy block. Final audit bypasses it."""

    def __init__(self, engine, entries, cancelled):
        self.entries = entries
        self.cancelled = cancelled
        self.initial = self.current = self.predict(engine)

    def predict(self, engine):
        rows = []
        for w,_,_ in self.entries:
            if self.cancelled and self.cancelled():
                raise InterruptedError('Analysis cancelled.')
            rows.append(engine.transcribe(w))
        return rows

    def next_rows(self, current, trial, line, new_line):
        from unicodedata import normalize
        from sweetg2p.candidate_reuse import rule_can_match
        # Reuse only for an isolated MAP edit, never for a changed category,
        # a reordered rule, a changed constraint or a different input.
        if (len(current.rules) != len(trial.rules) or current.categories.keys()!=trial.categories.keys()
                or any(c['elements'] != trial.categories[k]['elements'] for k,c in current.categories.items())):
            return self.predict(trial)
        renumber = {}
        pair = None
        for a,b in zip(current.rules, trial.rules):
            renumber[a['line']] = b['line']
            if a['line']==line and b['line']==new_line and a['kind']==b['kind']=='MAP' and a['input']==b['input']:
                pair = a,b
            elif any(a[k]!=b[k] for k in ('kind','input','left','right','output')):
                return self.predict(trial)
        if pair is None:
            return self.predict(trial)
        a,b=pair
        rows=[]
        for (word,_,_),prev in zip(self.entries,self.current):
            if self.cancelled and self.cancelled():
                raise InterruptedError('Analysis cancelled.')
            w=normalize('NFC',word)
            if rule_can_match(current,w,a) or rule_can_match(trial,w,b):
                rows.append(trial.transcribe(word))
            else:
                # Only these fields are read by measure. Source lines may shift
                # even when every applicable rule has identical semantics.
                rows.append(dict(status=prev['status'],phonemes=prev['phonemes'],
                                 trace=[dict(t,line=renumber[t['line']]) for t in prev['trace']]))
        return rows
