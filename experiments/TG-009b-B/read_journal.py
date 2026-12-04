"""Strict decoder for experimental little-endian TG-009b/B frames.
A clean EOF is not evidence of a complete run. Cross-check workload ledger.
"""
import struct
MAGIC=0x5447303039420001
NATIVE=0x5447303038000001
TABLE=[]
for i in range(256):
    for _ in range(8): i=(i>>1)^ (0x82f63b78 if i&1 else 0)
    TABLE.append(i)
def crc32c(*parts):
    c=0xffffffff
    for data in parts:
        for b in data: c=(c>>8)^TABLE[(c^b)&255]
    return c^0xffffffff
assert crc32c(b'123456789')==0xe3069283

def decode_native(b):
    if len(b)<56: raise ValueError('short native header')
    m,n,lost,err,mode,base,origin=struct.unpack_from('<7Q',b)
    if m!=NATIVE or n>65536 or len(b)!=56+n*32 or mode!=1: raise ValueError('native header')
    events=[]; stack=[]; mismatch=0; last=origin
    for fn,ret,tick,k,z in struct.iter_unpack('<QQQII',b[56:]):
        if k not in (1,2) or z or (not err and tick<last): raise ValueError('event')
        last=tick
        f=fn-base; r=ret-base; events.append((k,f,r))
        if k==1: stack.append(f)
        elif stack and stack[-1]==f: stack.pop()
        else: mismatch+=1
    return dict(count=n,lost=lost,clock_errors=err,events=events,open_spans=len(stack),mismatch=mismatch)

def read(b):
    off=0; seq=0; ident=None; tx=1; stmt=0; opened=False; frames=[]
    while off<len(b):
        if len(b)-off<80: raise ValueError('torn header')
        h=memoryview(b)[off:off+80]; m,s,pid,start,t,q,k,f,n,c=struct.unpack('<10Q',h); off+=80
        if m!=MAGIC or s!=seq+1 or t!=tx or k not in range(1,7) or f&~7 or n>56+65536*32 or (n and k not in (2,3)): raise ValueError('frame header')
        if ident is None: ident=(pid,start)
        if ident!=(pid,start): raise ValueError('process identity')
        if len(b)-off<n: raise ValueError('torn payload')
        raw=memoryview(b)[off:off+n]; off+=n
        if crc32c(h[:72],raw)!=c: raise ValueError('checksum')
        if k==1:
            if opened or q!=stmt+1: raise ValueError('start identity')
            stmt=q; opened=True
        elif k in (2,3):
            if not opened or q!=stmt or (not n and not f&4): raise ValueError('end identity')
            opened=False
        else:
            if opened or q!=stmt or n: raise ValueError('terminal identity')
        native=decode_native(raw) if n else None
        frames.append(dict(seq=s,tx=t,stmt=q,kind=k,flags=f,native=native,raw=bytes(raw))); seq=s
        if k in (4,5,6): tx+=1; stmt=0
    return dict(ident=ident,frames=frames,open_capture=opened,unclosed_tx=bool(stmt))
