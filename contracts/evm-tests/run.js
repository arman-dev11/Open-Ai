// Local-EVM execution tests for AtomicArbExecutor using solc-js + ganache + ethers.
// These run the REAL compiled bytecode (executor + mocks in contracts/test/mocks)
// on a local EVM. They are NOT mainnet-fork tests and prove nothing about live
// Arbitrum prices/liquidity. The Foundry suite (contracts/test/*.t.sol) is the
// canonical test suite; this harness exists because the Foundry binary cannot be
// downloaded in some sandboxes (release-asset egress blocked) — it provides
// equivalent execution evidence anywhere Node + npm registry are available.
//
// Contracts are compiled with evmVersion "paris" because ganache 7.9's EVM
// rejects Cancun opcodes (PUSH0) emitted by solc 0.8.26 defaults. Logic is
// identical; only opcode selection differs. contracts/compile.js keeps defaults.
//
// Usage: cd contracts && npm ci && npm run test:evm
const fs = require("fs");
const path = require("path");
const solc = require("../node_modules/solc");
const ganache = require("ganache");
const { ethers } = require("ethers");

const ROOT = path.join(__dirname, "..", "..");

function compileAll() {
  const files = ["contracts/AtomicArbExecutor.sol", "contracts/test/mocks/Mocks.sol"];
  const sources = {};
  for (const f of files) sources[f] = { content: fs.readFileSync(path.join(ROOT, f), "utf8") };
  const input = {
    language: "Solidity", sources,
    settings: { evmVersion: "paris", optimizer: { enabled: true, runs: 200 },
      outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } } },
  };
  const out = JSON.parse(solc.compile(JSON.stringify(input)));
  const errs = (out.errors || []).filter((e) => e.severity === "error");
  if (errs.length) { errs.forEach((e) => console.error(e.formattedMessage)); process.exit(1); }
  const art = {};
  for (const f of Object.keys(out.contracts))
    for (const c of Object.keys(out.contracts[f])) art[c] = out.contracts[f][c];
  return art;
}

async function deployAll(ep, signer, arts) {
  const deploy = async (name, args = []) => {
    const f = new ethers.ContractFactory(arts[name].abi, arts[name].evm.bytecode.object, signer);
    const c = await f.deploy(...args); await c.waitForDeployment(); return c;
  };
  const usdc = await deploy("MockERC20", ["Mock USDC", "USDC", 6]);
  const weth = await deploy("MockERC20", ["Mock WETH", "WETH", 18]);
  const pool = await deploy("MockPool");
  const routerA = await deploy("MockRouter");
  const routerB = await deploy("MockRouter");
  const executor = await deploy("AtomicArbExecutor", [await pool.getAddress()]);
  await (await usdc.mint(await pool.getAddress(), 100_000_000n * 10n ** 6n)).wait();
  await (await weth.mint(await routerA.getAddress(), 1_000_000n * 10n ** 18n)).wait();
  await (await usdc.mint(await routerB.getAddress(), 100_000_000n * 10n ** 6n)).wait();
  await (await routerA.setRate(10n ** 18n, 3_000_000_000n)).wait();   // USDC->WETH @3000
  await (await routerB.setRate(3_060_000_000n, 10n ** 18n)).wait();  // WETH->USDC @3060
  await (await executor.setRouterAllowed(await routerA.getAddress(), true)).wait();
  await (await executor.setRouterAllowed(await routerB.getAddress(), true)).wait();
  return { ep, usdc, weth, pool, routerA, routerB, executor };
}

const BORROW = 10_000n * 10n ** 6n;
const expMid = (a) => (a * 10n ** 18n) / 3_000_000_000n;
const expOut = (a) => (expMid(a) * 3_060_000_000n) / 10n ** 18n;

async function execute(env, signer, amount, opts = {}) {
  const latest = await env.ep.getBlock("latest");
  const minA = opts.minA !== undefined ? opts.minA : (expMid(amount) * 99n) / 100n;
  const minB = opts.minB !== undefined ? opts.minB : (expOut(amount) * 99n) / 100n;
  const dl = opts.deadline !== undefined ? opts.deadline : latest.timestamp + 600;
  return env.executor.connect(signer).executeArbitrage(
    await env.usdc.getAddress(), amount,
    await env.routerA.getAddress(), await env.routerB.getAddress(),
    [await env.usdc.getAddress(), await env.weth.getAddress()],
    [await env.weth.getAddress(), await env.usdc.getAddress()],
    minA, minB, 1_000_000n, dl);
}

let passed = 0, failed = 0;
function check(name, cond, extra = "") {
  console.log((cond ? "PASS " : "FAIL ") + name + (cond ? "" : " " + extra));
  if (cond) passed++; else failed++;
}
async function expectRevert(name, promise) {
  try { const tx = await promise; await tx.wait(); check(name, false, "(tx succeeded)"); }
  catch (e) { check(name, true); }
}

(async () => {
  const arts = compileAll();
  const gp = ganache.provider({ logging: { quiet: true } });
  const ep = new ethers.BrowserProvider(gp, undefined, { pollingInterval: 100 });
  const owner = await ep.getSigner(0);
  const attacker = await ep.getSigner(1);
  const ownerAddr = await owner.getAddress();

  { // 1. Successful profitable execution
    const env = await deployAll(ep, owner, arts);
    const poolBefore = await env.usdc.balanceOf(await env.pool.getAddress());
    await (await execute(env, owner, BORROW)).wait();
    check("success: pool repaid principal+premium",
      (await env.usdc.balanceOf(await env.pool.getAddress())) === poolBefore + (BORROW * 5n) / 10_000n);
    check("success: owner swept profit > $1", (await env.usdc.balanceOf(ownerAddr)) > 1_000_000n);
    check("success: executor retains zero USDC", (await env.usdc.balanceOf(await env.executor.getAddress())) === 0n);
  }
  { // 2. Unprofitable execution reverts atomically
    const env = await deployAll(ep, owner, arts);
    await (await env.routerB.setRate(2_900_000_000n, 10n ** 18n)).wait();
    await expectRevert("unprofitable: adverse rates revert", execute(env, owner, BORROW));
  }
  { // 3. Pre-existing balance cannot mask a loss (delta accounting)
    const env = await deployAll(ep, owner, arts);
    await (await env.usdc.mint(await env.executor.getAddress(), 5_000_000n * 10n ** 6n)).wait();
    await (await env.routerB.setRate(2_900_000_000n, 10n ** 18n)).wait();
    await expectRevert("pre-existing $5M cannot mask losing trade", execute(env, owner, BORROW));
    check("pre-existing balance intact after revert",
      (await env.usdc.balanceOf(await env.executor.getAddress())) === 5_000_000n * 10n ** 6n);
  }
  { // 4. Unauthorized caller
    const env = await deployAll(ep, owner, arts);
    await expectRevert("non-owner executeArbitrage reverts", execute(env, attacker, BORROW));
  }
  { // 5. Past deadline
    const env = await deployAll(ep, owner, arts);
    await expectRevert("past deadline reverts", execute(env, owner, BORROW, { deadline: 1 }));
  }
  { // 6. Malformed router returndata
    const env = await deployAll(ep, owner, arts);
    await (await env.routerA.setMode(2)).wait();
    await expectRevert("malformed router returndata reverts", execute(env, owner, BORROW));
  }
  { // 7. Zero-output router (zero-liquidity analogue)
    const env = await deployAll(ep, owner, arts);
    await (await env.routerA.setRate(0n, 1n)).wait();
    await expectRevert("zero-output router reverts", execute(env, owner, BORROW, { minA: 1n, minB: 1n }));
  }
  { // 8. Excessive premium kills the trade
    const env = await deployAll(ep, owner, arts);
    await (await env.pool.setPremiumBps(500)).wait();
    await expectRevert("5% premium vs 2% spread reverts unprofitable", execute(env, owner, BORROW));
  }
  console.log(`\nTOTAL: ${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error("HARNESS ERROR", e.message || e); process.exit(2); });
