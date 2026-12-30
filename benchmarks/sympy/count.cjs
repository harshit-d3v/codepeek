const fs = require("node:fs"), path = require("node:path");
const enc = require("js-tiktoken").getEncoding("o200k_base");
const count = file => enc.encode(fs.readFileSync(path.join(process.argv[2], file), "utf8")).length;
for (const mode of ["plain", "previous", "locate", "body"]) {
  const schema = mode === "plain" ? 0 : count(mode === "previous" ? "previous.schema" : "next.schema");
  const lookup = count(mode + ".lookup");
  const source = mode === "body" ? 0 : count(mode + ".source");
  console.log({mode, lookup, source, total: lookup + source, schema});
}
