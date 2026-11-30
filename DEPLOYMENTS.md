# EquiPulse — Live Base Sepolia (`84532`) Deployments & On-Chain Proof

> **Network:** Base Sepolia Testnet (`chainId: 84532`) · **Timestamp:** `2026-11-30T13:09:13.852Z`  
> **Deployer / Authorized Research Agent:** [`0x338eE75b063883A23BFC1b8928a0b282df9C864C`](https://sepolia.basescan.org/address/0x338eE75b063883A23BFC1b8928a0b282df9C864C)  
> **Total Testnet Gas Spent:** `0.00006559670661452 ETH` across **35 confirmed transactions** (`0.000821954509294591 ETH` remaining) · **$0.00 Mainnet Cost**

## Deployed Contracts (Base Sepolia)

| Contract | Address | Base Mainnet B20 Reference | Explorer |
|---|---|---|---|
| **EquiPulsePolicyRegistry** | `0xaE5Eb923E8d348f30703E0F778C828D08E571A3c` | `0x8453000000000000000000000000000000000002` | [View on Basescan](https://sepolia.basescan.org/address/0xaE5Eb923E8d348f30703E0F778C828D08E571A3c) |
| **EquiPulseNavOracle** | `0x8A958fb20B129779114DCF18229c353f835bf011` | Chainlink NAV Feeds (`latestRoundData`) | [View on Basescan](https://sepolia.basescan.org/address/0x8A958fb20B129779114DCF18229c353f835bf011) |
| **EquiPulseAgentVault (`eqB20`)** | `0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006` | Multi-Stock B20 Rebalancing Vault | [View on Basescan](https://sepolia.basescan.org/address/0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006) |
| **B20TestEquity `ANTc`** | `0xcdE861a78D57f705AE3a7b1396A2de3F034366D6` | `0xb20000000000000000000016e38FD364d271Ba28` | [View on Basescan](https://sepolia.basescan.org/address/0xcdE861a78D57f705AE3a7b1396A2de3F034366D6) |
| **B20TestEquity `AMDc`** | `0xD64149bA428eC6a62834f3A9CBA1BCD1f8ADD8dc` | `0xB2000000000000000000000d8Ce462E99ee7A47B` | [View on Basescan](https://sepolia.basescan.org/address/0xD64149bA428eC6a62834f3A9CBA1BCD1f8ADD8dc) |
| **B20TestEquity `SANc`** | `0x40aD5ceF8EF09C7a1De5dE4FC072E933a2DD4B4f` | `0xB20000000000000000000017BB66E9301E913A99` | [View on Basescan](https://sepolia.basescan.org/address/0x40aD5ceF8EF09C7a1De5dE4FC072E933a2DD4B4f) |
| **B20TestEquity `SKHYc`** | `0x10Ee8C2a961590E79051D08F7650d6b50768DB6c` | `0xb200000000000000000000187f7071D6E321a7d2` | [View on Basescan](https://sepolia.basescan.org/address/0x10Ee8C2a961590E79051D08F7650d6b50768DB6c) |

## Verified On-Chain Invariants (Live Base Sepolia)

- **Non-US PolicyRegistry Enforcement:** US attestation (`"US"`) strictly reverted on-chain (`us_jurisdiction_blocked_onchain = true`); Non-US participant (`"SG"`) attested.
- **Initial Normalized Basket NAV:** `$40000.00` (`$1.000000/share`, weights `2500 / 2500 / 2500 / 2499 bps`).
- **EIP-712 Autonomous Agent Rebalance:** Digest matched `EquiPulseAgentVault.hashResearchAttestation()` byte-for-byte; rebalanced to `3043 / 1900 / 2665 / 2389 bps` (turnover `709 bps <= 2500 bps`, max concentration `3043 bps <= 4000 bps`); NAV conserved (`$40000.00 -> $40000.00`).
- **Live Base Mainnet `SANc` Dividend Multiplier (`1.010571x`):** Share price accrued cleanly from `$1.000000` to `$1.002818` with zero dilution.
- **2-for-1 Stock Split Invariant (`ANTc` `2.0x` mult + `0.5x` NAV):** Pre-split NAV `$40112.73` -> Post-split NAV `$40112.73`; Share price `$1.002818` -> `$1.002818` (**`0 bps` distortion**).
- **8:1 Extreme Corporate Action Circuit Breaker (mirroring real Base Mainnet `SNDKc 8.0x`):** `syncCorporateAction` persistently latched `circuitBreakerTripped = true` (`CircuitBreakerTripped` emitted on-chain), then reset cleanly via `resetCircuitBreaker()` (`final_vault_healthy = true`).

## Confirmed Base Sepolia Transactions

| # | Stage | Action | Block | Gas | Transaction |
|---|---|---|---|---|---|
| 1 | `1_DEPLOY` | Deploy EquiPulsePolicyRegistry (Base B20 Non-US Compliance Mirror) | `65609661` | `581160` | [`0x1e104f16cf70...`](https://sepolia.basescan.org/tx/0x1e104f16cf70f8850a5a611fcbd22f22c26180174e2a767d6423186033f3f6da) |
| 2 | `1_DEPLOY` | Deploy EquiPulseNavOracle (Chainlink NAV Mirror + Staleness/Deviation Guard) | `65609677` | `674069` | [`0xa41228288a1e...`](https://sepolia.basescan.org/tx/0xa41228288a1e6ed61ac5d3080c1c130c80ba47a178d5d9248212ddfa185d9eeb) |
| 3 | `1_DEPLOY` | Deploy B20TestEquity ANTc (Mainnet ref 0xb2000000...) | `65609697` | `881767` | [`0x252dfe768c07...`](https://sepolia.basescan.org/tx/0x252dfe768c07186dfb64ab14a5ca5379fa568ce4b5f540467a6d7d704a4a1ba8) |
| 4 | `1_DEPLOY` | Deploy B20TestEquity AMDc (Mainnet ref 0xB2000000...) | `65609712` | `926564` | [`0x901703b5168c...`](https://sepolia.basescan.org/tx/0x901703b5168c52130a1065a39447d2f1aee3c70b2b111c4602567135d49fc2d7) |
| 5 | `1_DEPLOY` | Deploy B20TestEquity SANc (Mainnet ref 0xB2000000...) | `65609723` | `904105` | [`0x489aeb6fcbc2...`](https://sepolia.basescan.org/tx/0x489aeb6fcbc2ced0b4b27ae3bea54819c06f295525ab09eff2d9308f6221498e) |
| 6 | `1_DEPLOY` | Deploy B20TestEquity SKHYc (Mainnet ref 0xb2000000...) | `65609740` | `881767` | [`0xa74708623c81...`](https://sepolia.basescan.org/tx/0xa74708623c81ddb2192882db795456db4a746627d0e6c54c73904dedda67b646) |
| 7 | `1_DEPLOY` | Deploy EquiPulseAgentVault (Multiplier-Aware Autonomous Rebalancing Vault) | `65609757` | `3182337` | [`0xeb2f59d58125...`](https://sepolia.basescan.org/tx/0xeb2f59d58125319734b12214328e4e9964407fe9ae3aaa57162e7c913358253a) |
| 8 | `2_COMPLIANCE` | Register EquiPulseAgentVault as PolicyRegistry system contract | `65609770` | `47885` | [`0x32a0704e41ff...`](https://sepolia.basescan.org/tx/0x32a0704e41fff10202618f34f22ab124211d676e2cd50715b432f91ad1aa6784) |
| 9 | `2_COMPLIANCE` | Attest Non-US eligible participant (SG) on EquiPulsePolicyRegistry | `65609782` | `73983` | [`0x1b9efb8860c5...`](https://sepolia.basescan.org/tx/0x1b9efb8860c5bf8a465c089f1d92a9472f76798d0688c00a53bbf27d132c40bb) |
| 10 | `3_ORACLE_SYNC` | Sync ANTc NAV ($96.855, source=chainlink_base_mainnet) | `65609799` | `117420` | [`0x132dcca6be0d...`](https://sepolia.basescan.org/tx/0x132dcca6be0dde4836f8de5bebea3118f0678d7b750f14acd9f1ec2364817a91) |
| 11 | `3_ORACLE_SYNC` | Sync AMDc NAV ($138.400, source=reference_benchmark) | `65609807` | `116902` | [`0x5cc5ba7c682d...`](https://sepolia.basescan.org/tx/0x5cc5ba7c682d5edd37b67ee52eb65c3ddd041c304a2dea234c0144db94f3ccc4) |
| 12 | `3_ORACLE_SYNC` | Sync SANc NAV ($5.420, source=reference_benchmark) | `65609820` | `116902` | [`0x7d1ecd512848...`](https://sepolia.basescan.org/tx/0x7d1ecd512848865ce43a5aaa31b4dd7f428b423bf58f70932c65c26ec761d114) |
| 13 | `3_ORACLE_SYNC` | Sync SKHYc NAV ($146.200, source=reference_benchmark) | `65609832` | `116902` | [`0x4eac0bcae247...`](https://sepolia.basescan.org/tx/0x4eac0bcae247a5c6004efc7bc85acefa5d9776981f2bd9cc25cfa643a1c71852) |
| 14 | `4_MINT_AND_DEPOSIT` | Mint 100,000 ANTc test B20 tokens (Non-US gated) | `65609842` | `84874` | [`0x1debac6e1839...`](https://sepolia.basescan.org/tx/0x1debac6e183941bfb66282b1300406f35d1b3396d1d14961665e4b9269e8ce23) |
| 15 | `4_MINT_AND_DEPOSIT` | Approve EquiPulseAgentVault for ANTc settlement & deposit | `65609853` | `46244` | [`0x2709a0ac9dc0...`](https://sepolia.basescan.org/tx/0x2709a0ac9dc05ae15cbd4ab60d1e065465d724277c0ac04bdc75a3153792528b) |
| 16 | `4_MINT_AND_DEPOSIT` | Mint 100,000 AMDc test B20 tokens (Non-US gated) | `65609865` | `84874` | [`0x23f23c4a16c3...`](https://sepolia.basescan.org/tx/0x23f23c4a16c3e1aa9fe9c653f173a9d0273d30bce55e9dedee0c81ef555a015f) |
| 17 | `4_MINT_AND_DEPOSIT` | Approve EquiPulseAgentVault for AMDc settlement & deposit | `65609878` | `46244` | [`0x703b7cb18754...`](https://sepolia.basescan.org/tx/0x703b7cb18754f85ec8d9b791618fd6ff027a1b76323a612a3ab99b782a31bfce) |
| 18 | `4_MINT_AND_DEPOSIT` | Mint 100,000 SANc test B20 tokens (Non-US gated) | `65609888` | `84874` | [`0x08af1649c56e...`](https://sepolia.basescan.org/tx/0x08af1649c56e0d9fb34a3a4c28f8b2b9b645d78ab92913b01c08dff61abf46b3) |
| 19 | `4_MINT_AND_DEPOSIT` | Approve EquiPulseAgentVault for SANc settlement & deposit | `65609901` | `46244` | [`0x13ec51d854ab...`](https://sepolia.basescan.org/tx/0x13ec51d854ab451e185c3e048e61805e69fe7f177c6e6f45f6703bb51044c753) |
| 20 | `4_MINT_AND_DEPOSIT` | Mint 100,000 SKHYc test B20 tokens (Non-US gated) | `65609913` | `84874` | [`0xe320ff8596f2...`](https://sepolia.basescan.org/tx/0xe320ff8596f29688c667b95593f0a97145677b41a896de3e9a813fce045f49af) |
| 21 | `4_MINT_AND_DEPOSIT` | Approve EquiPulseAgentVault for SKHYc settlement & deposit | `65609931` | `46244` | [`0x74189311c681...`](https://sepolia.basescan.org/tx/0x74189311c681c6f7bef98afc5d7e0f9c5a0898cbc0367b7436100248c01d6211) |
| 22 | `4_MINT_AND_DEPOSIT` | Deposit ~$10,000 normalized ANTc into EquiPulseAgentVault | `65609945` | `247712` | [`0x623232b59484...`](https://sepolia.basescan.org/tx/0x623232b59484b73fbc6147d5799ee0ac50e8d01c62fae6cdf019793fd42fbe09) |
| 23 | `4_MINT_AND_DEPOSIT` | Deposit ~$10,000 normalized AMDc into EquiPulseAgentVault | `65609957` | `213638` | [`0xb5e2720d6404...`](https://sepolia.basescan.org/tx/0xb5e2720d64048cb1f04830d4b6c192661b57e0ea8e9cf5f294950e8007616da3) |
| 24 | `4_MINT_AND_DEPOSIT` | Deposit ~$10,000 normalized SANc into EquiPulseAgentVault | `65609977` | `213638` | [`0x44cd6101a182...`](https://sepolia.basescan.org/tx/0x44cd6101a182613b567edaa7a18bb0bb283c45cdf844d9862d0c998bd8c3f2f5) |
| 25 | `4_MINT_AND_DEPOSIT` | Deposit ~$10,000 normalized SKHYc into EquiPulseAgentVault | `65609987` | `213638` | [`0x9fb70de96790...`](https://sepolia.basescan.org/tx/0x9fb70de96790af079d90f94a470bcc27bae8444274c454f4594df3619e4db3c9) |
| 26 | `5_AGENT_REBALANCE` | Execute EIP-712 signed Autonomous Risk-Parity Rebalance (turnover 709 bps) | `65611253` | `349410` | [`0xc55ceb13165a...`](https://sepolia.basescan.org/tx/0xc55ceb13165a17734d6a528e4561dabde7e4614d978785ad0096bf112ee5e39c) |
| 27 | `6_CORPORATE_ACTION_AND_SAFETY` | Apply live Base Mainnet SANc dividend multiplier (1.010571x) | `65611277` | `32673` | [`0xe6576fbaf39c...`](https://sepolia.basescan.org/tx/0xe6576fbaf39c61911ff33a697a0fd4926b3296b97031baaec5955e13fb15d960) |
| 28 | `6_CORPORATE_ACTION_AND_SAFETY` | Sync SANc corporate-action multiplier on EquiPulseAgentVault (zero dilution) | `65611296` | `123561` | [`0xc561b1425dc0...`](https://sepolia.basescan.org/tx/0xc561b1425dc0340aa3bfe1104d0e28d1be4ce61bb4b24ae7b0cb90348a2fe4d8) |
| 29 | `6_CORPORATE_ACTION_AND_SAFETY` | Apply 2-for-1 stock split multiplier (2.0x) on ANTc | `65611329` | `32151` | [`0xc261afc7559e...`](https://sepolia.basescan.org/tx/0xc261afc7559e340c0d6b1f32be0014f3347bdfdd7623cee96202a2b7a970c79b) |
| 30 | `6_CORPORATE_ACTION_AND_SAFETY` | Update ANTc oracle NAV by 0.5x with corporateActionOverride (2:1 split) | `65611341` | `46264` | [`0xa9d09015659b...`](https://sepolia.basescan.org/tx/0xa9d09015659b88af646eadea2bbae02bbba4db1d6e38968f6108d696d21c9dee) |
| 31 | `6_CORPORATE_ACTION_AND_SAFETY` | Sync 2:1 ANTc split on EquiPulseAgentVault -> prove 0.000000% share-price distortion | `65611356` | `123561` | [`0x61d6a6e8e60c...`](https://sepolia.basescan.org/tx/0x61d6a6e8e60c237eb72f474127f842756c09c10ec5b07a5bcf362739efd128c9) |
| 32 | `6_CORPORATE_ACTION_AND_SAFETY` | Simulate extreme 8:1 multiplier jump on SKHYc (mirroring Base Mainnet SNDKc 8.0x) | `65611370` | `32187` | [`0x79fd0deb0021...`](https://sepolia.basescan.org/tx/0x79fd0deb0021a247da76d5a81e5402b69629d1c1fb623015bab4f67999a7cb6f) |
| 33 | `6_CORPORATE_ACTION_AND_SAFETY` | Trigger EquiPulseAgentVault CircuitBreakerTripped(MULTIPLIER_JUMP, 80000 > 25000 bps) | `65611386` | `58354` | [`0xf7b1bea991ac...`](https://sepolia.basescan.org/tx/0xf7b1bea991ac6b90fd68902c8724142cf29e6b8984d55dde827a4c1763510ce6) |
| 34 | `6_CORPORATE_ACTION_AND_SAFETY` | Restore SKHYc to 1.0x after circuit-breaker verification | `65611399` | `32163` | [`0xc5c446437590...`](https://sepolia.basescan.org/tx/0xc5c446437590f98c4a68e20a70a8447b56cfd08a7d42a18190d80bfb1bfd83e9) |
| 35 | `6_CORPORATE_ACTION_AND_SAFETY` | Governance resetCircuitBreaker() after verifying corporate action (vault healthy & live) | `65611408` | `67597` | [`0xfc698324c71d...`](https://sepolia.basescan.org/tx/0xfc698324c71d3937b0acf0a5b09f9380896996cb51832721340c71a734a3e20e) |
