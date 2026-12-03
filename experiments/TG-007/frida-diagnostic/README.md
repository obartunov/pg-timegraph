# Frida attachment diagnostic — 2026-11-27

Local isolated PostgreSQL 20devel kit, server OS owner `oai` (UID 1000), Frida 17.28.0. SQL works. Previous projection audit logs reported PermissionDeniedError on two backends, but did not record caller UID.

Current experiment uses fresh private connections, read-only SQL and a single call counter for pg_backend_pid. No settings, capabilities, server privileges, persistent data or earlier review patches changed. Same-UID Frida attachment and actual call interception succeed; running the identical test as container root (UID 0) against the backend owned by UID 1000 is denied. Root lacks CAP_SYS_PTRACE. Both connections work after the test. A separate own-child sleep attachment under oai also succeeded. The nonfatal idund startup warning did not prevent attach, interception or detach.

The comparison establishes a credential-dependent attachment restriction, consistent with standard Linux process tracing access checks. It does not establish the precise internal kernel/sandbox implementation or the historical caller UID. There is no blanket Frida restriction in the tested environment.

Reproduce from this existing lab, using the normal OS owner of the disposable PostgreSQL server:

```
runuser -u oai -- env PYTHONPATH=/mnt/data/pqlab \
  python /mnt/data/frida-diagnostic/check.py
```

The `pqlab.py` helper and Frida must already be available. The script opens its own SQL connection and detaches before closing. Expected: three calls observed, trace PASS, SQL after PASS. The check validates basic tracing, not all PostgreSQL hooks or performance. No claim that existing security controls should be relaxed.
