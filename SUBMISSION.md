# EquiPulse — Base Builder Quest: Stocks Maxxing Season Submission Package

> **Program:** Base Builder Quest — Stocks Maxxing Season (`https://www.base.org/stocksmaxxing`)  
> **Track:** `Agentic Stock Finance`  
> **Cutoffs:** Application Cutoff Dec 5 · Final Submission Dec 12  
> **Live App (GitHub Pages):** https://ngominhtam1998.github.io/equipulse/  
> **90s Broadcast Demo Video:** https://github.com/ngominhtam1998/equipulse/releases/download/v1.0.0/equipulse_demo_90s.mp4 ([Release `v1.0.0`](https://github.com/ngominhtam1998/equipulse/releases/tag/v1.0.0) · [Direct Mirror](https://qu.ax/61mn2))  
> **GitHub Repo:** https://github.com/ngominhtam1998/equipulse  
> **Live Base Sepolia Vault (`84532`):** https://sepolia.basescan.org/address/0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006

---

## 1. Application Form Ready-to-Paste Answers

### Project Name
`EquiPulse`

### One-Line Tagline (<= 100 chars)
`Multiplier-aware autonomous research-to-portfolio rebalancing vault built for Base B20 tokenized stocks.`

### Track
`Agentic Stock Finance`

### Live Demo URL
`https://ngominhtam1998.github.io/equipulse/`

### 90-Second Broadcast Demo Video URL (`1920x1080 @ 30fps`, `91.23s`, `-14.0 LUFS`, `30.58 MiB`)
- **Direct MP4 (GitHub Release `v1.0.0`):** `https://github.com/ngominhtam1998/equipulse/releases/download/v1.0.0/equipulse_demo_90s.mp4`
- **GitHub Release Page:** `https://github.com/ngominhtam1998/equipulse/releases/tag/v1.0.0`
- **Direct Playable Mirror (`qu.ax`):** `https://qu.ax/61mn2`

### GitHub Repository URL
`https://github.com/ngominhtam1998/equipulse`

### Network & Deployment Verification (Base Sepolia `chainId 84532`)
- **EquiPulseAgentVault (`eqB20`):** `0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006` ([Basescan](https://sepolia.basescan.org/address/0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006))
- **EquiPulsePolicyRegistry:** `0xaE5Eb923E8d348f30703E0F778C828D08E571A3c` ([Basescan](https://sepolia.basescan.org/address/0xaE5Eb923E8d348f30703E0F778C828D08E571A3c))
- **EquiPulseNavOracle:** `0x8A958fb20B129779114DCF18229c353f835bf011` ([Basescan](https://sepolia.basescan.org/address/0x8A958fb20B129779114DCF18229c353f835bf011))
- **B20TestEquity Tokens:**
  - `ANTc` (Anthropic PBC): `0xcdE861a78D57f705AE3a7b1396A2de3F034366D6`
  - `AMDc` (AMD Inc.): `0xD64149bA428eC6a62834f3A9CBA1BCD1f8ADD8dc`
  - `SANc` (Banco Santander): `0x40aD5ceF8EF09C7a1De5dE4FC072E933a2DD4B4f`
  - `SKHYc` (SK Hynix): `0x10Ee8C2a961590E79051D08F7650d6b50768DB6c`
- **Headline Confirmed Base Sepolia Proof TXs (35 total, full table in `DEPLOYMENTS.md`):**
  - Non-US PolicyRegistry Attestation (`SG`): `0x1b9efb8860c5bf8a465c089f1d92a9472f76798d0688c00a53bbf27d132c40bb`
  - EIP-712 Signed Autonomous Agent Rebalance (`709 bps` turnover, `$40,000.00 -> $40,000.00` exact NAV conservation): `0xc55ceb13165a17734d6a528e4561dabde7e4614d978785ad0096bf112ee5e39c`
  - Live Base Mainnet `SANc` Dividend Multiplier Sync (`1.010571x`, zero dilution `$1.000000 -> $1.002818`): `0xc561b1425dc0340aa3bfe1104d0e28d1be4ce61bb4b24ae7b0cb90348a2fe4d8`
  - 2-for-1 `ANTc` Stock Split Zero-Distortion Proof (`$40,112.73 -> $40,112.73`, **`0 bps`** distortion): `0x61d6a6e8e60c237eb72f474127f842756c09c10ec5b07a5bcf362739efd128c9`
  - Extreme 8:1 Jump Circuit Breaker Trip (mirroring real Base Mainnet `SNDKc 8.0x`): `0xf7b1bea991ac6b90fd68902c8724142cf29e6b8984d55dde827a4c1763510ce6`

### Problem Statement (What breaks when agents trade Base B20 stocks today?)
Base's B20 tokenized stocks introduce real equity market mechanics that standard ERC-20 DeFi vaults and AI trading bots ignore:
1. **Corporate-Action Multipliers:** Live Base Mainnet B20 tokens already carry non-1.0 multipliers (`SNDKc = 8.00x`, `PMc = 1.5588x`, `INFYc = 1.0216x`, `SANc = 1.010571x`, `NVDAc = 1.00054x`, `AAPLc = 1.00050x`). A naive vault pricing `rawBalance * oraclePrice` suffers catastrophic fake NAV drops (`-50%` on a 2:1 split, `-87.5%` on an 8:1 split) or silently dilutes existing shareholders during dividend reinvestments.
2. **Stale Market-Hours NAV Feeds:** Tokenized stocks rely on Chainlink NAV feeds that update during equity market sessions — an autonomous agent must halt execution when a market-open feed goes stale without false-tripping on weekends.
3. **Unconstrained Agent Risk & Compliance:** Autonomous AI portfolio agents need cryptographically verifiable, deterministic on-chain guardrails (max single-asset concentration, max rebalance turnover, EIP-712 nonce/deadline replay protection, and on-chain Non-US PolicyRegistry gating).

### Solution & Technical Differentiation
EquiPulse combines three production-verified components:
1. **Live Base Mainnet B20 & Chainlink NAV Harvester (`$0` read-only):** Paginates all **436** Coinbase B20 tokenized stocks on Base, reads all **14** live on-chain Chainlink NAV feeds (`$45.90M` live Chainlink TVL including `ANTc`, `NVDAc`, `TSLAc`, `AAPLc`, `MSFTc`, `SPCXc`, `SNDKc`), and monitors all **13** active corporate-action multiplier divergences.
2. **Autonomous Research-to-Portfolio Agent Engine:** Computes deterministic inverse-volatility, liquidity-depth, oracle-quality, and dividend-compounding target weights using water-filling concentration capping (`<= 40%`) and linear turnover-budget clamping (`<= 25%`), hashes the full research thesis (`keccak256`), and signs an EIP-712 `ResearchAttestation` verified byte-for-byte on-chain.
3. **Multiplier-Normalized On-Chain Vault (`EquiPulseAgentVault`):** Computes `effectiveBalance = rawBalance * multiplier / 1e18` so splits produce **`0 bps`** share-price distortion and dividend reinvestments accrue cleanly with zero dilution. Enforces immutable US exclusion via `EquiPulsePolicyRegistry`, trips persistent circuit breakers on stale market-open NAVs or extreme `>2.5x` multiplier jumps (`SNDKc 8x` class), and keeps proportional `withdrawBasket()` open even when paused so users are never trapped.

### Compliance Confirmation (Official Rules §6.6)
EquiPulse strictly does **NOT** enable real-money tokenized stock trading for US users (or any users). Base Mainnet (`8453`) integration is strictly **read-only telemetry**, while all vault smart contracts and autonomous rebalance executions run exclusively on **Base Sepolia Testnet (`84532`)** with permanent on-chain US jurisdiction exclusion in `EquiPulsePolicyRegistry` and prominent UI compliance banners.

### Verification & Audit Evidence
- **33 / 33 Foundry tests passing** (`0` warnings): 28 unit/security tests, 4 fuzz tests (`256` runs each), and 3 stateful invariants (`64×32` calls including 525 live dividend multiplier mutations).
- **12 / 12 Node autonomous agent tests passing** (including EIP-712 cross-verification against Solidity).
- **35 confirmed Base Sepolia transactions** verifiable live on `sepolia.basescan.org` and queryable live from the browser via Base Sepolia RPC inside the Proof Explorer tab.

---

## 2. Ready-to-Post X (Twitter) Thread

**Tweet 1 (Hook):**
Tokenized stocks on @base aren't plain ERC-20s.

Right now on Base Mainnet:
• 436 live B20 equities
• $45.9M across 14 live Chainlink NAV feeds (including Anthropic $ANTc & SpaceX $SPCXc)
• 13 live corporate-action multipliers — including $SNDKc at 8.00x and $SANc at 1.0106x

Naive DeFi vaults & AI agents BREAK on stock splits. Meet **EquiPulse** 🧵👇

**Tweet 2 (The Hidden Bug in B20 Vaults):**
If a tokenized stock executes a 2-for-1 split (multiplier 1.0 → 2.0, NAV halves) or an 8-for-1 adjustment like live $SNDKc on Base:
❌ Naive ERC-20 vault (`rawBalance * price`): instant -50% to -87.5% fake NAV crash & mint-arbitrage exploit.
✅ EquiPulse (`raw * multiplier / 1e18 * navPrice`): **0.0000% (0 bps) distortion**, verified live on Base Sepolia.

**Tweet 3 (Autonomous Agent + Deterministic On-Chain Guardrails):**
Our autonomous research agent ingests live Base Mainnet B20 supplies, Chainlink NAV feeds, and corporate-action drift, computes inverse-vol risk-parity weights, and signs an EIP-712 `ResearchAttestation`:
• Max single-asset concentration: 40%
• Max turnover per epoch: 25%
• Nonce replay + low-s signature check
• Market-open staleness & >2.5x jump circuit breakers
• Immutable Non-US PolicyRegistry compliance

**Tweet 4 (Live Proofs & Open Source):**
Zero vaporware — verified end-to-end for #StocksMaxxing Season (@buildonbase):
✅ 33/33 Foundry unit + fuzz (256 runs) + stateful invariant tests
✅ 12/12 autonomous agent tests
✅ 7 contracts & 35 confirmed Base Sepolia TXs (queryable live from the UI!)

Live Terminal: https://ngominhtam1998.github.io/equipulse/
Code + Proofs: https://github.com/ngominhtam1998/equipulse

---

## 3. 90-Second Demo Video (`equipulse_demo_90s.mp4` — Rendered & Verified)

- **Rendered Broadcast File:** `demo_video/equipulse_demo_90s.mp4` (`1920x1080 @ 30fps`, `H.264 High / AAC 48kHz stereo`, `91.2333s`, `0.0000s` A/V sync delta, `-14.0 LUFS`, `-1.4 dBFS` true peak, `30.58 MiB`)
- **GitHub Release `v1.0.0`:** https://github.com/ngominhtam1998/equipulse/releases/download/v1.0.0/equipulse_demo_90s.mp4
- **Direct Playable Mirror:** https://qu.ax/61mn2
- **Reproducible Generator:** `python demo_video/build_demo_video.py` (`$0.00` — Edge TTS `en-US-BrianMultilingualNeural`, headless Chrome CDP DPR-2 live captures, 2-pass linear FFmpeg `loudnorm`)

- **[0:00–0:16] Beat 1 — Hook & The Real Base B20 Problem:**
  Open on EquiPulse's live Base Mainnet Screener showing **436 B20 stocks** and **$45.9M** across 14 live Chainlink NAV feeds (`ANTc $96.86`, `NVDAc $147.10`, `SPCXc $130.91`, `SNDKc $737.60`). Call out the real killer bug: 13 Base Mainnet B20 stocks already have active corporate-action multipliers (`SNDKc 8.00x`, `PMc 1.56x`, `SANc 1.0106x`).
- **[0:15–0:35] Corporate-Action Multiplier Inspector:**
  Switch to Tab 2 (`Corporate-Action Multiplier Inspector`). Show the red vs green valuation error bars: a naive ERC-20 vault loses **-87.50%** on an 8:1 adjustment (`SNDKc`) and dilutes holders on `SANc`'s live `+1.057%` dividend reinvestment. EquiPulse's `effectiveBalance = raw * multiplier / 1e18` holds exact **`0.00%` distortion**.
- **[0:35–0:60] Interactive Agentic Risk-Parity & Split-Stress Simulator:**
  Switch to Tab 3 (`Agentic Risk-Parity & Split Simulator`). Click `ANTc 2-for-1 Stock Split` (EquiPulse share price stays `$1.0000` while Naive Vault crashes to `$0.8750`!), then click `SNDKc-Class 8:1 Jump` to show the circuit breaker latching while keeping `withdrawBasket()` open, then `US Person Deposit` showing `EquiPulsePolicyRegistry` blocking US addresses on-chain. Highlight the live EIP-712 `ResearchAttestation` JSON payload.
- **[0:60–0:82] Live Base Sepolia On-Chain Proof Explorer:**
  Switch to Tab 4 (`Live Base Sepolia Proof Explorer`). Click **`Query Live Base Sepolia RPC`** to pull live on-chain NAV (`$40,112.73`), share price (`$1.002818`), `agentNonce = 1`, and `HEALTHY` breaker status straight from `https://sepolia.base.org`. Scroll through the 7 deployed contracts and 35 confirmed Basescan Sepolia transactions (EIP-712 rebalance, `SANc 1.0106x` dividend sync, 2:1 split `0 bps` proof, 8:1 breaker trip & reset).
- **[0:82–0:90] Closing & Compliance Callout:**
  Highlight 33/33 Foundry fuzz/invariant tests + 12/12 agent tests, Non-US read-only Mainnet + Base Sepolia compliance architecture, GitHub repo, and live GitHub Pages URL for **Base Builder Quest: Stocks Maxxing Season**.
