#!/usr/bin/env node
/**
 * EquiPulse Autonomous Research-to-Portfolio Agent Engine
 *
 * Consumes live Base Mainnet B20 tokenized stock telemetry (web/data/live_base_stocks.json),
 * computes deterministic liquidity/volatility/multiplier-adjusted target weights under strict
 * on-chain risk guardrails (concentration cap, turnover cap, staleness breaker, corporate-action drift),
 * constructs a canonical keccak256 thesisHash, signs an EIP-712 ResearchAttestation, and optionally
 * executes the rebalance on Base Sepolia (chainId 84532).
 */

import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ethers } from 'ethers';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.resolve(__dirname, '..');

export const DEFAULT_BASKET = ['ANTc', 'AMDc', 'SANc', 'SKHYc'];

export const DEFAULT_CONSTRAINTS = {
  maxConcentrationBps: 4000,
  maxTurnoverBps: 2500,
  maxStaleAgeSeconds: 3600,
  maxMultiplierJumpBps: 25000
};

// Annualized realized volatility priors (deterministic sector risk factors for inverse-vol weighting)
const SECTOR_VOL_PRIORS = {
  ANTc: 0.42,  // Private Frontier AI Equity (Anthropic PBC)
  AMDc: 0.46,  // High-beta Semiconductors
  SANc: 0.28,  // Large-cap European Banking (dividend payer)
  SKHYc: 0.39, // Memory / HBM Semiconductors
  NVDAc: 0.48,
  AAPLc: 0.24,
  MSFTc: 0.23,
  GOOGLc: 0.27,
  TSLAc: 0.62,
  SNDKc: 0.55
};

export const EIP712_TYPES = {
  ResearchAttestation: [
    { name: 'nonce', type: 'uint256' },
    { name: 'deadline', type: 'uint256' },
    { name: 'thesisHash', type: 'bytes32' },
    { name: 'targetWeightsBps', type: 'uint16[]' },
    { name: 'expectedTotalNavUsd8', type: 'uint256' }
  ]
};

export function selectVaultBasket(liveData, symbols = DEFAULT_BASKET) {
  const tokens = liveData?.tokens || [];
  const bySymbol = new Map(tokens.map((t) => [t.symbol, t]));
  return symbols.map((sym) => {
    const t = bySymbol.get(sym);
    if (!t) throw new Error(`Basket symbol ${sym} missing from live_base_stocks.json`);
    const priceUsd = Number(t.nav_price_usd ?? 0);
    if (priceUsd <= 0) throw new Error(`Missing positive NAV price for ${sym}`);
    const mult = Number(t.multiplier ?? 1);
    const supply = Number(t.total_supply ?? 0);
    const normSupply = Number(t.normalized_supply ?? supply * mult);
    const impliedTvlUsd = Number(t.implied_tvl_usd ?? normSupply * priceUsd);
    return {
      symbol: t.symbol,
      name: t.name,
      contract_address: t.contract_address,
      nav_feed_address: t.nav_feed_address || ethers.ZeroAddress,
      nav_price_usd: priceUsd,
      nav_price_raw_8d: BigInt(Math.round(priceUsd * 1e8)),
      multiplier: mult,
      multiplier_1e18: BigInt(Math.round(mult * 1e9)) * 1_000_000_000n,
      total_supply: supply,
      normalized_supply: normSupply,
      implied_tvl_usd: impliedTvlUsd,
      nav_source: t.nav_source || 'reference_benchmark',
      nav_age_seconds: t.nav_age_seconds ?? 0,
      market_open: t.market_open ?? true,
      vol_prior: SECTOR_VOL_PRIORS[sym] ?? 0.35
    };
  });
}

export function detectCorporateActionDrift(
  basketMetrics,
  lastSyncedMultipliers = {},
  maxMultiplierJumpBps = DEFAULT_CONSTRAINTS.maxMultiplierJumpBps
) {
  const alerts = [];
  for (const asset of basketMetrics) {
    const prev = Number(lastSyncedMultipliers[asset.symbol] ?? 1.0);
    const curr = Number(asset.multiplier);
    const ratio = curr >= prev ? curr / prev : prev / curr;
    const ratioBps = Math.round(ratio * 10_000);
    const driftPct = Number((((curr - prev) / prev) * 100).toFixed(6));

    if (Math.abs(curr - prev) > 1e-6) {
      const exceedsGuard = ratioBps > maxMultiplierJumpBps;
      // If a split happens (multiplier doubles while share price halves), a naive ERC-20 vault valuing
      // rawBalance * price loses (1 - 1/curr) * 100%; for dividend drift it misprices by driftPct.
      const naiveValuationErrorPct = Number((Math.abs(1 - prev / curr) * 100).toFixed(4));
      alerts.push({
        symbol: asset.symbol,
        previousMultiplier: prev,
        currentMultiplier: curr,
        ratioBps,
        driftPct,
        classification: exceedsGuard
          ? 'EXTREME_SPLIT_CIRCUIT_BREAKER'
          : curr >= 1.5
            ? 'STOCK_SPLIT_ACTION'
            : 'DIVIDEND_REINVESTMENT_DRIFT',
        exceedsGuard,
        naiveVaultErrorPct: naiveValuationErrorPct,
        equipulseDistortionPct: 0
      });
    }
  }
  return alerts;
}

export function computeOneWayTurnoverBps(currentWeightsBps, targetWeightsBps) {
  if (currentWeightsBps.length !== targetWeightsBps.length) {
    throw new Error('Weight array length mismatch');
  }
  let diffSum = 0;
  for (let i = 0; i < currentWeightsBps.length; i++) {
    diffSum += Math.abs(targetWeightsBps[i] - currentWeightsBps[i]);
  }
  return Math.floor(diffSum / 2);
}

/**
 * Water-filling integer basis-point allocation guaranteeing:
 *  - Every weight w_i <= maxConcentrationBps
 *  - Exact sum(w_i) === 10_000
 */
export function allocateCappedWeightsBps(rawScores, maxConcentrationBps) {
  const n = rawScores.length;
  if (n * maxConcentrationBps < 10_000) {
    throw new Error(`Infeasible cap: ${n} assets * ${maxConcentrationBps} bps < 10000`);
  }
  const scores = rawScores.map((s) => Math.max(Number(s), 1e-9));
  const capped = new Array(n).fill(false);
  const floatWeights = new Array(n).fill(0);

  let remainingBps = 10_000;
  for (let iter = 0; iter < n; iter++) {
    let activeScoreSum = 0;
    for (let i = 0; i < n; i++) {
      if (!capped[i]) activeScoreSum += scores[i];
    }
    let anyNewCap = false;
    for (let i = 0; i < n; i++) {
      if (capped[i]) continue;
      const w = (scores[i] / activeScoreSum) * remainingBps;
      if (w > maxConcentrationBps) {
        floatWeights[i] = maxConcentrationBps;
        capped[i] = true;
        remainingBps -= maxConcentrationBps;
        anyNewCap = true;
      } else {
        floatWeights[i] = w;
      }
    }
    if (!anyNewCap) break;
  }

  // Largest-remainder rounding to exact integer sum = 10_000 without breaching cap
  const intWeights = floatWeights.map((w) => Math.min(maxConcentrationBps, Math.floor(w)));
  let deficit = 10_000 - intWeights.reduce((a, b) => a + b, 0);
  const remainders = floatWeights
    .map((w, idx) => ({ idx, rem: w - intWeights[idx] }))
    .sort((a, b) => b.rem - a.rem);

  for (const item of remainders) {
    if (deficit <= 0) break;
    if (intWeights[item.idx] < maxConcentrationBps) {
      intWeights[item.idx] += 1;
      deficit -= 1;
    }
  }
  return intWeights;
}

/**
 * Clamps targetWeightsBps toward currentWeightsBps if one-way turnover exceeds maxTurnoverBps,
 * preserving sum === 10_000 and max(w_i) <= maxConcentrationBps.
 */
export function clampToTurnoverBudget(currentWeightsBps, targetWeightsBps, maxTurnoverBps, maxConcentrationBps) {
  const turnover = computeOneWayTurnoverBps(currentWeightsBps, targetWeightsBps);
  if (turnover <= maxTurnoverBps) return [...targetWeightsBps];

  const scale = maxTurnoverBps / turnover;
  const blended = currentWeightsBps.map((curr, i) => {
    const raw = curr + (targetWeightsBps[i] - curr) * scale;
    return Math.min(maxConcentrationBps, Math.max(0, Math.round(raw)));
  });

  // Repair integer sum to exactly 10_000 while respecting cap and minimizing turnover overshoot
  let sum = blended.reduce((a, b) => a + b, 0);
  while (sum !== 10_000) {
    if (sum > 10_000) {
      // Decrement asset most above current weight (reduces turnover!)
      let bestIdx = -1;
      let bestExcess = -Infinity;
      for (let i = 0; i < blended.length; i++) {
        if (blended[i] > 0 && blended[i] - currentWeightsBps[i] > bestExcess) {
          bestExcess = blended[i] - currentWeightsBps[i];
          bestIdx = i;
        }
      }
      blended[bestIdx] -= 1;
      sum -= 1;
    } else {
      // Increment asset most below current weight (reduces turnover!)
      let bestIdx = -1;
      let bestDeficit = -Infinity;
      for (let i = 0; i < blended.length; i++) {
        if (blended[i] < maxConcentrationBps && currentWeightsBps[i] - blended[i] > bestDeficit) {
          bestDeficit = currentWeightsBps[i] - blended[i];
          bestIdx = i;
        }
      }
      blended[bestIdx] += 1;
      sum += 1;
    }
  }

  // Final strict safety trim if rounding caused turnover == maxTurnoverBps + 1
  while (computeOneWayTurnoverBps(currentWeightsBps, blended) > maxTurnoverBps) {
    const overIdx = blended.findIndex((w, i) => w > currentWeightsBps[i]);
    const underIdx = blended.findIndex((w, i) => w < currentWeightsBps[i]);
    if (overIdx === -1 || underIdx === -1) break;
    blended[overIdx] -= 1;
    blended[underIdx] += 1;
  }
  return blended;
}

/**
 * Core Autonomous Research-to-Portfolio Signal Engine.
 */
export function computeRiskParityWeights(
  basketMetrics,
  currentWeightsBps = null,
  constraints = {}
) {
  const cfg = { ...DEFAULT_CONSTRAINTS, ...constraints };
  const n = basketMetrics.length;
  const currWeights = currentWeightsBps || new Array(n).fill(Math.floor(10_000 / n));

  // 1. Oracle freshness circuit-breaker check
  const staleAssets = basketMetrics.filter(
    (a) => a.nav_source === 'chainlink_base_mainnet' && a.market_open && a.nav_age_seconds > cfg.maxStaleAgeSeconds
  );
  if (staleAssets.length > 0) {
    return {
      approved: false,
      blockedReason: `STALE_CHAINLINK_NAV:${staleAssets.map((s) => s.symbol).join(',')}`,
      staleAssets: staleAssets.map((s) => ({ symbol: s.symbol, ageSeconds: s.nav_age_seconds })),
      currentWeightsBps: currWeights,
      targetWeightsBps: currWeights,
      turnoverBps: 0,
      signals: []
    };
  }

  // 2. Compute multi-factor score: inverse-vol risk parity x liquidity depth x oracle quality x dividend compounding
  const signals = basketMetrics.map((a) => {
    const invVol = 1 / Math.max(0.15, a.vol_prior);
    const liqFactor = Math.log10(Math.max(10_000, a.implied_tvl_usd)) / 6; // normalized ~0.66 .. 1.35
    const oracleBonus = a.nav_source === 'chainlink_base_mainnet' ? 1.25 : 1.0;
    const yieldBonus = a.multiplier > 1.0001 && a.multiplier < 1.5 ? 1 + Math.min(0.18, (a.multiplier - 1) * 8) : 1.0;
    const score = invVol * liqFactor * oracleBonus * yieldBonus;
    return {
      symbol: a.symbol,
      invVol: Number(invVol.toFixed(4)),
      liqFactor: Number(liqFactor.toFixed(4)),
      oracleBonus,
      yieldBonus: Number(yieldBonus.toFixed(4)),
      compositeScore: Number(score.toFixed(6))
    };
  });

  // 3. Apply water-filling concentration cap & turnover budget clamping
  const uncappedTurnoverTarget = allocateCappedWeightsBps(
    signals.map((s) => s.compositeScore),
    cfg.maxConcentrationBps
  );
  const rawTurnoverBps = computeOneWayTurnoverBps(currWeights, uncappedTurnoverTarget);
  const targetWeightsBps = clampToTurnoverBudget(
    currWeights,
    uncappedTurnoverTarget,
    cfg.maxTurnoverBps,
    cfg.maxConcentrationBps
  );
  const turnoverBps = computeOneWayTurnoverBps(currWeights, targetWeightsBps);

  return {
    approved: true,
    blockedReason: null,
    currentWeightsBps: currWeights,
    uncappedTurnoverTarget,
    targetWeightsBps,
    rawTurnoverBps,
    turnoverBps,
    turnoverClamped: rawTurnoverBps > cfg.maxTurnoverBps,
    signals
  };
}

export function buildResearchThesisAndAttestation({
  basketMetrics,
  plan,
  corporateActions,
  nonce,
  deadline,
  expectedTotalNavUsd8,
  constraints = DEFAULT_CONSTRAINTS
}) {
  const thesis = {
    protocol: 'EquiPulse-v1',
    strategy: 'Multiplier-Aware Inverse-Volatility Risk Parity',
    generated_at: new Date().toISOString(),
    guardrails: constraints,
    basket: basketMetrics.map((a, i) => ({
      symbol: a.symbol,
      mainnet_contract: a.contract_address,
      nav_price_usd: a.nav_price_usd,
      multiplier: a.multiplier,
      nav_source: a.nav_source,
      current_weight_bps: plan.currentWeightsBps[i],
      target_weight_bps: plan.targetWeightsBps[i],
      signal: plan.signals[i]
    })),
    corporate_actions_detected: corporateActions,
    turnover_bps: plan.turnoverBps
  };

  const canonicalJson = JSON.stringify(thesis);
  const thesisHash = ethers.keccak256(ethers.toUtf8Bytes(canonicalJson));

  const attestation = {
    nonce: BigInt(nonce),
    deadline: BigInt(deadline),
    thesisHash,
    targetWeightsBps: plan.targetWeightsBps.map(Number),
    expectedTotalNavUsd8: BigInt(expectedTotalNavUsd8)
  };

  return { thesis, canonicalJson, thesisHash, attestation };
}

export function getEip712Domain(vaultAddress, chainId = 84532) {
  return {
    name: 'EquiPulse B20 Agent Vault',
    version: '1',
    chainId: Number(chainId),
    verifyingContract: vaultAddress
  };
}

export async function signResearchAttestation(wallet, vaultAddress, chainId, attestation) {
  const domain = getEip712Domain(vaultAddress, chainId);
  const signature = await wallet.signTypedData(domain, EIP712_TYPES, attestation);
  const digest = ethers.TypedDataEncoder.hash(domain, EIP712_TYPES, attestation);
  return { domain, digest, signature };
}

export function verifyResearchSignature(vaultAddress, chainId, attestation, signature) {
  const domain = getEip712Domain(vaultAddress, chainId);
  return ethers.verifyTypedData(domain, EIP712_TYPES, attestation, signature);
}

// -----------------------------------------------------------------------------
// CLI Execution (--dry-run)
// -----------------------------------------------------------------------------
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const livePath = path.join(ROOT_DIR, 'web', 'data', 'live_base_stocks.json');
  const liveData = JSON.parse(await readFile(livePath, 'utf8'));
  const basket = selectVaultBasket(liveData, DEFAULT_BASKET);
  const corporateActions = detectCorporateActionDrift(basket, { ANTc: 1, AMDc: 1, SANc: 1, SKHYc: 1 });
  const currentWeights = [2500, 2500, 2500, 2500];
  const plan = computeRiskParityWeights(basket, currentWeights, DEFAULT_CONSTRAINTS);
  const built = buildResearchThesisAndAttestation({
    basketMetrics: basket,
    plan,
    corporateActions,
    nonce: 0,
    deadline: Math.floor(Date.now() / 1000) + 1800,
    expectedTotalNavUsd8: 40_000n * 100_000_000n
  });

  console.log(JSON.stringify({
    mode: 'DRY_RUN_RESEARCH_PLAN',
    approved: plan.approved,
    basket: basket.map((b, i) => ({
      symbol: b.symbol,
      nav_usd: b.nav_price_usd,
      multiplier: b.multiplier,
      current_bps: currentWeights[i],
      target_bps: plan.targetWeightsBps[i]
    })),
    turnover_bps: plan.turnoverBps,
    corporate_actions: corporateActions,
    thesis_hash: built.thesisHash
  }, null, 2));
}
