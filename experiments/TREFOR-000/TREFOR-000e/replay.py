"""Offline check. SQL truth comes from PostgreSQL, independently of the projection."""
import csv, json
from pathlib import Path
from collections import defaultdict
base=Path(__file__).resolve().parent
def read(name):
    return json.loads((base/name).read_text())
rules=read('projections.json')
e=base/'evidence'
def project(obj,columns):
    return frozenset((tuple(fields),tuple(row[f] for f in fields))
                     for k,v in obj.items() for row in [dict(key=k,value=v)] for fields in columns)
def parse(s):
    return set(s[1:-1].split(',')) if s!='{}' else set()
def conflicts(samples):
    outcomes=defaultdict(set)
    for observation,answer in samples:
        outcomes[observation].add(answer)
    return sum(len(answers)>1 for answers in outcomes.values())
def check():
    if not __debug__: raise RuntimeError('Run without -O')
    with (e/'twins.tsv').open() as f:
        probes=list(csv.DictReader(f,delimiter='\t'))
    twins=read('evidence/twins.json')
    assert len(probes)==128 and len(twins)==254
    for fmt,columns in rules['format'].items():
        n=conflicts(((qid,project(obj,columns)),str(i) in parse(probes[qid]['seq']))
                    for i,qid,obj in twins)
        print(fmt,'ambiguous classes:',n)
        assert n==sum(q[fmt+'_skip']!=q['seq'] for q in probes[1:])
    history=rules['history']
    entries={}
    for event in read('evidence/history.json'):
        stage=event['stage']
        for rid,fmt in history['writes'][stage].items():
            entries[rid]=project(history['rows'][rid],rules['format'][fmt])
        reader=event['reader'].split('_')[0]
        for op,templates in rules['query'].items():
            terms=project(history['probe'],templates[reader])
            candidates={rid for rid,keys in entries.items() if terms<=keys}
            correct=parse(event[op+'_seq'])
            final=candidates & correct
            assert final==parse(event[op+'_gin'])
            print(stage,op,'candidates',sorted(candidates),'missed',sorted(correct-candidates))
    print('PASS')
if __name__=='__main__': check()
