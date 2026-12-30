# SymPy comparison

The benchmark uses [SymPy 0e98924aa6e5](https://github.com/sympy/sympy/tree/0e98924aa6e5aee612cbe94dcce0f2af10583a86) and the same three reported issues in every run.

- [#31976](https://github.com/sympy/sympy/issues/31976) covers invalid string literals when wrapping a backslash.
- [#31973](https://github.com/sympy/sympy/issues/31973) covers invalid permutation vectors.
- [#31860](https://github.com/sympy/sympy/issues/31860) covers propagation of `auto=False` in polynomial evaluation.

The reference build used dynamic MCP at `67bbf9c`. The optimized build combined the new operations at `087c6a1` with the compact storage at `0bd3c4c`. The CodePeek commits named here are from before this repository was published, so you can't check them out. Run on Linux x86-64 with Blood 0.0.23, Python 3.12.14, SQLite 3.53.1, OpenCode 1.19.6 and Node 24.22.3.

## OpenCode replay

Medians of three runs per setup. [Raw measurements](requests.csv) include each run, ordered by setup. We rotated the starting setup each round. Timings include startup and exclude initial indexing. The last column adds five behavior checks to each run before taking the median.

| Setup | Tool calls | Requests | Retrieval tokens | Cumulative input | OpenCode | With checks |
|---|---:|---:|---:|---:|---:|---:|
| Plain grep and reads | 9 | 4 | 3,483 | 35,610 | 6.06 s | 8.66 s |
| Previous dynamic definitions and reads | 9 | 4 | 3,517 | 36,582 | 6.83 s | 9.36 s |
| Optimized dynamic bodies | 4 | 3 | 2,117 | 25,758 | 6.11 s | 8.45 s |

OpenCode used a local replay provider with the same prompt and three predetermined edits. The plain tool used a single scoped grep. The harness gave it perfect read lengths for free. The previous MCP tool returned exact ranges. Both required five reads. The new tool requested six symbols in one call. It returned five implementations, including two existing tests, and an empty result for the missing test. It shortened three Python docstrings. The harness checked the edits against retrieved content, checked each modified file byte for byte, ran five behavior checks and restored the inputs. All nine runs passed. The fixtures are local benchmark edits that require human review before any upstream contribution.

We counted compact JSON for messages and tool schemas in every observed tool-bearing request with js-tiktoken 1.0.21 and o200k_base. This includes prior history and tool results each time they were sent. The additional schema cost rose from 208 to 221 tokens per request. Avoiding one request saved substantially more in this scenario. These estimates exclude title requests, model-specific formatting, generated tokens and cache discounts. No model inference or billing took place. Timings overlap. The replay measures a particular tool plan and cannot predict agent accuracy or overall speed.

## Direct retrieval

Nine interleaved trials with warm MCP servers and the same six symbols. These are separate from the OpenCode measurements.

| Method | Lookup tokens | Additional source tokens | Combined | Median lookup | Including source |
|---|---:|---:|---:|---:|---:|
| ripgrep and Python AST | 101 | 2,432 | 2,533 | 14.97 ms | 142.32 ms |
| Previous definition | 208 | 2,432 | 2,640 | 1.57 ms | 2.75 ms |
| New locate | 87 | 2,432 | 2,519 | 1.95 ms | 3.19 ms |
| New body | 2,117 | 0 | 2,117 | 8.91 ms | 8.94 ms |

The first three retrieved identical source lines. Parsing the ordinary search results with Python AST to find end lines accounts for most of that method's time. The body request includes live source verification and docstring handling. The script compares Python syntax trees after removing only the leading docstring. Raw lookup and source counts exclude the client, prompt, history and tool declarations.

## Index measurements

A single fresh build per version scanned 2,098 paths and indexed 2,085 files containing 138,700 definitions. The closed SQLite file shrank from 958,586,880 to 349,544,448 bytes. Wall times were 65.83 s and 45.65 s. Repeated usage amortizes the initial build. All 1,607,779 occurrences matched by location and content across checkouts. Repository-specific symbol IDs were also checked on a separate upgrade of the original database. SQLite integrity and foreign-key checks passed. The storage change requires schema 5.

## Reproduce

Use three **disposable trusted worktrees** named `plain`, `previous` and `next` under `$lab` at the pinned SymPy commit. Keep output outside them. Set `BASE_CODEPEEK` and `CODEPEEK` to absolute paths to the built previous and combined CLIs, and `OPENCODE` to the absolute OpenCode executable. Make ripgrep, the SymPy runtime dependencies including mpmath and js-tiktoken available. Run from CodePeek. Be aware that the explicit agent experiment edits and executes the local SymPy copies. It needs a loopback listener. Keep the output private because it contains source and raw requests.

```sh
export BASE_CODEPEEK CODEPEEK OPENCODE
time "$BASE_CODEPEEK" --repo "$lab/previous" index
time "$CODEPEEK" --repo "$lab/next" index
stat -c '%n %s' "$lab"/{previous,next}/.codepeek/index.db
python3 benchmarks/sympy/compare.py "$lab" "$BASE_CODEPEEK" "$CODEPEEK" "$lab/metrics"
node benchmarks/sympy/count.cjs "$lab/metrics"
python3 benchmarks/sympy/agent.py "$lab" "$lab/rounds"
node benchmarks/sympy/requests.cjs "$lab/rounds"
```

The replay refuses dirty worktrees or the wrong commit. On normal completion it restores the three edited files and removes only its own temporary configuration. If interrupted, inspect or replace the disposable worktrees before repeating. The edited excerpts are covered by [SymPy's license](LICENSE.sympy).
