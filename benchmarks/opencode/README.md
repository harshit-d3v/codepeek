# OpenCode input comparison

These measurements used CodePeek `67bbf9c` for the dynamic tool. The CodePeek commits named here are from before this repository was published, so you can't check them out. The current schema also exposes `body` and `locate`. See the [SymPy replay](../sympy/README.md) for updated measurements.

The same Click 8.4.2 package (17 Python files, 12,179 lines and a py.typed marker) was copied for every run. The replay intentionally changes Unicode case folding, double-dash parsing and first-paragraph extraction. The unmodified package already implements the correct behavior. These are controlled regressions.

## Results

These are medians of five runs per setup on Linux with OpenCode 1.19.6. See [all 25 runs](click.csv). Each started with three of six focused tests passing, finished with all six passing and restored all 17 Python files byte for byte.

| Setup | Lookup calls | All tool schemas per request | Lookup replies | Cumulative input | Execution + checks | Including first index |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| off · OpenCode grep | 1 | 3,463 | 112 | 27,424 | 3.297 s | 3.297 s |
| old · original 18 tools | 3 | 5,275 | 475 | 34,445 | 3.586 s | 4.138 s |
| raw · dynamic, full records | 3 | 3,671 | 394 | 27,869 | 3.363 s | 3.883 s |
| sep · dynamic, compact records | 3 | 3,671 | 118 | 27,012 | 3.409 s | 3.990 s |
| new · dynamic, compact batch | 1 | 3,671 | 108 | 26,681 | 3.581 s | 4.074 s |

CodePeek's additional schema cost fell from 1,812 to 208 tokens per request. The compact batch reduced estimated input by 22.5% versus the previous integration and by 2.7% versus grep. The latter advantage is sensitive to how many lines the grep user chooses to read. An extra round of discovery or a different agent plan could outweigh it. Timing ranges overlap. This run does not establish a speed advantage.

## What was measured

OpenCode ran the actual tools. A loopback provider issued predetermined tool calls using the preceding responses. The same prompt named the three symbols in every run. Plain OpenCode used one combined grep and requested 50 lines per match. CodePeek returned start and end lines so OpenCode could read exact ranges. Every plan used three reads, three edits and four input requests. A batch combined three lookups in the same step. The raw configuration also minifies JSON and uses the new request format.

The clock includes process startup, MCP initialization when enabled, local reply generation and logging, tool calls and the final tests. The first index column adds the entire indexing subprocess to each run before taking medians. Setup and the initial failing checks are excluded. Five rounds rotated the five configurations through each position once.

The tokenizer is js-tiktoken 1.0.21 with o200k_base. Cumulative input sums compact JSON for the messages and tool schemas of all four observed tool-bearing requests. Repeated history counts each time. Schema, lookup and read counts are included in that total. Provider-specific formatting, background title requests, caching discounts, generated tokens and inference are outside this measurement. No live model or paid API was used. These numbers cannot measure model accuracy, billing or autonomous repair time.

## Reproduce

Run from a trusted checkout with a built CLI, Python 3.12, Node, and OpenCode 1.19.6. Set OPENCODE to the absolute executable path and BASE_CODEPEEK to a built CLI at revision 07ea8dd. Use only a trusted Click installation. This test runs Python in each disposable copy. The output directory contains source and raw request logs and should remain private.

```sh
export CODEPEEK="$PWD/codepeek"
work=$(mktemp -d)
python3 -m pip install --no-deps --target "$work/seed" click==8.4.2
npm install --ignore-scripts --prefix "$work/tokenizer" js-tiktoken@1.0.21
python3 benchmarks/opencode/replay.py "$work/seed/click" "$work/runs"
NODE_PATH="$work/tokenizer/node_modules" node benchmarks/opencode/count.cjs "$work/runs" > "$work/runs.csv"
```

The comparison uses an isolated OpenCode home and local provider. File paths and session-specific IDs can slightly change token counts. No tokenizer or Node dependency is added to the CodePeek runtime.
