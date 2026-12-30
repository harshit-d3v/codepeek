// Count actual model-facing inputs locally, including repeated history and tool schemas.
const fs = require("node:fs");
const path = require("node:path");
const enc = require("js-tiktoken").getEncoding("o200k_base");
const count = x => enc.encode(typeof x === "string" ? x : JSON.stringify(x)).length;
const sum = xs => xs.reduce((a, b) => a + b, 0);
const median = xs => xs.sort((a,b) => a - b)[Math.floor(xs.length / 2)];

function measure(folder) {
  const read = file => JSON.parse(fs.readFileSync(path.join(folder, file), "utf8"));
  const m = read("metrics.json");
  const requests = [0,1,2,3].map(i => read(`req${i}.json`));
  const inputs = requests.map(({ messages, tools }) => count({ messages, tools }));
  const results = requests[3].messages.filter(m => m.role === "tool");
  const reads = results.filter(t => t.content.startsWith("<path>"));
  if (reads.length !== 3) throw new Error("missing reads");
  return {
    tag: m.tag,
    tool_calls: results.length,
    with_tests_ms: Math.round(1000 * (m.elapsed + m.tests)),
    index_ms: Math.round(1000 * m.index),
    cold_ms: Math.round(1000 * (m.elapsed + m.tests + m.index)),
    schema_tokens: count(requests[0].tools),
    lookup_tokens: sum(requests[1].messages.filter(t => t.role === "tool").map(t => count(t.content))),
    read_tokens: sum(reads.map(t => count(t.content))),
    tool_result_tokens: sum(results.map(t => count(t.content))),
    input_1: inputs[0], input_2: inputs[1], input_3: inputs[2], input_4: inputs[3],
    cumulative_input: sum(inputs),
  };
}

const root = process.argv[2];
const modes = ["off", "old", "raw", "sep", "new"];
const rows = modes.flatMap(mode => [1,2,3,4,5].map(i => measure(path.join(root, mode + "0" + i))));
const columns = Object.keys(rows[0]);
console.log(columns.join(","));
for (const row of rows) console.log(Object.values(row).join(","));
for (const mode of modes) {
  const group = rows.filter(r => r.tag.startsWith(mode));
  const stats = Object.fromEntries(columns.slice(1).map(k => [k, median(group.map(r => r[k]))]));
  console.error(mode, stats);
}
