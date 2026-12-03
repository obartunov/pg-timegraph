import hashlib
rows=[(i,i%4,None if i%7==0 else 3*i-20) for i in range(1,65)]
def out(*r): return [[None if x is None else str(x) for x in t] for t in r]
# Expected values independently computed from the fixture, not from PostgreSQL output.
base={'enable_seqscan':'on','enable_indexscan':'on','enable_indexonlyscan':'on','enable_bitmapscan':'on',
      'enable_hashjoin':'on','enable_nestloop':'on','enable_mergejoin':'on','enable_hashagg':'on'}
def case(name,sql,expected,settings=None,rollback=False,plan=None):
 return dict(name=name,sql=sql,expected=expected,settings=base|dict(settings or {}),rollback=rollback,expected_plan=plan)
CASES=[
 case('point','SELECT amount FROM tg007.t WHERE id=5',out((-5,)),{'enable_seqscan':'off','enable_bitmapscan':'off','enable_indexonlyscan':'off'},plan='Index Scan'),
 case('seq_aggregate','SELECT sum(amount) FROM tg007.t WHERE g=2',out((sum(a for i,g,a in rows if g==2 and a is not None),)),{'enable_indexscan':'off','enable_indexonlyscan':'off','enable_bitmapscan':'off'},plan='Seq Scan'),
 case('group_sort','SELECT g,sum(amount) FROM tg007.t GROUP BY g ORDER BY g',out(*[(g,sum(a for _,gg,a in rows if gg==g and a is not None)) for g in range(4)]),{'enable_hashagg':'off','enable_indexscan':'off','enable_indexonlyscan':'off','enable_bitmapscan':'off'},plan='Aggregate'),
 case('hash_join','SELECT sum(t.id) FROM tg007.t JOIN tg007.d USING(g)',out((sum(i for i,_,_ in rows),)),{'enable_nestloop':'off','enable_mergejoin':'off'},plan='Hash Join'),
 case('nested_join','SELECT sum(t.id) FROM tg007.t JOIN tg007.d USING(g)',out((sum(i for i,_,_ in rows),)),{'enable_hashjoin':'off','enable_mergejoin':'off'},plan='Nested Loop'),
 case('jsonb_field',"SELECT doc->>'kind',doc->>'value' FROM tg007.t WHERE id=6",out(('a','6')),{'enable_seqscan':'off','enable_bitmapscan':'off'},plan='Index Scan'),
 case('jsonb_gin',"SELECT count(*) FROM tg007.t WHERE doc @> '{\"kind\":\"a\"}'::jsonb",out((32,)),{'enable_seqscan':'off','enable_indexscan':'off','enable_indexonlyscan':'off'},plan='Bitmap Index Scan'),
 case('toast_read','SELECT md5(payload) FROM tg007.t WHERE id=1',out((hashlib.md5(b'abcdefgh'*1024).hexdigest(),)),{'enable_seqscan':'off','enable_bitmapscan':'off'},plan='Index Scan'),
 case('update','UPDATE tg007.t SET amount=amount+1 WHERE id=5 RETURNING amount',out((-4,)),{'enable_seqscan':'off','enable_bitmapscan':'off'},rollback=True,plan='ModifyTable'),
 case('native_sum_null','SELECT sum(x) FROM (VALUES (10::int),(NULL::int),(-10::int),(NULL::int),(7::int)) AS v(x)',out((7,)),plan='Aggregate'),
]
