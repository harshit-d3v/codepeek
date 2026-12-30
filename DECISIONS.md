# Compatibility
Tested Linux x86-64, Blood 0.0.23 (#304e45c1), Clang 19.1.7. Release archive SHA256 22bc7b4896607dfc0d69dab91db54416b94367b81646e77d12054f682866ec9a. Read blood-lang.org/llms.txt, bundled README, skill, IO examples, guide, std, language, concurrency, packages, UI and FFI guides. Package dependencies use blood pkg and release-matched .Blood sources. Host provides Fs and Process, std.json supports derives, std.hash has xxh64, std.compress includes Deflate, PoolTasks supplies concurrency. HTTP, ui, walk, watch, tree_sitter, bsqlite and sql.sqlite are separate packages.

Use native Blood C ABI for a reusable core. Use Python's local SQLite for verified FTS5 and WAL support, descriptor-relative filesystem operations and protocol IO. Avoid package downloads at runtime. Compiler map and show --callers worked on hello but require compiler workspace context. Do not load untrusted packages. Start with a lexical parser.

Schema 5 keeps explicit occurrence and file IDs across compaction to preserve embeddings and FTS links. Store one signature per source line and restrict definition and alias indexes to the relevant kinds. Exact lookup combines independent index seeks for names, qualified names and symbol IDs. The upgrade commits before VACUUM to keep compaction failure recoverable.

The official pkg/ui README for v0.0.23 requires wgpu-native v29 and Linux graphics development packages for real windows. They were absent. Keep Tk optional and use Blood for layout. Tree-sitter uses version-pinned Python grammar wheels as an ABI adapter. Using a Python host also keeps SQLite FTS5, pathspec, TOML and RE2 available without running Blood's package manager inside scanned roots.

Followed the official 2026-07-28 MCP basic protocol, transport, versioning, discovery and tools documents. The stdio host supports current resultType and server/discover plus legacy initialize. The OpenCode example uses the documented v2 mcp.servers format.

## Misses and source limits

Treat a pasted declaration as an exact name request. A module qualifier must match whole indexed path components. Never silently substitute a nearby symbol. Rank first-page alternatives separately so agents can retry without receiving guessed code. Share estimated source capacity among operations and return usable ranges on overflow. Keep full reads explicit, preserve the hard safety limits and leave conversational history to the client.

## MCP schema cost

Use a stable batch entry point with lazy operation loading. [MCP tool discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) disallows changing the catalog as a side effect of requests. One small schema lets clients cache it while agents can inspect individual argument schemas via help. The plan accepts only typed read-only lookups. This avoids an interpreter, model-authored code execution, and extra network services. A batch shares a snapshot and limits. It cannot feed one result into the next operation. Keep the original interface for clients with existing per-tool policies.

### Exact lookups with fewer input tokens

Keep the existing definition shape for clients that use named fields. Offer explicit positional ranges through `locate` and verified source through `body`. Combining the lookup and file read can remove an entire model request. Use the installed Tree-sitter grammar for conservative Python docstring detection. Keep docstrings in full mode, in docstring-only suites and whenever a standalone literal cannot be identified safely. Never execute or import a queried module.
