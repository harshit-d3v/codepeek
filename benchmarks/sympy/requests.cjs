// Count the actual OpenCode requests captured by the loopback replay provider.
const fs = require("node:fs"), path = require("node:path");
const enc = require("js-tiktoken").getEncoding("o200k_base");
const count = value => enc.encode(typeof value === "string" ? value : JSON.stringify(value)).length;
const sum = values => values.reduce((a,b) => a + b, 0);
const root = process.argv[2];
const rows = [];
for (const name of fs.readdirSync(root).sort()) {
  if (!/^(previous|plain|next)-\d+$/.test(name)) continue;
  const read = file => JSON.parse(fs.readFileSync(path.join(root, name, file), "utf8"));
  const {mode, seconds, steps, tests} = read("metrics.json");
  const requests = Array.from({length:steps}, (_,i) => read("req" + i + ".json"));
  const results = requests.at(-1).messages.filter(m => m.role === "tool");
  if (results.length !== (mode === "next" ? 4 : 9)) throw Error("incomplete run");
  const inputs = requests.map(({messages, tools}) => count({messages, tools}));
  rows.push({
    name, steps, calls: results.length, opencode_ms: Math.round(seconds*1000),
    with_checks_ms: Math.round((seconds+tests)*1000), schemas: count(requests[0].tools),
    retrieval: sum(results.slice(0,-3).map(m => count(m.content))),
    input: sum(inputs)
  });
}
console.log(Object.keys(rows[0]).join(","));
for (const row of rows) console.log(Object.values(row).join(","));
