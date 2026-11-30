# EquiPulse — Multiplier-Aware Autonomous B20 Stock Finance on Base

> **Base Builder Quest: Stocks Maxxing Season** · Track: **Agentic Stock Finance**  
> **Live Demo:** https://ngominhtam1998.github.io/equipulse/  
> **Live Base Sepolia Vault (`84532`):** [`0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006`](https://sepolia.basescan.org/address/0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006)  
> **Compliance Notice:** Strictly **read-only Base Mainnet (`8453`) telemetry** paired with a **Base Sepolia (`84532`) testnet vault**. Real-money tokenized stock trading is NOT enabled and US persons are permanently blocked on-chain via `EquiPulsePolicyRegistry`.

---

## Why EquiPulse Exists

Coinbase's **B20 tokenized stocks on Base** are not ordinary ERC-20 tokens. Live Base Mainnet telemetry reveals three institutional mechanics that break naive DeFi vaults and AI trading agents:

1. **Corporate-Action Multipliers (`multiplier != 1`):** Live B20 stocks adjust share-to-token ratios for dividends and stock splits — right now on Base Mainnet, **`SNDKc` sits at `8.00x`**, **`PMc` at `1.5588x`**, **`INFYc` at `1.0216x`**, and **`SANc` at `1.010571x`** (plus `NVDAc`, `AAPLc`, `GOOGLc`, `METAc`). A naive vault pricing `rawBalance * oraclePrice` suffers an immediate **-50% to -87.5% fake NAV crash** on splits or silent holder dilution on dividend reinvestments.
2. **Equity Market-Hours Chainlink NAV Feeds:** Base hosts **14 live Chainlink NAV feeds** (`$45.9M+` TVL across `ANTc`, `NVDAc`, `TSLAc`, `AAPLc`, `MSFTc`, `METAc`, `GOOGLc`, `AMZNc`, `SNDKc`, `SPCXc`, `COINc`, `CRCLc`, `MSTRc`, `INTCc`). Autonomous agents must distinguish market-open stale-oracle failures from closed-market weekend windows.
3. **On-Chain PolicyRegistry Compliance (`0x8453000000000000000000000000000000000002`):** Non-US eligibility must be enforced on every mint, transfer, deposit, withdrawal, and vault share transfer.

**EquiPulse** solves all three end-to-end with a **multiplier-normalized EIP-712 Autonomous Research-to-Portfolio Rebalancing Vault**, live Base Mainnet telemetry harvester, and interactive institutional terminal.

---

## Architecture

```text
Base Mainnet (8453, Read-Only $0)               Autonomous Research Agent (Node.js)
┌──────────────────────────────────┐            ┌──────────────────────────────────────┐
│ Coinbase B20 API (436 equities)  │───────────▶│ Multi-Factor Inverse-Vol Risk Parity │
│ Chainlink NAV Feeds (14 feeds)   │            │ Water-Filling Cap (<=40%) + Turnover │
│ Corporate-Action Multipliers (13)│            │ Budget Clamp (<=25%) + Staleness Gate│
└──────────────────────────────────┘            │ Signs EIP-712 ResearchAttestation    │
                                                └──────────────────┬───────────────────┘
                                                                   │
                                                                   ▼
Base Sepolia Testnet (84532, Live Verified)     ┌──────────────────────────────────────┐
┌──────────────────────────────────┐            │ EquiPulseAgentVault (eqB20)          │
│ EquiPulsePolicyRegistry          │◀──────────▶│ • effectiveBalance = raw*mult / 1e18 │
│ • Permanent US exclusion ("US")  │            │ • Zero dilution on dividends/splits  │
│ • Non-US attestation check       │            │ • Nonce replay + low-s EIP-712 check │
├──────────────────────────────────┤            │ • 8:1 multiplier jump circuit breaker│
│ EquiPulseNavOracle               │◀──────────▶│ • Withdrawals stay open during pause │
│ • Staleness + Deviation guards   │            └──────────────────────────────────────┘
└──────────────────────────────────┘
```

---

## Verified Proof & Test Results

| Verification Layer | Result | Details |
|---|---|---|
| **Foundry Unit, Fuzz & Invariant Suite** | **33 / 33 PASS** (`0` warnings) | 28 unit/security tests + 4 fuzz tests (`256` runs each = `1,024` cases) + 3 stateful invariants (`64×32 = 2,048` calls including 525 live multiplier mutations) |
| **Autonomous Research Agent Suite** | **12 / 12 PASS** | Live Base Mainnet harvest assertions, concentration/turnover clamping, staleness gate, `SNDKc 8x` breaker detection, byte-for-byte EIP-712 Solidity digest verification |
| **Live Base Sepolia Deployment (`84532`)** | **7 Contracts · 35 Confirmed TXs** | Full deployment, Non-US attestation (US revert verified), NAV sync, `$40,000` normalized deposit, EIP-712 rebalance (`709 bps` turnover, `$40,000.00 -> $40,000.00`), live `SANc 1.010571x` accrual (`$1.000000 -> $1.002818`), 2:1 `ANTc` split (**`0 bps` distortion**), and 8:1 circuit breaker trip & clean reset. See [DEPLOYMENTS.md](./DEPLOYMENTS.md). |

---

## Quick Start

```bash
# 1. Harvest fresh live Base Mainnet B20 catalog (436 tokens) & 14 Chainlink NAV feeds ($0 read-only)
npm run fetch:live

# 2. Run Foundry smart-contract unit + fuzz + invariant test suite (33 tests)
cd contracts && forge test -vv

# 3. Run autonomous research agent unit tests (12 tests) & dry-run rebalance thesis
cd ..
npm run test:agent
npm run agent:plan

# 4. Serve the institutional terminal locally
npx serve web
```

---

## Repository Structure

- [`contracts/src/EquiPulsePolicyRegistry.sol`](./contracts/src/EquiPulsePolicyRegistry.sol) — On-chain Non-US compliance registry mirroring Base's `0x8453...0002` (immutable US restriction).
- [`contracts/src/B20TestEquity.sol`](./contracts/src/B20TestEquity.sol) — B20 tokenized stock standard (`decimals=8`, `1e18` multiplier, `effectiveBalanceOf`, pause & PolicyRegistry hooks).
- [`contracts/src/EquiPulseNavOracle.sol`](./contracts/src/EquiPulseNavOracle.sol) — Chainlink-compatible NAV oracle with market-open staleness & deviation guards + split override.
- [`contracts/src/EquiPulseAgentVault.sol`](./contracts/src/EquiPulseAgentVault.sol) — Multiplier-aware autonomous EIP-712 rebalancing vault (`eqB20`) with deterministic risk guardrails and watchdog circuit breakers.
- [`contracts/test/EquiPulse.t.sol`](./contracts/test/EquiPulse.t.sol) — 33 unit, fuzz, and stateful invariant tests.
- [`agent/fetch_live_base_stocks.mjs`](./agent/fetch_live_base_stocks.mjs) — Live Base Mainnet B20 & Chainlink NAV harvester (`$0.00` read-only).
- [`agent/research_agent.mjs`](./agent/research_agent.mjs) — Deterministic risk-parity portfolio planner, corporate-action drift detector, and EIP-712 attestation signer.
- [`agent/deploy_and_prove_sepolia.mjs`](./agent/deploy_and_prove_sepolia.mjs) — Reproducible Base Sepolia deployment & live on-chain proof script.
- [`web/`](./web/) & [`docs/`](./docs/) — Zero-bundler institutional Base-blue & obsidian frontend (deployed on GitHub Pages).
- [`DEPLOYMENTS.md`](./DEPLOYMENTS.md) — Complete Base Sepolia contract addresses, verified invariants, and 35 clickable Basescan TX hashes.
- [`SUBMISSION.md`](./SUBMISSION.md) — Base Builder Quest: Stocks Maxxing Season application answers, X thread, and 90-second demo video script.
