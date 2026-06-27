# PowerSell Dedicated PAPER Bots

Branch: `codex/dedicated-paper-bots-v1`

Hard invariants:

- PAPER only
- `EXECUTION=false`
- `LIVE_BLOCKED=true`
- 500 USDC independent paper equity per bot
- 7 USDC maximum planned risk per trade
- -21 USDC independent daily stop per bot
- max 5x simulated futures leverage
- symbols: BTCUSDC, ETHUSDC, SOLUSDC, BNBUSDC
- separate state, logs and runtime lock under `C:\PowerSellDataV2_BOTS\<bot_id>`
- SPOT SHORT is synthetic paper accounting only; no borrow and no real order
- reset and credential-changing commands are blocked by the dedicated launcher

## Bots

### `pullback_ema25_spot_long`

- strategy: `pullback_ema25`
- market: `SPOT`
- side: `LONG`
- run: `& .\bots\pullback_ema25_spot_long\run.ps1`
- validate: `& .\bots\pullback_ema25_spot_long\run.ps1 --validate-paper-state`

### `pullback_ema25_spot_short`

- strategy: `pullback_ema25`
- market: `SPOT`
- side: `SHORT`
- run: `& .\bots\pullback_ema25_spot_short\run.ps1`
- validate: `& .\bots\pullback_ema25_spot_short\run.ps1 --validate-paper-state`

### `pullback_ema25_futures_long`

- strategy: `pullback_ema25`
- market: `FUTURES`
- side: `LONG`
- run: `& .\bots\pullback_ema25_futures_long\run.ps1`
- validate: `& .\bots\pullback_ema25_futures_long\run.ps1 --validate-paper-state`

### `pullback_ema25_futures_short`

- strategy: `pullback_ema25`
- market: `FUTURES`
- side: `SHORT`
- run: `& .\bots\pullback_ema25_futures_short\run.ps1`
- validate: `& .\bots\pullback_ema25_futures_short\run.ps1 --validate-paper-state`

### `quick_scalp_spot_long`

- strategy: `quick_scalp_pullback`
- market: `SPOT`
- side: `LONG`
- run: `& .\bots\quick_scalp_spot_long\run.ps1`
- validate: `& .\bots\quick_scalp_spot_long\run.ps1 --validate-paper-state`

### `quick_scalp_spot_short`

- strategy: `quick_scalp_pullback`
- market: `SPOT`
- side: `SHORT`
- run: `& .\bots\quick_scalp_spot_short\run.ps1`
- validate: `& .\bots\quick_scalp_spot_short\run.ps1 --validate-paper-state`

### `quick_scalp_futures_long`

- strategy: `quick_scalp_pullback`
- market: `FUTURES`
- side: `LONG`
- run: `& .\bots\quick_scalp_futures_long\run.ps1`
- validate: `& .\bots\quick_scalp_futures_long\run.ps1 --validate-paper-state`

### `quick_scalp_futures_short`

- strategy: `quick_scalp_pullback`
- market: `FUTURES`
- side: `SHORT`
- run: `& .\bots\quick_scalp_futures_short\run.ps1`
- validate: `& .\bots\quick_scalp_futures_short\run.ps1 --validate-paper-state`

### `breakout_momentum_spot_long`

- strategy: `breakout_momentum`
- market: `SPOT`
- side: `LONG`
- run: `& .\bots\breakout_momentum_spot_long\run.ps1`
- validate: `& .\bots\breakout_momentum_spot_long\run.ps1 --validate-paper-state`

### `breakout_momentum_spot_short`

- strategy: `breakout_momentum`
- market: `SPOT`
- side: `SHORT`
- run: `& .\bots\breakout_momentum_spot_short\run.ps1`
- validate: `& .\bots\breakout_momentum_spot_short\run.ps1 --validate-paper-state`

### `breakout_momentum_futures_long`

- strategy: `breakout_momentum`
- market: `FUTURES`
- side: `LONG`
- run: `& .\bots\breakout_momentum_futures_long\run.ps1`
- validate: `& .\bots\breakout_momentum_futures_long\run.ps1 --validate-paper-state`

### `breakout_momentum_futures_short`

- strategy: `breakout_momentum`
- market: `FUTURES`
- side: `SHORT`
- run: `& .\bots\breakout_momentum_futures_short\run.ps1`
- validate: `& .\bots\breakout_momentum_futures_short\run.ps1 --validate-paper-state`


## Installation package

From the extracted package root, run manually in PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\INSTALL_DEDICATED_BOTS.ps1 -CommitAndPush
```

The installer:

1. refuses a dirty worktree;
2. refuses a running PowerSell loop;
3. validates the existing paper state;
4. creates a full code backup and Git bundle;
5. checks out `codex/dedicated-paper-bots-v1`;
6. copies the twelve bot folders;
7. runs the dedicated test file;
8. runs the complete pytest suite;
9. validates the original paper state again;
10. optionally commits, pushes, and opens a draft PR.

It never deletes the old state or data.

Read-only smoke test after installation:

```powershell
.\SMOKE_TEST_ALL_12_BOTS.ps1
```

Manual simultaneous PAPER start, intended for the later VPS phase:

```powershell
.\START_ALL_12_BOTS_PAPER.ps1 -IntervalSeconds 60
```

Do not use the simultaneous launcher on the laptop before the sequential smoke test and resource review.
