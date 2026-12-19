# Publishing a complete snapshot through the GitHub connector

## Why this document exists

The publication procedure is operational harness knowledge. It must survive session boundaries: rediscovering it repeatedly has already caused an incorrect claim that the connector cannot publish binary files.

The connector-based procedure was used successfully for repository commits `09b2b1b` and `109b879`, including the TREFOR archives and the original GIF files. This document records that procedure. The current session has only higher-level file tools and has not re-executed the low-level procedure.

## Required low-level operations

The required connector operations are:

1. `github_create_blob` with `encoding: "base64"` for binary content, including SQLite databases, GIF files and archives.
2. `github_create_tree` to construct the complete Git tree.
3. `github_create_commit` with the current remote commit as parent.
4. `github_update_ref` with `force=false`; for an existing branch, guard the update with the expected remote SHA.

If these operations are unavailable, do not replace them with an incomplete text-only upload. Transfer a complete Git bundle instead.

## Publication protocol

### 1. Preserve both commit identities

Record the local commit SHA before publication. A connector-created commit may receive a different SHA even when its tree is byte-for-byte identical.

The content identity is the Git tree and the hashes of its files. The commit identity additionally includes parents, author/committer data and metadata. Therefore:

```text
local commit SHA != remote commit SHA       may be valid
local tree SHA  != remote tree SHA          requires investigation
```

Store the local-to-remote commit mapping in the publication record.

### 2. Resolve the current remote base

Read the current remote branch immediately before constructing the commit. Do not rely on a SHA remembered from an earlier session or on a stale remote-tracking ref.

Compare the remote history with the local history and record the selected base. Never overwrite remote history.

### 3. Create blobs without changing bytes

For every file:

- use the connector's normal text encoding only for known text;
- use `github_create_blob` with `encoding: "base64"` for binary files;
- include database files, archives and images as binary;
- do not decode binary content into a Unicode string and re-encode it as UTF-8.

Retain the local SHA-256 and size of every transferred file.

### 4. Construct and compare the tree

Use `github_create_tree` with the intended base tree and complete set of changes. The resulting remote tree must represent the whole intended checkout, not only the newly added text files.

When the local index represents exactly the same complete tree, compute:

```bash
git write-tree
```

Compare that SHA with the connector-created tree SHA. If an incremental connector API produces a different intermediate tree, materialize or recursively read the final complete tree before claiming equivalence. Do not compare an intermediate tree with a full local root tree.

### 5. Create the commit on the actual remote parent

Call `github_create_commit` with the resolved current remote commit as parent. Preserve the local commit SHA and the returned remote commit SHA in the publication record.

### 6. Update the ref safely

For an existing branch, call `github_update_ref` with:

```text
force=false
expected_sha=<the exact remote SHA resolved before the update>
```

If the remote moved, stop and repeat the base comparison. Do not retry with `force=true`.

### 7. Re-read and verify

After publication:

- re-read the remote commit and its complete tree;
- compare the final tree SHA with the locally computed tree SHA when the same tree construction was used;
- re-read representative text files;
- re-read binary files, including at least one archive/GIF and the SQLite database when present;
- compare binary SHA-256 and size with the local originals;
- verify that all intended paths are present and no remote-only paths were unintentionally removed.

A successful API response alone is not a content verification.

## Complete-bundle fallback

A Git bundle preserves commits, trees and binary blobs without requiring git network authorization:

```bash
git bundle create TimeGraph-full-snapshot.gitbundle timegraph-mvp-snapshot
git bundle verify TimeGraph-full-snapshot.gitbundle
git bundle list-heads TimeGraph-full-snapshot.gitbundle
```

The recipient can fetch the branch from the bundle, inspect its tree and publish it through the low-level connector procedure above. The bundle is the full local snapshot; it does not claim to include newer remote-only commits.

## Safety boundary

- No force-push.
- No tokens in conversation or repository files.
- No SSH or authorization changes are part of this procedure.
- No incomplete text-only snapshot presented as a complete publication.
