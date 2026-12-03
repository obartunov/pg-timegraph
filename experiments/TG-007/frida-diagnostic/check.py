"""Check debugger attachment permissions using only a dedicated local SQL session.
No changes to privileges, server configuration or persistent data.
"""
import os
import frida
from pqlab import Connection

print('Frida', frida.__version__, 'client uid', os.getuid(), flush=True)
with Connection() as c:
    print('SQL before:', c.execute('select pg_backend_pid(), current_user').rows, flush=True)
    session = None
    try:
        session = frida.attach(c.pid)
        print('attach: OK', flush=True)
        script = session.create_script('''
          let calls = 0;
          const sym = Process.mainModule.getExportByName('pg_backend_pid');
          Interceptor.attach(sym, { onEnter() { calls++; } });
          rpc.exports = { count() { return calls; } };
        ''')
        script.load()
        before = script.exports_sync.count()
        for _ in range(3):
            print('SQL:', c.execute('select pg_backend_pid()').rows, flush=True)
        after = script.exports_sync.count()
        print('observed calls:', after-before, flush=True)
        assert after-before == 3, (before, after)
        script.unload()
        print('trace: PASS', flush=True)
    except frida.PermissionDeniedError as e:
        print('attach denied:', e, flush=True)
    finally:
        if session is not None:
            session.detach()
    assert c.execute('select 1').scalar() == '1'
    print('SQL after: PASS', flush=True)
