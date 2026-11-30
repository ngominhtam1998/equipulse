import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ethers } from 'ethers';

import {
  DEFAULT_BASKET,
  DEFAULT_CONSTRAINTS,
  selectVaultBasket,
  detectCorporateActionDrift,
  computeOneWayTurnoverBps,
  allocateCappedWeightsBps,
  clampToTurnoverBudget,
  computeRiskParityWeights,
  buildResearchThesisAndAttestation,
  signResearchAttestation,
  verifyResearchSignature
} from './research_agent.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const LIVE_JSON_PATH = path.join(__dirname, '..', 'web', 'data', 'live_base_stocks.json');

const liveData = JSON.parse(await readFile(LIVE_JSON_PATH, 'utf8'));

test('1. Live Base Mainnet harvest includes >= 400 B20 stocks, 14 Chainlink NAV feeds, and corporate actions', () => {
  assert.ok(liveData.summary.total_tokens >= 400, 'Expected >= 400 real Base B20 tokens');
  assert.ok(liveData.summary.live_chainlink_nav_feeds >= 14, 'Expected 14 live Chainlink NAV feeds');
  assert.ok(liveData.summary.corporate_action_tokens >= 5, 'Expected real corporate-action multiplier tokens');
  assert.equal(liveData.network.policy_registry_address.toLowerCase(), '0x8453000000000000000000000000000000000002');
});

test('2. selectVaultBasket extracts real ANTc, AMDc, SANc, SKHYc with live Chainlink ANTc NAV & SANc multiplier', () => {
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET);
  assert.equal(basket.length, 4);
  const ant = basket.find((b) => b.symbol === 'ANTc');
  const san = basket.find((b) => b.symbol === 'SANc');
  assert.equal(ant.nav_source, 'chainlink_base_mainnet');
  assert.ok(ant.nav_price_usd > 10 && ant.nav_price_usd < 10000);
  assert.ok(san.multiplier > 1.005, `Expected live SANc dividend multiplier > 1.005, got ${san.multiplier}`);
});

test('3. detectCorporateActionDrift detects real SANc dividend reinvestment without tripping extreme breaker', () => {
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET);
  const alerts = detectCorporateActionDrift(basket, { ANTc: 1, AMDc: 1, SANc: 1, SKHYc: 1 });
  const sanAlert = alerts.find((a) => a.symbol === 'SANc');
  assert.ok(sanAlert, 'Expected SANc drift alert');
  assert.equal(sanAlert.classification, 'DIVIDEND_REINVESTMENT_DRIFT');
  assert.equal(sanAlert.exceedsGuard, false);
  assert.equal(sanAlert.equipulseDistortionPct, 0);
  assert.ok(sanAlert.naiveVaultErrorPct > 1.0);
});

test('4. detectCorporateActionDrift flags Base Mainnet SNDKc 8.0x multiplier as EXTREME_SPLIT_CIRCUIT_BREAKER', () => {
  const sndk = liveData.tokens.find((t) => t.symbol === 'SNDKc');
  assert.ok(sndk && sndk.multiplier >= 8, 'Expected real Base Mainnet SNDKc 8x multiplier');
  const alerts = detectCorporateActionDrift([{ symbol: 'SNDKc', multiplier: sndk.multiplier }], { SNDKc: 1 });
  assert.equal(alerts.length, 1);
  assert.equal(alerts[0].classification, 'EXTREME_SPLIT_CIRCUIT_BREAKER');
  assert.equal(alerts[0].exceedsGuard, true);
  assert.ok(alerts[0].naiveVaultErrorPct >= 87.5);
});

test('5. allocateCappedWeightsBps enforces strict maxConcentrationBps and exact 10000 bps sum', () => {
  const w = allocateCappedWeightsBps([1000, 10, 5, 1], 4000);
  assert.equal(w.reduce((a, b) => a + b, 0), 10_000);
  assert.ok(w.every((x) => x <= 4000));
  assert.equal(w[0], 4000);
});

test('6. allocateCappedWeightsBps rejects mathematically infeasible caps', () => {
  assert.throws(() => allocateCappedWeightsBps([1, 1, 1, 1], 2000), /Infeasible cap/);
});

test('7. clampToTurnoverBudget strictly clamps aggressive rebalances to <= 2500 bps turnover', () => {
  const curr = [4000, 4000, 1000, 1000];
  const aggressive = [1000, 1000, 4000, 4000]; // 6000 bps raw turnover!
  const clamped = clampToTurnoverBudget(curr, aggressive, 2500, 4000);
  assert.equal(clamped.reduce((a, b) => a + b, 0), 10_000);
  assert.ok(clamped.every((x) => x <= 4000));
  const actualTurnover = computeOneWayTurnoverBps(curr, clamped);
  assert.ok(actualTurnover <= 2500, `Expected <= 2500 bps, got ${actualTurnover}`);
  assert.ok(actualTurnover >= 2498, `Expected near budget utilization, got ${actualTurnover}`);
});

test('8. computeRiskParityWeights produces valid, capped, deterministic weights on live Base Mainnet data', () => {
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET);
  const plan1 = computeRiskParityWeights(basket, [2500, 2500, 2500, 2500], DEFAULT_CONSTRAINTS);
  const plan2 = computeRiskParityWeights(basket, [2500, 2500, 2500, 2500], DEFAULT_CONSTRAINTS);
  assert.equal(plan1.approved, true);
  assert.deepEqual(plan1.targetWeightsBps, plan2.targetWeightsBps);
  assert.equal(plan1.targetWeightsBps.reduce((a, b) => a + b, 0), 10_000);
  assert.ok(plan1.targetWeightsBps.every((w) => w <= 4000));
  assert.ok(plan1.turnoverBps <= 2500);
});

test('9. computeRiskParityWeights blocks rebalance when a live Chainlink NAV feed is stale during open market', () => {
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET).map((b) =>
    b.symbol === 'ANTc' ? { ...b, nav_age_seconds: 9999, market_open: true } : b
  );
  const plan = computeRiskParityWeights(basket, [2500, 2500, 2500, 2500], { maxStaleAgeSeconds: 3600 });
  assert.equal(plan.approved, false);
  assert.match(plan.blockedReason, /^STALE_CHAINLINK_NAV:ANTc/);
  assert.equal(plan.turnoverBps, 0);
});

test('10. computeRiskParityWeights allows stale weekend price when market_open is false', () => {
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET).map((b) =>
    b.symbol === 'ANTc' ? { ...b, nav_age_seconds: 86400, market_open: false } : b
  );
  const plan = computeRiskParityWeights(basket, [2500, 2500, 2500, 2500], { maxStaleAgeSeconds: 3600 });
  assert.equal(plan.approved, true);
});

test('11. EIP-712 ResearchAttestation signing and verification round-trip matches Solidity struct encoding', async () => {
  const wallet = new ethers.Wallet('0x' + '11'.repeat(32));
  const vaultAddr = '0x1234567890123456789012345678901234567890';
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET);
  const plan = computeRiskParityWeights(basket, [2500, 2500, 2500, 2500]);
  const built = buildResearchThesisAndAttestation({
    basketMetrics: basket,
    plan,
    corporateActions: [],
    nonce: 7,
    deadline: 1_900_000_000,
    expectedTotalNavUsd8: 40_000n * 100_000_000n
  });

  const { digest, signature } = await signResearchAttestation(wallet, vaultAddr, 84532, built.attestation);
  assert.equal(digest.length, 66);
  assert.equal(signature.length, 132);

  const recovered = verifyResearchSignature(vaultAddr, 84532, built.attestation, signature);
  assert.equal(recovered.toLowerCase(), wallet.address.toLowerCase());

  // Cross-verify EIP-712 digest against Solidity's exact keccak256 packing for uint16[]
  const abi = ethers.AbiCoder.defaultAbiCoder();
  const domainTypeHash = ethers.id('EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)');
  const domainSep = ethers.keccak256(
    abi.encode(
      ['bytes32', 'bytes32', 'bytes32', 'uint256', 'address'],
      [domainTypeHash, ethers.id('EquiPulse B20 Agent Vault'), ethers.id('1'), 84532, vaultAddr]
    )
  );
  const attTypeHash = ethers.id(
    'ResearchAttestation(uint256 nonce,uint256 deadline,bytes32 thesisHash,uint16[] targetWeightsBps,uint256 expectedTotalNavUsd8)'
  );
  const paddedWeights = ethers.concat(
    built.attestation.targetWeightsBps.map((w) => ethers.zeroPadValue(ethers.toBeHex(w), 32))
  );
  const weightsHash = ethers.keccak256(paddedWeights);
  const structHash = ethers.keccak256(
    abi.encode(
      ['bytes32', 'uint256', 'uint256', 'bytes32', 'bytes32', 'uint256'],
      [
        attTypeHash,
        built.attestation.nonce,
        built.attestation.deadline,
        built.attestation.thesisHash,
        weightsHash,
        built.attestation.expectedTotalNavUsd8
      ]
    )
  );
  const solidityDigest = ethers.keccak256(ethers.concat(['0x1901', domainSep, structHash]));
  assert.equal(digest, solidityDigest, 'ethers EIP-712 digest MUST match EquiPulseAgentVault.sol byte-for-byte');
});

test('12. Tampering targetWeightsBps invalidates EIP-712 recovered signer', async () => {
  const wallet = new ethers.Wallet('0x' + '22'.repeat(32));
  const vaultAddr = '0x1234567890123456789012345678901234567890';
  const att = {
    nonce: 0n,
    deadline: 1_900_000_000n,
    thesisHash: ethers.id('THESIS_A'),
    targetWeightsBps: [3000, 3000, 2000, 2000],
    expectedTotalNavUsd8: 40_000n * 100_000_000n
  };
  const { signature } = await signResearchAttestation(wallet, vaultAddr, 84532, att);
  const tampered = { ...att, targetWeightsBps: [4000, 2000, 2000, 2000] };
  const recovered = verifyResearchSignature(vaultAddr, 84532, tampered, signature);
  assert.notEqual(recovered.toLowerCase(), wallet.address.toLowerCase());
});
