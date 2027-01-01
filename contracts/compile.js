// Compile AtomicArbExecutor.sol with solc-js (no network at compile time).
// Usage: cd contracts && npm install solc@0.8.26 && node compile.js
const fs = require("fs");
const path = require("path");
const solc = require("solc");

const filePath = path.join(__dirname, "AtomicArbExecutor.sol");
const input = {
  language: "Solidity",
  sources: { "AtomicArbExecutor.sol": { content: fs.readFileSync(filePath, "utf8") } },
  settings: {
    optimizer: { enabled: true, runs: 200 },
    outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } },
  },
};

const output = JSON.parse(solc.compile(JSON.stringify(input)));
const errors = (output.errors || []).filter((e) => e.severity === "error");
if (errors.length > 0) {
  for (const e of errors) console.error(e.formattedMessage);
  process.exit(1);
}
for (const w of (output.errors || []).filter((e) => e.severity === "warning")) {
  console.warn("warning:", w.formattedMessage);
}
const artifact =
  output.contracts["AtomicArbExecutor.sol"]["AtomicArbExecutor"];
console.log(`solc version: ${solc.version()}`);
console.log(`bytecode bytes: ${artifact.evm.bytecode.object.length / 2}`);
console.log(`abi functions: ${artifact.abi.filter((f) => f.type === "function").map((f) => f.name).join(", ")}`);
