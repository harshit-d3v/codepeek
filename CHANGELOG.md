# 0.1.1

- CodePeek is now open source under the MIT licence.
- An ignore rule with many wildcards, such as `*a*a*a*b`, or a file with thousands of nested calls no longer keeps `index` busy without end.
- Files and folders whose names are not valid text are skipped. One such name used to stop the whole index.
- CodePeek skips an ignore rule it cannot read and names it on stderr, instead of stopping.

# 0.1.0

First release, for Windows and Linux, with native Blood analysis, incremental SQLite storage, Tree-sitter adapters, FTS5 and RE2, file and call navigation, context retrieval, stdio MCP, polling, optional Ollama embeddings and a Tk explorer.

## Changes since the first development builds

- Git worktrees inside a repository, such as those in `.claude/worktrees`, are no longer indexed with it. They made every result appear once per copy.
- CodePeek now runs on Windows. The build workflow publishes `peek.dll`, and the README covers installation and MCP setup.
- A version tag now attaches a ready-to-run zip for Windows and Linux to the GitHub Release. It needs Python 3.12 to 3.14 and no compiler, Blood, pip or GitHub CLI.
- An unsupported Python version now gives a clear message instead of a traceback.
- This release was private. CodePeek is open source from version 0.1.1.
- Context, `body` and regex results from files with CRLF line endings no longer carry the carriage returns.
- Ignore files that start with a byte order mark no longer lose their first rule.
- The OpenCode example now enables `mcp --dynamic`. One batch tool supports up to 12 ordered queries, per-operation schema lookup and compact responses. The original 18-tool interface remains available via `mcp`.
- Added a reproducible Click repair benchmark using OpenCode with a local replay provider.
- The dynamic batch now accepts `locate` for compact ranges and `body` for fingerprint-verified implementations. Added a local SymPy and OpenCode replay.
- Text results now report the line and column of the match shown in the snippet, preferring the spelling you typed.
- `context --mode tests` and the `tests` operation lead with tests named after a symbol and tests that call it.
- The dynamic batch sends an identical compact result once and refers to it with `same_as`.
- A file that exceeds a parser limit, such as a large bundle, no longer stops the whole index. The index command names it on stderr, and its text stays searchable.
