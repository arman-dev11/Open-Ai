# Configuration

Single source: `arb_bot/config.py` (`BotConfig`, frozen dataclass).
Defaults are offline-safe. Diagnose with:

```
python3 -m arb_bot config
```

## Fields (defaults)

| Field | Default | Notes |
|---|---|---|
| `execution_mode` | `"disabled"` | **Only legal value.** Anything else raises `ConfigError`. There is no live-execution mode in this architecture. |
| `chain_id` | `42161` | Arbitrum One |
| `borrow_token` / `token_decimals` | `USDC` / `6` | Explicit smallest-unit accounting |
| `premium_ppm` | `500` | Aave V3 default 0.05%; explicit input, never hidden |
| `gas_units`, `gas_safety_bps`, `slippage_buffer_bps` | `350000`, `15000` (1.5×), `10` | Mirrors `CostAssumptions` defaults |
| `min_profit_smallest` | `1000000` | $1.00 at 6dp — configurable convention, not a sufficiency claim |
| `eth_price_in_token` | `"3000"` | Decimal string; feed live in live modes |
| `l1_basefee_wei` | `20000000000` | Assumption basis for offline mode (labelled ASSUMED) |
| `l1_basis_mode` | `"assumed"` | `assumed` \| `missing` (⇒ cost-incomplete) \| `observed_estimate` (needs live source) |
| `max_observation_age_seconds` | `3600` | Staleness gate vs snapshot-derived reference time |
| `simulation_deadline_seconds` | `300` | Executor deadline is `block.timestamp`-based |
| `max_evals_per_direction` | `200` | Scanner bound |
| `storage_namespace` | `"architecture-dev-"` | Output files never collide with frozen collector data |
| `allow_anvil_simulation` | `False` | Anvil backend stays NOT RUN until explicitly allowed + prerequisites present |

## Environment variables

Only **presence booleans** are ever read for diagnostics; values are
never printed, stored, or placed in reports/artifacts:

- `ARBITRUM_RPC_URL` — read-only endpoint (live modes only; offline
  slice needs no RPC). Referenced by name (`RPC_ENV_NAME`) in code.
- `ARB_ETH_PRICE_USDC` — existing backtest default override.

No wallet, key, seed, or signing configuration exists anywhere in this
architecture, by design.
