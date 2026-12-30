# Linux measurements

Run `./codepeek benchmark 10000` from the checkout. Other accepted counts are 100, 1000 and 100000. See linux.jsonl for raw output. The reference container used an Intel Xeon Platinum 8573C, Debian 13 x86-64, Python 3.12, SQLite 3.53.1 and Blood 0.0.23. The benchmark generates one two-line Python function per file in batches of 500 per directory. It measures one initial scan and one edit, five warm queries per search mode and three context queries. Query figures are medians in milliseconds. Process startup, fixture creation and cleanup are excluded. Database size uses logical pages. Peak memory is process high-water RSS. CPU is process time divided by elapsed time.

| Files | Build ms | Edit ms | Exact ms | FTS ms | Fuzzy ms | Context ms | Peak KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
|100|23.48|2.99|0.078|0.143|0.109|1.76|18728|
|1000|222.54|15.02|0.080|0.771|0.853|2.47|19888|
|10000|2163.59|129.60|0.090|5.88|16.33|13.56|22780|
|100000|20760.08|1258.90|0.093|58.23|153.02|127.53|25188|

The largest run exceeded the edit and FTS goals. Every reconciliation still checks metadata for every file. The fixture has small files, limited syntax and no import fan-out. Results do not predict performance on arbitrary repositories.

## Mixed repository

Run each size in a separate process, for example `./codepeek benchmark 10000 --mixed`. Each group of 100 files contains 25 files per language. Python, JavaScript and TypeScript each form a 25-file chain of local imports. Each Blood file defines a namespace and one function. The workload includes one Python edit after initial indexing. Throughput now counts actual initial symbols, including namespaces. The timing method matches the Python fixture above, with validation and aggregate queries also included in the overall CPU and peak RSS measurement.

The JSON Lines file [mixed-linux.jsonl](mixed-linux.jsonl) records the raw results on the same Linux CPU model. These are synthetic files. In particular they are shorter than typical production sources.

| Files | Build ms | Edit ms | Exact ms | FTS ms | Fuzzy ms | Context ms | Peak KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
|100|39.747|2.995|0.089|0.165|0.128|2.054|20100|
|1000|315.365|14.809|0.098|0.624|1.138|4.161|22120|
|10000|3605.640|121.268|0.087|4.746|19.076|18.996|26952|
|100000|38641.966|1341.832|0.093|51.781|212.902|192.418|27732|

At 100,000 files, exact lookup and context met their targets. The one-file update and full-text query exceeded the 500 ms and 50 ms targets respectively.

## MCP input size

The [OpenCode repair replay](opencode/README.md) compares search, individual MCP tools and dynamic batching on the same three Click regressions. It measures the input assembled by OpenCode and the execution of a predetermined repair plan. Model inference is excluded.

See [the SymPy comparison](sympy/README.md) for a large-repository index comparison, exact retrieval and an OpenCode tool replay on three real issues.
