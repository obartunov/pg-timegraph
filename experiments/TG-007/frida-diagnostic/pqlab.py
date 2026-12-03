"""Small synchronous/async-query libpq wrapper; one owner per connection."""
import ctypes as C
import os, select, time
from dataclasses import dataclass

pq = C.CDLL(os.environ.get('PQLAB_LIBPQ', '/tmp/pg-dev-kit/install/lib/libpq.so'))
P, S, I = C.c_void_p, C.c_char_p, C.c_int

def bind(name, result, *args):
    f = getattr(pq, name); f.restype = result; f.argtypes = args
    return f

for name, result, args in [
 ('PQconnectdb',P,[S]), ('PQstatus',I,[P]), ('PQerrorMessage',S,[P]),
 ('PQfinish',None,[P]), ('PQsetClientEncoding',I,[P,S]),
 ('PQsendQueryParams',I,[P,S,I,P,C.POINTER(S),P,P,I]),
 ('PQconsumeInput',I,[P]), ('PQisBusy',I,[P]), ('PQsocket',I,[P]),
 ('PQgetResult',P,[P]), ('PQresultStatus',I,[P]), ('PQclear',None,[P]),
 ('PQresultErrorField',S,[P,I]), ('PQresultErrorMessage',S,[P]),
 ('PQntuples',I,[P]), ('PQnfields',I,[P]), ('PQfname',S,[P,I]),
 ('PQgetisnull',I,[P,I,I]), ('PQgetvalue',P,[P,I,I]), ('PQgetlength',I,[P,I,I]),
 ('PQcmdStatus',S,[P]), ('PQgetCancel',P,[P]), ('PQcancel',I,[P,P,I]),
 ('PQfreeCancel',None,[P]), ('PQbackendPID',I,[P]), ('PQlibVersion',I,[])]:
    globals()[name] = bind(name,result,*args)

def decode(s): return s.decode('utf-8', errors='replace') if s else ''

class PGError(RuntimeError):
    def __init__(self, message, sqlstate=None):
        super().__init__(message); self.sqlstate = sqlstate

@dataclass(frozen=True)
class Result:
    columns: tuple
    rows: tuple
    command: str
    def scalar(self):
        if len(self.rows)!=1 or len(self.columns)!=1: raise ValueError('expected one cell')
        return self.rows[0][0]

class Connection:
    def __init__(self, dsn=None):
        self._p = PQconnectdb((dsn or os.environ.get('PQLAB_DSN', 'host=/tmp/pg-dev-kit/state/socket port=55432 user=oai dbname=postgres connect_timeout=5')).encode())
        self.pending = False
        if not self._p: raise MemoryError('PQconnectdb')
        if PQstatus(self._p)!=0 or PQsetClientEncoding(self._p,b'UTF8')!=0:
            msg=decode(PQerrorMessage(self._p)); self.close(); raise PGError(msg)
    def __enter__(self): return self
    def __exit__(self,*exc): self.close()
    def close(self):
        if self._p: PQfinish(self._p); self._p=None; self.pending=False
    def _check(self):
        if not self._p: raise RuntimeError('connection closed')
    @property
    def pid(self): self._check(); return PQbackendPID(self._p)
    def send(self, sql, params=()):
        self._check()
        if self.pending: raise RuntimeError('query already pending')
        def enc(v):
            if v is None: return None
            if isinstance(v, bool): v='true' if v else 'false'
            if isinstance(v, bytes): raise TypeError('use text parameters')
            s=str(v).encode();
            if b'\0' in s: raise ValueError('NUL in parameter')
            return s
        if '\0' in sql: raise ValueError('NUL in SQL')
        vals=(S*len(params))(*(enc(v) for v in params))
        if not PQsendQueryParams(self._p,sql.encode(),len(params),None,vals,None,None,0):
            raise PGError(decode(PQerrorMessage(self._p)))
        self.pending=True
    def cancel(self):
        self._check()
        if not self.pending: raise RuntimeError('no pending query')
        c=PQgetCancel(self._p)
        if not c: raise PGError('PQgetCancel failed')
        try:
            buf=C.create_string_buffer(512)
            if not PQcancel(c,buf,len(buf)): raise PGError(decode(buf.value))
        finally: PQfreeCancel(c)
    def receive(self, timeout=30):
        self._check()
        if not self.pending: raise RuntimeError('no pending query')
        deadline=time.monotonic()+timeout; result=None; error=None
        try:
            while True:
                if not PQconsumeInput(self._p): raise PGError(decode(PQerrorMessage(self._p)))
                if PQisBusy(self._p):
                    left=deadline-time.monotonic()
                    if left<=0 or not select.select([PQsocket(self._p)],[],[],left)[0]: raise TimeoutError('query pending; cancel and drain or close')
                    continue
                r=PQgetResult(self._p)
                if not r: self.pending=False; break
                try:
                    status=PQresultStatus(r)
                    if status in (3,4,8):
                        self.close(); raise NotImplementedError('COPY unsupported; connection closed')
                    if status not in (1,2): error=PGError(decode(PQresultErrorMessage(r)),decode(PQresultErrorField(r,ord('C'))) or None)
                    else:
                        n=PQnfields(r)
                        result=Result(tuple(decode(PQfname(r,j)) for j in range(n)),tuple(tuple(None if PQgetisnull(r,i,j) else C.string_at(PQgetvalue(r,i,j),PQgetlength(r,i,j)).decode('utf-8') for j in range(n)) for i in range(PQntuples(r))),decode(PQcmdStatus(r)))
                finally: PQclear(r)
        except TimeoutError: raise
        except BaseException: self.close(); raise
        if error: raise error
        return result
    def execute(self,sql,params=(),timeout=30):
        self.send(sql,params); return self.receive(timeout)
