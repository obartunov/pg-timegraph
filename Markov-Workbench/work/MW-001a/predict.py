"""Finite QREF experiment. Pure JSON in, JSON out. No filesystem reads."""
from itertools import combinations, product
import json
import sys

RULE = 'split-kv-finite/1'
FIXED = dict(nulls=False, unique_keys=True, complete_index=True,
             one_version_per_label=True, exact_bitmap=True, pending=False,
             concurrency=False, fuzzy_limit=0)


def check(test, why):
    if not test:
        raise ValueError(why)


def analyze(req):
    x, q = req['index'], req['request']
    scope = x['scope']
    if (x['representation'], x['operator'], x['opclass']) != (
            'split-KV', 'hstore @> hstore', 'gin_hstore_ops') or any(
            scope[k] != v or type(scope[k]) != type(v) for k, v in FIXED.items()):
        return dict(status='UNKNOWN', reason='OUTSIDE_MODEL')
    if set(scope) != set(FIXED) | {'key_domain','value_domain'}:
        return dict(status='UNKNOWN', reason='OUTSIDE_MODEL')
    if (q['method'], q['allowed_measurement'], q['cost']) != (
            'predict','visible_value','one_per_row_key') or q['question'] not in (
            'sql_result','row_match'):
        return dict(status='UNKNOWN', reason='UNSUPPORTED_QUESTION')
    keys, values = scope['key_domain'], scope['value_domain']
    ids, post, target = x['visible_labels'], x['postings'], x['query']
    for group, t in [(keys, str), (values, str), (ids, int)]:
        check(isinstance(group,list) and all(type(z) is t for z in group)
              and len(group)==len(set(group)), 'invalid domain or labels')
    if len(keys)>3 or len(values)>2 or len(ids)>2:
        return dict(status='UNKNOWN', reason='ENUMERATION_LIMIT')
    check(isinstance(post,dict) and isinstance(target,dict), 'invalid index')
    check(set(target)<=set(keys) and set(target.values())<=set(values), 'query outside domain')
    tokens = {'K'+k for k in keys} | {'V'+v for v in values}
    check(set(post)<=tokens, 'invalid token')
    for labels in post.values():
        check(isinstance(labels,list) and labels and all(type(i) is int for i in labels)
              and set(labels)<=set(ids) and len(labels)==len(set(labels)), 'invalid postings')
    focus = q['question']=='row_match'
    if focus:
        check(type(q['focus']) is int and q['focus'] in ids, 'unknown label')
    required = {'K'+k for k in target} | {'V'+v for v in target.values()}
    cand = sorted(i for i in ids if all(i in post.get(t,[]) for t in required))
    # Invert the projection. Every posted value must occur at least once.
    options = []
    cells = []
    for i in sorted(ids):
        ks = sorted(k for k in keys if i in post.get('K'+k,[]))
        vs = sorted(v for v in values if i in post.get('V'+v,[]))
        options.append([{(i,k):v for k,v in zip(ks,assignment)}
                        for assignment in product(vs,repeat=len(ks))
                        if set(assignment)==set(vs)])
        cells.extend((i,k) for k in ks)
    check(isinstance(q['facts'],list), 'invalid facts')
    facts = {}
    for f in q['facts']:
        c = (f['id'], f['key'])
        check(type(c[0]) is int and c in cells and f['value'] in values, 'invalid fact')
        check(c not in facts or facts[c]==f['value'], 'contradictory facts')
        facts[c] = f['value']
    worlds = []
    for parts in product(*options):
        data = {c:v for part in parts for c,v in part.items()}
        if not facts.items() <= data.items():
            continue
        hits = tuple(i for i in sorted(ids) if all(data.get((i,k))==v for k,v in target.items()))
        if not set(hits)<=set(cand):
            raise RuntimeError('candidate completeness failed')
        a = q['focus'] in hits if focus else hits
        worlds.append((data,a))
    check(worlds, 'no compatible world')
    result = dict(candidates=cand, world_count=len(worlds))
    alternatives = sorted({a for _,a in worlds},key=lambda a:(len(a),a) if not focus else a)
    if len(alternatives)==1:
        return dict(result, status='VALID', answer=alternatives[0])
    # A set of measurements suffices iff every differently answered pair is separated.
    differences = [{c for c in cells if u[c]!=v[c]} for (u,a),(v,b)
                   in combinations(worlds,2) if a!=b]
    free = sorted(set(cells)-facts.keys(), key=lambda c:(c[1] not in target,c))
    for n in range(1,len(free)+1):
        solutions = [s for s in combinations(free,n)
                     if all(not d.isdisjoint(s) for d in differences)]
        if solutions:
            break
    def measure(c):
        return dict(kind='visible_value',id=c[0],key=c[1])
    need = dict(min_cost=n, next=measure(solutions[0][0]),
                minimum_sets=[[measure(c) for c in s] for s in solutions])
    # Synthetic examples, one per distinct possible outcome.
    witnesses = []
    for a in alternatives:
        d = next(d for d,b in worlds if a==b)
        rows = [dict(id=i,h={k:v for (j,k),v in d.items() if j==i}) for i in sorted(ids)]
        witnesses.append(dict(rows=rows, possible_result=a))
    return dict(result, status='UNKNOWN', reason='INSUFFICIENT_OBSERVATION',
                alternatives=alternatives, constructed_witnesses=witnesses, need=need)


def predict(req):
    try:
        if req.get('rule',RULE)!=RULE:
            return dict(status='UNAVAILABLE', reason='RULE_VERSION')
        return dict(analyze(req),rule=RULE, basis='DERIVED_FROM_MANUAL_MODEL')
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return dict(status='MALFORMED', reason=str(e))


if __name__=='__main__':
    try:
        request = json.load(sys.stdin)
        print(json.dumps(predict(request),sort_keys=True,indent=2))
    except json.JSONDecodeError:
        print(json.dumps(dict(status='MALFORMED', reason='invalid JSON')))
