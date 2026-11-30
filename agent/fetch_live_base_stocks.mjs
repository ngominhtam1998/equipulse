#!/usr/bin/env node
/**
 * EquiPulse Live Base Mainnet B20 & Chainlink NAV Telemetry Fetcher
 *
 * Strictly read-only ($0.00):
 *  - Paginates https://api.coinbase.com/v1/tokenized-stocks
 *  - Fetches /chains and /nav-feeds
 *  - Executes read-only JSON-RPC eth_call on Base Mainnet (https://mainnet.base.org)
 *    for all Chainlink NAV feeds (latestRoundData, decimals, description)
 *    and flagship B20 equity contracts (symbol, decimals, totalSupply)
 *  - Writes web/data/live_base_stocks.json
 */

import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.resolve(__dirname, '..');
const OUTPUT_PATH = path.join(ROOT_DIR, 'web', 'data', 'live_base_stocks.json');

const COINBASE_BASE = 'https://api.coinbase.com/v1/tokenized-stocks';
const BASE_MAINNET_RPCS = [
  process.env.BASE_MAINNET_RPC || 'https://mainnet.base.org',
  'https://base-rpc.publicnode.com',
  'https://1rpc.io/base'
];
const BASE_MAINNET_RPC = BASE_MAINNET_RPCS[0];

// 4-byte selectors (standard ERC-20 & Chainlink AggregatorV3)
const SEL_LATEST_ROUND_DATA = '0xfeaf968c'; // latestRoundData()
const SEL_DECIMALS          = '0x313ce567'; // decimals()
const SEL_DESCRIPTION       = '0x7284e416'; // description()
const SEL_SYMBOL            = '0x95d89b41'; // symbol()
const SEL_TOTAL_SUPPLY      = '0x18160ddd'; // totalSupply()

// Flagship tickers guaranteed to receive on-chain Base Mainnet supply verification
export const FLAGSHIP_SYMBOLS = [
  'ANTc', 'AMDc', 'SANc', 'SKHYc', 'PFEc', 'RKTc', 'APPc', 'BEc',
  'NVDAc', 'AAPLc', 'TSLAc', 'GOOGLc', 'MSFTc', 'AMZNc', 'METAc',
  'SNDKc', 'MSTRc', 'INTCc', 'CRCLc', 'SPCXc', 'COINc', 'PMc', 'INFYc'
];

// Reference USD market prices for non-Chainlink vault constituents (labeled clearly as reference/benchmark
// whenever no on-chain Chainlink NAV feed is deployed yet for that ticker).
const BENCHMARK_REF_PRICES_USD = {
  AMDc:  138.40,
  SANc:  5.42,
  SKHYc: 146.20,
  PFEc:  26.15,
  RKTc:  13.80,
  APPc:  318.50,
  BEc:   24.90
};

function decodeUint256(hex, wordIndex = 0) {
  const clean = hex.startsWith('0x') ? hex.slice(2) : hex;
  const slice = clean.slice(wordIndex * 64, (wordIndex + 1) * 64);
  if (slice.length !== 64) return 0n;
  return BigInt('0x' + slice);
}

function decodeInt256(hex, wordIndex = 0) {
  const u = decodeUint256(hex, wordIndex);
  const signBit = 1n << 255n;
  return u >= signBit ? u - (1n << 256n) : u;
}

function decodeAbiString(hex) {
  if (!hex || hex === '0x' || hex.length < 130) return '';
  const clean = hex.slice(2);
  const offset = Number(BigInt('0x' + clean.slice(0, 64))) * 2;
  const len = Number(BigInt('0x' + clean.slice(offset, offset + 64)));
  const bytesHex = clean.slice(offset + 64, offset + 64 + len * 2);
  return Buffer.from(bytesHex, 'hex').toString('utf8').replace(/\0+$/g, '').trim();
}

async function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function rpcBatchCall(calls, chunkSize = 15) {
  if (calls.length === 0) return [];
  const results = new Array(calls.length).fill(null);

  for (let start = 0; start < calls.length; start += chunkSize) {
    const slice = calls.slice(start, start + chunkSize);
    const payload = slice.map((c, idx) => ({
      jsonrpc: '2.0',
      id: idx + 1,
      method: 'eth_call',
      params: [{ to: c.to, data: c.data }, 'latest']
    }));

    let arr = null;
    let lastErr = null;
    for (const rpcUrl of BASE_MAINNET_RPCS) {
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const res = await fetch(rpcUrl, {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify(payload)
          });
          if (res.status === 429) {
            await sleep(500 * (attempt + 1));
            continue;
          }
          if (!res.ok) throw new Error(`RPC ${rpcUrl} HTTP ${res.status}`);
          arr = await res.json();
          break;
        } catch (err) {
          lastErr = err;
          await sleep(300);
        }
      }
      if (arr) break;
    }
    if (!arr) throw lastErr || new Error('All Base Mainnet RPCs failed');

    const byId = new Map((Array.isArray(arr) ? arr : [arr]).map((x) => [x.id, x]));
    for (let i = 0; i < slice.length; i++) {
      const item = byId.get(i + 1);
      results[start + i] = item && !item.error ? item.result : null;
    }
    if (start + chunkSize < calls.length) await sleep(200);
  }
  return results;
}

async function fetchJson(url) {
  const res = await fetch(url, { headers: { accept: 'application/json' } });
  if (!res.ok) throw new Error(`GET ${url} -> HTTP ${res.status}`);
  return res.json();
}

async function fetchAllCoinbaseTokens() {
  const tokens = [];
  let pageToken = '';
  let pages = 0;
  const MAX_PAGES = 15;
  while (pages < MAX_PAGES) {
    const url = pageToken
      ? `${COINBASE_BASE}?page_token=${encodeURIComponent(pageToken)}`
      : COINBASE_BASE;
    const data = await fetchJson(url);
    if (Array.isArray(data.tokens)) tokens.push(...data.tokens);
    pages++;
    if (!data.next_page_token) break;
    pageToken = data.next_page_token;
  }
  return { tokens, pages };
}

export async function collectLiveBaseStocks() {
  const fetchedAt = new Date().toISOString();
  const fetchedAtUnix = Math.floor(Date.now() / 1000);

  const [{ tokens, pages }, chainsResp, navFeedsResp] = await Promise.all([
    fetchAllCoinbaseTokens(),
    fetchJson(`${COINBASE_BASE}/chains`),
    fetchJson(`${COINBASE_BASE}/nav-feeds`)
  ]);

  const baseChain = (chainsResp.chains || []).find((c) => String(c.chain_id) === '8453') || chainsResp.chains?.[0] || {};
  const navFeeds = navFeedsResp.nav_feeds || [];

  // Map tokens by lowercase contract address
  const tokenMap = new Map();
  for (const t of tokens) {
    tokenMap.set(t.contract_address.toLowerCase(), {
      symbol: t.symbol,
      name: t.name,
      contract_address: t.contract_address,
      decimals: Number(t.decimals ?? 8),
      isin: t.isin || null,
      icon_url: t.icon_url || null,
      total_supply: Number(t.total_supply ?? 0),
      multiplier: Number(t.multiplier ?? 1),
      normalized_supply: Number(((t.total_supply ?? 0) * (t.multiplier ?? 1)).toFixed(8)),
      corporate_action_active: Math.abs(Number(t.multiplier ?? 1) - 1) > 1e-9,
      nav_feed_address: null,
      nav_description: null,
      nav_price_usd: null,
      nav_price_raw_8d: null,
      nav_decimals: null,
      nav_round_id: null,
      nav_updated_at: null,
      nav_age_seconds: null,
      nav_source: null,
      onchain_total_supply_raw: null,
      onchain_total_supply: null,
      implied_tvl_usd: null
    });
  }

  // Batch-read all Chainlink NAV feeds on Base Mainnet (3 calls per feed)
  const navCalls = [];
  for (const f of navFeeds) {
    navCalls.push({ to: f.nav_feed_address, data: SEL_LATEST_ROUND_DATA });
    navCalls.push({ to: f.nav_feed_address, data: SEL_DECIMALS });
    navCalls.push({ to: f.nav_feed_address, data: SEL_DESCRIPTION });
    navCalls.push({ to: f.contract_address, data: SEL_SYMBOL });
    navCalls.push({ to: f.contract_address, data: SEL_TOTAL_SUPPLY });
  }
  const navResults = await rpcBatchCall(navCalls);

  const liveNavFeeds = [];
  for (let i = 0; i < navFeeds.length; i++) {
    const f = navFeeds[i];
    const roundHex = navResults[i * 5 + 0];
    const decHex   = navResults[i * 5 + 1];
    const descHex  = navResults[i * 5 + 2];
    const symHex   = navResults[i * 5 + 3];
    const supHex   = navResults[i * 5 + 4];

    const decimals = decHex ? Number(decodeUint256(decHex, 0)) : 8;
    const roundId = roundHex ? decodeUint256(roundHex, 0).toString() : null;
    const answerRaw = roundHex ? decodeInt256(roundHex, 1) : 0n;
    const updatedAt = roundHex ? Number(decodeUint256(roundHex, 3)) : 0;
    const description = descHex ? decodeAbiString(descHex) : '';
    const onchainSym = symHex ? decodeAbiString(symHex) : '';
    const onchainSupplyRaw = supHex ? decodeUint256(supHex, 0) : 0n;
    const priceUsd = Number(answerRaw) / 10 ** decimals;
    const ageSeconds = updatedAt > 0 ? Math.max(0, fetchedAtUnix - updatedAt) : null;

    const key = f.contract_address.toLowerCase();
    let entry = tokenMap.get(key);
    if (!entry) {
      // Token exists on-chain with live Chainlink NAV feed (e.g. COINc) even if outside default catalog listing
      const supNum = Number(onchainSupplyRaw) / 1e8;
      entry = {
        symbol: onchainSym || description.replace(/^Coinbase\s+/i, '').split(/\s+/)[0] + 'c',
        name: description || onchainSym || 'Base Tokenized Equity',
        contract_address: f.contract_address,
        decimals: 8,
        isin: null,
        icon_url: null,
        total_supply: supNum,
        multiplier: 1,
        normalized_supply: supNum,
        corporate_action_active: false,
        nav_feed_address: f.nav_feed_address,
        nav_description: description,
        nav_price_usd: priceUsd,
        nav_price_raw_8d: answerRaw.toString(),
        nav_decimals: decimals,
        nav_round_id: roundId,
        nav_updated_at: updatedAt,
        nav_age_seconds: ageSeconds,
        nav_source: 'chainlink_base_mainnet',
        onchain_total_supply_raw: onchainSupplyRaw.toString(),
        onchain_total_supply: supNum,
        implied_tvl_usd: Number((supNum * priceUsd).toFixed(2))
      };
      tokenMap.set(key, entry);
    } else {
      entry.nav_feed_address = f.nav_feed_address;
      entry.nav_description = description;
      entry.nav_price_usd = Number(priceUsd.toFixed(6));
      entry.nav_price_raw_8d = answerRaw.toString();
      entry.nav_decimals = decimals;
      entry.nav_round_id = roundId;
      entry.nav_updated_at = updatedAt;
      entry.nav_age_seconds = ageSeconds;
      entry.nav_source = 'chainlink_base_mainnet';
      entry.onchain_total_supply_raw = onchainSupplyRaw.toString();
      entry.onchain_total_supply = Number(onchainSupplyRaw) / 10 ** entry.decimals;
      // Note: Chainlink NAV feed quotes per-B20-token NAV in USD (already reflecting token economics)
      entry.implied_tvl_usd = Number((entry.total_supply * priceUsd).toFixed(2));
    }

    liveNavFeeds.push({
      symbol: entry.symbol,
      name: entry.name,
      contract_address: f.contract_address,
      nav_feed_address: f.nav_feed_address,
      description,
      decimals,
      price_usd: Number(priceUsd.toFixed(6)),
      answer_raw: answerRaw.toString(),
      round_id: roundId,
      updated_at: updatedAt,
      updated_at_iso: updatedAt ? new Date(updatedAt * 1000).toISOString() : null,
      age_seconds: ageSeconds,
      multiplier: entry.multiplier
    });
  }

  // Also verify on-chain totalSupply() for flagship symbols that don't yet have a Chainlink NAV feed
  const extraFlagships = [];
  for (const sym of FLAGSHIP_SYMBOLS) {
    const found = [...tokenMap.values()].find((t) => t.symbol === sym);
    if (found && !found.onchain_total_supply_raw) extraFlagships.push(found);
  }
  if (extraFlagships.length > 0) {
    const supplyCalls = extraFlagships.map((t) => ({ to: t.contract_address, data: SEL_TOTAL_SUPPLY }));
    const supplyRes = await rpcBatchCall(supplyCalls);
    extraFlagships.forEach((entry, idx) => {
      const hex = supplyRes[idx];
      if (hex) {
        const raw = decodeUint256(hex, 0);
        entry.onchain_total_supply_raw = raw.toString();
        entry.onchain_total_supply = Number(raw) / 10 ** entry.decimals;
      }
      if (!entry.nav_price_usd && BENCHMARK_REF_PRICES_USD[entry.symbol]) {
        entry.nav_price_usd = BENCHMARK_REF_PRICES_USD[entry.symbol];
        entry.nav_price_raw_8d = String(Math.round(BENCHMARK_REF_PRICES_USD[entry.symbol] * 1e8));
        entry.nav_decimals = 8;
        entry.nav_source = 'reference_benchmark';
        entry.implied_tvl_usd = Number((entry.normalized_supply * entry.nav_price_usd).toFixed(2));
      }
    });
  }

  const allTokens = [...tokenMap.values()].sort((a, b) => {
    const aLive = a.nav_source === 'chainlink_base_mainnet' ? 2 : a.corporate_action_active ? 1 : 0;
    const bLive = b.nav_source === 'chainlink_base_mainnet' ? 2 : b.corporate_action_active ? 1 : 0;
    if (bLive !== aLive) return bLive - aLive;
    return (b.implied_tvl_usd || 0) - (a.implied_tvl_usd || 0) || b.total_supply - a.total_supply;
  });

  const corporateActions = allTokens
    .filter((t) => t.corporate_action_active)
    .sort((a, b) => Math.abs(b.multiplier - 1) - Math.abs(a.multiplier - 1))
    .map((t) => ({
      symbol: t.symbol,
      name: t.name,
      contract_address: t.contract_address,
      multiplier: t.multiplier,
      multiplier_1e18: BigInt(Math.round(t.multiplier * 1e9)) * 1_000_000_000n + '',
      delta_pct: Number(((t.multiplier - 1) * 100).toFixed(6)),
      action_type: t.multiplier >= 1.5 ? 'STOCK_SPLIT_OR_MAJOR_ADJUSTMENT' : 'DIVIDEND_REINVESTMENT_DRIFT',
      total_supply: t.total_supply,
      normalized_supply: t.normalized_supply,
      nav_price_usd: t.nav_price_usd,
      nav_source: t.nav_source
    }));

  const flagshipTokens = FLAGSHIP_SYMBOLS
    .map((sym) => allTokens.find((t) => t.symbol === sym))
    .filter(Boolean);

  const totalLiveChainlinkTvlUsd = Number(
    allTokens
      .filter((t) => t.nav_source === 'chainlink_base_mainnet' && t.implied_tvl_usd)
      .reduce((acc, t) => acc + t.implied_tvl_usd, 0)
      .toFixed(2)
  );

  return {
    schema_version: '1.0.0',
    fetched_at: fetchedAt,
    fetched_at_unix: fetchedAtUnix,
    network: {
      chain: baseChain.chain || 'base',
      chain_id: Number(baseChain.chain_id || 8453),
      rpc_source: BASE_MAINNET_RPC,
      policy_registry_address: baseChain.policy_registry_address || '0x8453000000000000000000000000000000000002',
      token_supply_manager_address: baseChain.token_supply_manager_address || null,
      token_factory_address: baseChain.token_factory_address || null,
      mode: 'READ_ONLY_TELEMETRY'
    },
    summary: {
      pages_fetched: pages,
      total_tokens: allTokens.length,
      live_chainlink_nav_feeds: liveNavFeeds.length,
      corporate_action_tokens: corporateActions.length,
      total_live_chainlink_tvl_usd: totalLiveChainlinkTvlUsd
    },
    live_nav_feeds: liveNavFeeds,
    corporate_actions: corporateActions,
    flagship_tokens: flagshipTokens,
    tokens: allTokens
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const payload = await collectLiveBaseStocks();
  await mkdir(path.dirname(OUTPUT_PATH), { recursive: true });
  await writeFile(OUTPUT_PATH, JSON.stringify(payload, null, 2) + '\n', 'utf8');
  console.log(JSON.stringify({
    saved: OUTPUT_PATH,
    fetched_at: payload.fetched_at,
    summary: payload.summary,
    sample_live_navs: payload.live_nav_feeds.map((f) => `${f.symbol}=$${f.price_usd.toFixed(2)} (m=${f.multiplier})`),
    corporate_actions: payload.corporate_actions.map((c) => `${c.symbol}=${c.multiplier}x`)
  }, null, 2));
}
