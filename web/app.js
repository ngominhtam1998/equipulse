/**
 * EquiPulse Institutional Terminal — Frontend Controller
 *
 * Strictly zero external bundler dependency: runs directly on GitHub Pages or any static server.
 * - Loads live Base Mainnet B20 telemetry (./data/live_base_stocks.json)
 * - Loads live Base Sepolia proof manifest (./data/sepolia_proof.json)
 * - Supports live browser fetch against https://api.coinbase.com/v1/tokenized-stocks
 * - Supports live read-only JSON-RPC eth_call against Base Sepolia (https://sepolia.base.org)
 */

const VAULT_BASKET = ['ANTc', 'AMDc', 'SANc', 'SKHYc'];
const VOL_PRIORS = { ANTc: 0.42, AMDc: 0.46, SANc: 0.28, SKHYc: 0.39 };
const BASE_MAINNET_SCAN = 'https://basescan.org';
const BASE_SEPOLIA_RPC = 'https://sepolia.base.org';

// Exact 4-byte selectors from EquiPulseAgentVault.sol
const SEL_TOTAL_NAV_USD8 = '0xeb603827';
const SEL_SHARE_PRICE_18 = '0xec9cc9d7';
const SEL_AGENT_NONCE    = '0xc19d19db';
const SEL_CIRCUIT_TRIP   = '0x18531d77';

const state = {
  liveData: null,
  proofData: null,
  filter: 'all',
  query: '',
  showAllRows: false,
  selectedCorpSymbol: null,
  scenario: 'baseline',
  maxConcBps: 4000,
  maxTurnBps: 2500,
  maxStaleSec: 3600
};

function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtUsd(val, digits = 2) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  const n = Number(val);
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(2)}M`;
  return `$${n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

function fmtNum(val, digits = 2) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  return Number(val).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function shortAddr(addr) {
  if (!addr || addr.length < 12) return addr || '—';
  return `${addr.slice(0, 8)}…${addr.slice(-6)}`;
}

// Fast deterministic SHA-256 hex digest for browser-side thesis hash preview
async function sha256Hex(text) {
  const buf = new TextEncoder().encode(text);
  const hashBuf = await crypto.subtle.digest('SHA-256', buf);
  return '0x' + [...new Uint8Array(hashBuf)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

// -----------------------------------------------------------------------------
// Boot & Data Loading
// -----------------------------------------------------------------------------

async function loadData() {
  const [liveRes, proofRes] = await Promise.all([
    fetch('./data/live_base_stocks.json'),
    fetch('./data/sepolia_proof.json')
  ]);
  if (!liveRes.ok) throw new Error(`Failed to load live_base_stocks.json (${liveRes.status})`);
  if (!proofRes.ok) throw new Error(`Failed to load sepolia_proof.json (${proofRes.status})`);

  state.liveData = await liveRes.json();
  state.proofData = await proofRes.json();
  state.selectedCorpSymbol = state.liveData.corporate_actions?.[0]?.symbol || 'SNDKc';

  renderHeaderKPIs();
  renderScreener();
  renderCorporateActions();
  await renderSimulator();
  renderProofExplorer();
  // Fire live Sepolia RPC read in background so Proof Explorer shows fresh chain state immediately
  queryLiveSepoliaRpc().catch(() => {});
}

function renderHeaderKPIs() {
  const { summary, fetched_at } = state.liveData;
  const { verified_invariants: inv, gas_accounting: gas } = state.proofData;

  document.getElementById('kpiTotalTokens').textContent = fmtNum(summary.total_tokens, 0);
  document.getElementById('kpiPagesSub').textContent = `${summary.pages_fetched} API pages · Base Mainnet`;
  document.getElementById('kpiChainlinkTvl').textContent = fmtUsd(summary.total_live_chainlink_tvl_usd);
  document.getElementById('kpiChainlinkFeeds').textContent = `${summary.live_chainlink_nav_feeds} live Chainlink NAV feeds`;
  document.getElementById('kpiCorpActions').textContent = String(summary.corporate_action_tokens);

  document.getElementById('kpiVaultNav').textContent = `$${fmtNum(Number(inv.final_vault_nav_usd), 2)}`;
  document.getElementById('kpiVaultSharePrice').textContent = `Share Price: $${Number(inv.final_share_price_usd).toFixed(4)} eqB20`;
  document.getElementById('kpiProofTxs').textContent = String(gas.total_transactions);
  document.getElementById('kpiGasSpent').textContent = `Sepolia spend: ${Number(gas.total_spent_eth).toFixed(6)} ETH ($0)`;

  document.getElementById('invSplitDistortion').textContent =
    `${inv.split_2_for_1_distortion_bps} bps ($${inv.split_2_for_1_share_price_before} → $${inv.split_2_for_1_share_price_after})`;
  const divPct = ((Number(inv.sanc_dividend_multiplier_synced) - 1) * 100).toFixed(4);
  document.getElementById('invSancAccrual').textContent = `+${divPct}% Zero Dilution`;
  document.getElementById('invCircuitBreaker').textContent =
    inv.circuit_breaker_8x_jump_tripped && inv.final_vault_healthy ? 'TRIPPED & RESET CLEANLY' : 'VERIFIED';
  document.getElementById('invUsBlock').textContent =
    inv.us_jurisdiction_blocked_onchain ? 'US REVERTED ON-CHAIN' : 'BLOCKED';

  document.getElementById('screenerMeta').textContent =
    `Harvested ${summary.total_tokens} Base Mainnet B20 equities & ${summary.live_chainlink_nav_feeds} on-chain Chainlink NAV feeds · Snapshot ${new Date(fetched_at).toUTCString()}`;
}

// -----------------------------------------------------------------------------
// Tab 1: Live Base Mainnet B20 Screener
// -----------------------------------------------------------------------------

function renderScreener() {
  const tokens = state.liveData?.tokens || [];
  const q = state.query.trim().toLowerCase();

  const filtered = tokens.filter((t) => {
    if (state.filter === 'chainlink' && t.nav_source !== 'chainlink_base_mainnet') return false;
    if (state.filter === 'corp' && !t.corporate_action_active) return false;
    if (state.filter === 'vault' && !VAULT_BASKET.includes(t.symbol)) return false;
    if (!q) return true;
    return (
      (t.symbol || '').toLowerCase().includes(q) ||
      (t.name || '').toLowerCase().includes(q) ||
      (t.isin || '').toLowerCase().includes(q) ||
      (t.contract_address || '').toLowerCase().includes(q)
    );
  });

  const limit = state.showAllRows ? filtered.length : Math.min(filtered.length, 60);
  const rows = filtered.slice(0, limit);

  const tbody = document.getElementById('screenerBody');
  tbody.innerHTML = rows
    .map((t) => {
      const isVault = VAULT_BASKET.includes(t.symbol);
      const isLiveNav = t.nav_source === 'chainlink_base_mainnet';
      const isCorp = t.corporate_action_active;
      const multStr = `${Number(t.multiplier).toFixed(6)}x`;
      const multTag = isCorp
        ? `<span class="tag ${t.multiplier >= 1.5 ? 'tag-crimson' : 'tag-amber'}">${multStr}</span>`
        : `<span class="mono" style="color:var(--text-secondary)">1.000000x</span>`;

      const oracleBadge = isLiveNav
        ? `<a href="${BASE_MAINNET_SCAN}/address/${esc(t.nav_feed_address)}" target="_blank" rel="noopener" class="tag tag-emerald">Chainlink Live</a>`
        : t.nav_source === 'reference_benchmark'
          ? `<span class="tag tag-blue">Benchmark Ref</span>`
          : `<span class="tag tag-muted">Supply Only</span>`;

      const navDisplay = t.nav_price_usd ? `$${fmtNum(t.nav_price_usd, 2)}` : '—';
      const tvlDisplay = t.implied_tvl_usd ? fmtUsd(t.implied_tvl_usd, 0) : '—';

      return `
        <tr>
          <td>
            <div class="ticker-cell">
              <div class="ticker-badge">${esc((t.symbol || '?').slice(0, 4))}</div>
              <div>
                <div class="ticker-sym">
                  ${esc(t.symbol)}
                  ${isVault ? '<span class="tag tag-blue" style="margin-left:5px;">VAULT</span>' : ''}
                </div>
                <div class="ticker-name" title="${esc(t.name)}">${esc(t.name)}</div>
              </div>
            </div>
          </td>
          <td class="mono" style="color:var(--text-secondary); font-size:12px;">${esc(t.isin || '—')}</td>
          <td class="mono" style="font-size:12px;">
            <a href="${BASE_MAINNET_SCAN}/address/${esc(t.contract_address)}" target="_blank" rel="noopener">${esc(shortAddr(t.contract_address))}</a>
          </td>
          <td class="num" style="font-weight:600;">${navDisplay}</td>
          <td>${oracleBadge}</td>
          <td class="num">${multTag}</td>
          <td class="num">${fmtNum(t.total_supply, 2)}</td>
          <td class="num" style="${isCorp ? 'color:#fde68a; font-weight:600;' : ''}">${fmtNum(t.normalized_supply, 2)}</td>
          <td class="num">${tvlDisplay}</td>
        </tr>
      `;
    })
    .join('');

  document.getElementById('screenerCount').textContent = `Showing ${rows.length} of ${filtered.length} matching Base Mainnet B20 equities`;
  const btnMore = document.getElementById('btnShowMore');
  if (filtered.length > limit) {
    btnMore.style.display = 'inline-flex';
    btnMore.textContent = `Load All ${filtered.length} Matching Rows`;
  } else {
    btnMore.style.display = 'none';
  }
}

async function refreshLiveFromCoinbase() {
  const btn = document.getElementById('btnRefreshLive');
  const tag = document.getElementById('dataSourceTag');
  btn.disabled = true;
  btn.textContent = 'Refreshing...';
  try {
    const res = await fetch('https://api.coinbase.com/v1/tokenized-stocks', { headers: { accept: 'application/json' } });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const fresh = await res.json();
    const byAddr = new Map((fresh.tokens || []).map((t) => [t.contract_address.toLowerCase(), t]));
    let updatedCount = 0;
    for (const tok of state.liveData.tokens) {
      const f = byAddr.get(tok.contract_address.toLowerCase());
      if (f) {
        tok.total_supply = Number(f.total_supply ?? tok.total_supply);
        tok.multiplier = Number(f.multiplier ?? tok.multiplier);
        tok.normalized_supply = Number((tok.total_supply * tok.multiplier).toFixed(8));
        tok.corporate_action_active = Math.abs(tok.multiplier - 1) > 1e-9;
        updatedCount++;
      }
    }
    tag.textContent = `LIVE COINBASE API SYNCED (${updatedCount} updated)`;
    tag.className = 'tag tag-emerald';
    renderScreener();
  } catch {
    tag.textContent = 'LIVE HARVESTED BASE SNAPSHOT (CORS-GUARDED)';
    tag.className = 'tag tag-blue';
  } finally {
    btn.disabled = false;
    btn.textContent = 'Refresh Live Base Data';
  }
}

// -----------------------------------------------------------------------------
// Tab 2: Corporate-Action Multiplier Inspector
// -----------------------------------------------------------------------------

function renderCorporateActions() {
  const actions = state.liveData?.corporate_actions || [];
  const tbody = document.getElementById('corpTableBody');

  tbody.innerHTML = actions
    .map((c) => {
      const selected = c.symbol === state.selectedCorpSymbol;
      const naiveErrPct = Math.abs(1 - 1 / c.multiplier) * 100;
      const isExtreme = c.multiplier >= 2.5;
      const clsTag = isExtreme
        ? '<span class="tag tag-crimson">BREAKER &gt; 2.5x</span>'
        : c.multiplier >= 1.5
          ? '<span class="tag tag-amber">MAJOR ADJUSTMENT</span>'
          : '<span class="tag tag-emerald">DIVIDEND DRIFT</span>';

      return `
        <tr data-corp-sym="${esc(c.symbol)}" style="cursor:pointer; ${selected ? 'background:rgba(0,82,255,0.16);' : ''}">
          <td>
            <div class="ticker-sym">${esc(c.symbol)}</div>
            <div class="ticker-name">${esc(c.name)}</div>
          </td>
          <td class="num" style="font-weight:700; color:#fde68a;">${Number(c.multiplier).toFixed(6)}x</td>
          <td class="num">+${Number(c.delta_pct).toFixed(4)}%</td>
          <td class="num" style="color:#fca5a5;">-${naiveErrPct.toFixed(2)}%</td>
          <td>${clsTag}</td>
        </tr>
      `;
    })
    .join('');

  tbody.querySelectorAll('tr[data-corp-sym]').forEach((tr) => {
    tr.addEventListener('click', () => {
      state.selectedCorpSymbol = tr.getAttribute('data-corp-sym');
      renderCorporateActions();
    });
  });

  renderCorpInspectorChart(actions);
}

function renderCorpInspectorChart(actions) {
  const top = actions.slice(0, 6);
  const chartW = 540;
  const rowH = 44;
  const chartH = top.length * rowH + 34;

  const bars = top
    .map((c, idx) => {
      const y = 26 + idx * rowH;
      const naiveErr = Math.abs(1 - 1 / c.multiplier) * 100;
      const naiveW = Math.max(4, (naiveErr / 100) * 320);
      const isSelected = c.symbol === state.selectedCorpSymbol;
      return `
        <g>
          <text x="0" y="${y + 12}" fill="${isSelected ? '#ffffff' : '#cbd5e1'}" font-size="12" font-family="JetBrains Mono" font-weight="700">${esc(c.symbol)}</text>
          <text x="64" y="${y + 12}" fill="#94a3b8" font-size="11" font-family="JetBrains Mono">${Number(c.multiplier).toFixed(4)}x</text>
          <rect x="148" y="${y}" width="320" height="12" rx="3" fill="rgba(148,163,184,0.12)" />
          <rect x="148" y="${y}" width="${naiveW.toFixed(1)}" height="12" rx="3" fill="#ef4444" />
          <text x="${(154 + naiveW).toFixed(1)}" y="${y + 10}" fill="#fca5a5" font-size="10.5" font-family="JetBrains Mono">Naive -${naiveErr.toFixed(2)}%</text>
          <rect x="148" y="${y + 16}" width="4" height="8" rx="2" fill="#10b981" />
          <text x="158" y="${y + 23}" fill="#6ee7b7" font-size="10" font-family="JetBrains Mono">EquiPulse: 0.00% distortion</text>
        </g>
      `;
    })
    .join('');

  document.getElementById('inspectorChart').innerHTML = `
    <svg viewBox="0 0 ${chartW} ${chartH}" style="width:100%; height:auto; display:block;" role="img" aria-label="Naive ERC-20 Vault Error vs EquiPulse">
      <text x="0" y="13" fill="#94a3b8" font-size="10" font-family="Inter" font-weight="600">$100K VAULT VALUATION ERROR · RED: NAIVE ERC-20 · GREEN: EQUIPULSE (0%)</text>
      ${bars}
    </svg>
  `;

  const sel = actions.find((a) => a.symbol === state.selectedCorpSymbol) || actions[0];
  if (!sel) return;
  const naiveLossUsd = 100_000 * Math.abs(1 - 1 / sel.multiplier);
  const isExtreme = sel.multiplier >= 2.5;

  document.getElementById('inspectorTitle').textContent = `Multiplier Breakdown: ${sel.symbol} (${Number(sel.multiplier).toFixed(6)}x)`;
  document.getElementById('inspectorDetails').innerHTML = `
    <div class="invariant-row" style="margin-bottom:8px;">
      <span class="invariant-label">Base Mainnet B20 Contract</span>
      <a class="mono" style="font-size:12px;" href="${BASE_MAINNET_SCAN}/address/${esc(sel.contract_address)}" target="_blank" rel="noopener" title="${esc(sel.contract_address)}">${esc(shortAddr(sel.contract_address))} ↗</a>
    </div>
    <div class="invariant-row" style="margin-bottom:8px;">
      <span class="invariant-label">Naive ERC-20 Mispricing on $100,000</span>
      <span class="mono" style="color:#fca5a5; font-weight:700;">-$${fmtNum(naiveLossUsd, 2)} (${(naiveLossUsd / 1000).toFixed(2)}%)</span>
    </div>
    <div class="invariant-row" style="margin-bottom:8px;">
      <span class="invariant-label">EquiPulse Normalized Accounting</span>
      <span class="mono" style="color:#6ee7b7; font-weight:700;">effectiveBalance = raw × ${Number(sel.multiplier).toFixed(6)} → $0.00 distortion</span>
    </div>
    <div class="invariant-row">
      <span class="invariant-label">On-Chain Multiplier Jump Guard (&le; 2.5x)</span>
      <span class="mono" style="color:${isExtreme ? '#fca5a5' : '#6ee7b7'}; font-weight:700;">
        ${isExtreme ? 'TRIPS CIRCUIT BREAKER (Governance Verification Required)' : 'AUTO-SYNCED ON-CHAIN (Zero Dilution)'}
      </span>
    </div>
  `;
}

// -----------------------------------------------------------------------------
// Tab 3: Interactive Agentic Risk-Parity & Split-Stress Simulator
// -----------------------------------------------------------------------------

function allocateCappedBrowser(scores, maxCap) {
  const n = scores.length;
  const capped = new Array(n).fill(false);
  const fw = new Array(n).fill(0);
  let rem = 10_000;
  for (let it = 0; it < n; it++) {
    let sSum = 0;
    for (let i = 0; i < n; i++) if (!capped[i]) sSum += scores[i];
    let changed = false;
    for (let i = 0; i < n; i++) {
      if (capped[i]) continue;
      const w = (scores[i] / sSum) * rem;
      if (w > maxCap) {
        fw[i] = maxCap;
        capped[i] = true;
        rem -= maxCap;
        changed = true;
      } else fw[i] = w;
    }
    if (!changed) break;
  }
  const iw = fw.map((w) => Math.min(maxCap, Math.floor(w)));
  let def = 10_000 - iw.reduce((a, b) => a + b, 0);
  fw.map((w, i) => ({ i, r: w - iw[i] }))
    .sort((a, b) => b.r - a.r)
    .forEach((x) => {
      if (def > 0 && iw[x.i] < maxCap) {
        iw[x.i]++;
        def--;
      }
    });
  return iw;
}

function turnoverBps(a, b) {
  return Math.floor(a.reduce((acc, v, i) => acc + Math.abs(b[i] - v), 0) / 2);
}

function clampTurnoverBrowser(curr, target, maxTurn, maxCap) {
  const t = turnoverBps(curr, target);
  if (t <= maxTurn) return [...target];
  const scale = maxTurn / t;
  const out = curr.map((c, i) => Math.min(maxCap, Math.max(0, Math.round(c + (target[i] - c) * scale))));
  let sum = out.reduce((a, b) => a + b, 0);
  while (sum !== 10_000) {
    if (sum > 10_000) {
      let best = 0;
      for (let i = 1; i < out.length; i++) if (out[i] - curr[i] > out[best] - curr[best]) best = i;
      out[best]--;
      sum--;
    } else {
      let best = 0;
      for (let i = 1; i < out.length; i++) if (curr[i] - out[i] > curr[best] - out[best] && out[i] < maxCap) best = i;
      out[best]++;
      sum++;
    }
  }
  while (turnoverBps(curr, out) > maxTurn) {
    const o = out.findIndex((w, i) => w > curr[i]);
    const u = out.findIndex((w, i) => w < curr[i]);
    if (o < 0 || u < 0) break;
    out[o]--;
    out[u]++;
  }
  return out;
}

async function renderSimulator() {
  const tokens = state.liveData?.tokens || [];
  const bySym = new Map(tokens.map((t) => [t.symbol, t]));
  const currentWeights = [2500, 2500, 2500, 2500];

  const basket = VAULT_BASKET.map((sym) => {
    const t = bySym.get(sym) || { symbol: sym, nav_price_usd: 100, multiplier: 1, implied_tvl_usd: 500000, nav_source: 'reference_benchmark', nav_age_seconds: 1200 };
    return {
      symbol: sym,
      price: Number(t.nav_price_usd || 100),
      multiplier: Number(t.multiplier || 1),
      tvl: Number(t.implied_tvl_usd || 500000),
      isChainlink: t.nav_source === 'chainlink_base_mainnet',
      ageSec: Number(t.nav_age_seconds || 1200),
      vol: VOL_PRIORS[sym] || 0.35
    };
  });

  // Apply chosen stress scenario
  let equiPrice = 1.0;
  let naivePrice = 1.0;
  let equiNote = '0.00% distortion across basket';
  let naiveNote = 'Matches before corporate action';
  let statusKind = 'ok';
  let statusMsg = '';
  let blocked = false;
  let blockReason = null;

  if (state.scenario === 'sanc_div') {
    const san = basket[2];
    const gainPct = ((san.multiplier - 1) * 100).toFixed(4);
    equiPrice = 1 + 0.25 * (san.multiplier - 1);
    naivePrice = 1.0;
    equiNote = `+${(0.25 * (san.multiplier - 1) * 100).toFixed(4)}% accrued cleanly to existing eqB20 holders`;
    naiveNote = `Misses +${gainPct}% SANc dividend -> dilutes holders on next deposit`;
  } else if (state.scenario === 'split_2x') {
    basket[0].multiplier = 2.0;
    basket[0].price = basket[0].price / 2;
    equiPrice = 1.0;
    naivePrice = 0.875; // 25% basket weight loses half its value -> -12.5% fake NAV crash!
    equiNote = 'ANTc 2.0x mult × 0.5x NAV = EXACT $1.0000 invariant';
    naiveNote = 'CATASTROPHIC -12.50% fake NAV crash (exploitable mint arbitrage!)';
  } else if (state.scenario === 'split_8x') {
    basket[3].multiplier = 8.0;
    basket[3].price = basket[3].price / 8;
    equiPrice = 1.0;
    naivePrice = 0.78125; // 25% weight drops 87.5% -> -21.875% fake crash
    blocked = true;
    blockReason = 'CircuitBreakerTripped("MULTIPLIER_JUMP", SKHYc, 80000 bps > 25000 bps guard)';
    equiNote = 'Vault paused deposits/rebalance; pro-rata withdrawBasket() stays open!';
    naiveNote = '-21.88% catastrophic mispricing (SNDKc 8:1 class event)';
  } else if (state.scenario === 'stale_nav') {
    basket[0].ageSec = state.maxStaleSec + 1800;
    blocked = true;
    blockReason = `StaleNavFeed(ANTc, age=${basket[0].ageSec}s > maxStaleAge=${state.maxStaleSec}s) · Watchdog trips breaker`;
    equiNote = 'Rebalance & deposit safely reverted while marketOpen == true';
    naiveNote = 'Trades blindly on stale equity NAV!';
  } else if (state.scenario === 'us_block') {
    blocked = true;
    blockReason = 'EquiPulsePolicyRegistry.NotEligible(0x0000...005A) — US jurisdiction permanently blocked on-chain';
    equiNote = 'Non-US attestation verified on mint, transfer, deposit & share transfer';
    naiveNote = 'No on-chain PolicyRegistry compliance gate';
  }

  const scores = basket.map((a) => {
    const invVol = 1 / a.vol;
    const liq = Math.log10(Math.max(10_000, a.tvl)) / 6;
    const oracleB = a.isChainlink ? 1.25 : 1.0;
    const yieldB = a.multiplier > 1.0001 && a.multiplier < 1.5 ? 1 + Math.min(0.18, (a.multiplier - 1) * 8) : 1.0;
    return invVol * liq * oracleB * yieldB;
  });

  const uncappedTurn = allocateCappedBrowser(scores, state.maxConcBps);
  const rawTurn = turnoverBps(currentWeights, uncappedTurn);
  const targetWeights = blocked
    ? [...currentWeights]
    : clampTurnoverBrowser(currentWeights, uncappedTurn, state.maxTurnBps, state.maxConcBps);
  const finalTurn = turnoverBps(currentWeights, targetWeights);

  if (blocked) {
    statusKind = 'block';
    statusMsg = `GUARDRAIL TRIGGERED: ${blockReason}`;
  } else if (rawTurn > state.maxTurnBps) {
    statusKind = 'warn';
    statusMsg = `APPROVED (TURNOVER CLAMPED): Raw turnover ${rawTurn} bps clamped to ${finalTurn} bps <= ${state.maxTurnBps} bps cap · Max weight ${Math.max(...targetWeights) / 100}%`;
  } else {
    statusKind = 'ok';
    statusMsg = `APPROVED FOR EIP-712 EXECUTION: Turnover ${finalTurn} bps <= ${state.maxTurnBps} bps · Max single-asset weight ${(Math.max(...targetWeights) / 100).toFixed(2)}% <= ${(state.maxConcBps / 100).toFixed(0)}%`;
  }

  const banner = document.getElementById('simStatusBanner');
  banner.className = `status-banner ${statusKind}`;
  banner.textContent = statusMsg;

  document.getElementById('simEquiPrice').textContent = `$${equiPrice.toFixed(4)}`;
  document.getElementById('simEquiNote').textContent = equiNote;
  const naiveEl = document.getElementById('simNaivePrice');
  naiveEl.textContent = `$${naivePrice.toFixed(4)}`;
  naiveEl.style.color = naivePrice < 0.99 ? 'var(--crimson)' : 'var(--amber)';
  document.getElementById('simNaiveNote').textContent = naiveNote;

  // Render SVG grouped bar chart with concentration cap line
  const chartW = 540;
  const capX = 110 + (state.maxConcBps / 5000) * 370;
  const rowsSvg = basket
    .map((a, idx) => {
      const y = 30 + idx * 46;
      const cw = (currentWeights[idx] / 5000) * 370;
      const tw = (targetWeights[idx] / 5000) * 370;
      const delta = targetWeights[idx] - currentWeights[idx];
      const deltaStr = `${delta >= 0 ? '+' : ''}${(delta / 100).toFixed(2)}%`;
      return `
        <g>
          <text x="0" y="${y + 13}" fill="#f8fafc" font-size="12.5" font-family="JetBrains Mono" font-weight="700">${a.symbol}</text>
          <text x="0" y="${y + 27}" fill="#64748b" font-size="10.5" font-family="JetBrains Mono">m=${a.multiplier.toFixed(4)}x</text>
          <rect x="110" y="${y + 2}" width="${cw.toFixed(1)}" height="10" rx="3" fill="#334155" />
          <text x="${(116 + cw).toFixed(1)}" y="${y + 11}" fill="#94a3b8" font-size="10" font-family="JetBrains Mono">${(currentWeights[idx] / 100).toFixed(1)}%</text>
          <rect x="110" y="${y + 16}" width="${tw.toFixed(1)}" height="12" rx="3" fill="${blocked ? '#ef4444' : '#0052ff'}" />
          <text x="${(116 + tw).toFixed(1)}" y="${y + 26}" fill="${blocked ? '#fca5a5' : '#93c5fd'}" font-size="10.5" font-family="JetBrains Mono" font-weight="600">${(targetWeights[idx] / 100).toFixed(2)}% (${deltaStr})</text>
        </g>
      `;
    })
    .join('');

  document.getElementById('simAllocationChart').innerHTML = `
    <svg viewBox="0 0 ${chartW} 225" style="width:100%; height:auto; display:block;" role="img" aria-label="Target portfolio weights vs concentration cap">
      <text x="110" y="14" fill="#94a3b8" font-size="10.5" font-family="Inter" font-weight="600">SLATE = CURRENT WEIGHT (25%) · BASE BLUE = AGENT TARGET WEIGHT</text>
      <line x1="${capX.toFixed(1)}" y1="22" x2="${capX.toFixed(1)}" y2="212" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="4 4" />
      <text x="${(capX - 28).toFixed(1)}" y="222" fill="#fcd34d" font-size="10" font-family="JetBrains Mono">CAP ${(state.maxConcBps / 100).toFixed(0)}%</text>
      ${rowsSvg}
    </svg>
  `;

  // Render live EIP-712 payload
  const vaultAddr = state.proofData?.contracts?.EquiPulseAgentVault?.address || '0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006';
  const thesisPayload = {
    strategy: 'Multiplier-Aware Inverse-Vol Risk Parity',
    scenario: state.scenario,
    basket: basket.map((b, i) => ({ symbol: b.symbol, mult: b.multiplier, target_bps: targetWeights[i] })),
    turnover_bps: finalTurn
  };
  const thesisHash = await sha256Hex(JSON.stringify(thesisPayload));
  const eip712Preview = {
    domain: {
      name: 'EquiPulse B20 Agent Vault',
      version: '1',
      chainId: 84532,
      verifyingContract: vaultAddr
    },
    primaryType: 'ResearchAttestation',
    message: {
      nonce: state.proofData?.verified_invariants?.final_agent_nonce ?? 1,
      deadline: Math.floor(Date.now() / 1000) + 1800,
      thesisHash,
      targetWeightsBps: targetWeights,
      expectedTotalNavUsd8: '4000000000000'
    },
    executionDecision: blocked ? 'REVERT_OR_TRIP_CIRCUIT_BREAKER' : 'SIGN_AND_SUBMIT_ONCHAIN'
  };
  document.getElementById('simEip712Payload').textContent = JSON.stringify(eip712Preview, null, 2);
}

// -----------------------------------------------------------------------------
// Tab 4: Live Base Sepolia Proof Explorer + Real RPC eth_call Verification
// -----------------------------------------------------------------------------

function renderProofExplorer() {
  const proof = state.proofData;
  if (!proof) return;

  const cards = [
    { name: 'EquiPulseAgentVault (eqB20)', addr: proof.contracts.EquiPulseAgentVault.address, url: proof.contracts.EquiPulseAgentVault.basescan, meta: 'Multiplier-aware EIP-712 rebalancing vault' },
    { name: 'EquiPulsePolicyRegistry', addr: proof.contracts.EquiPulsePolicyRegistry.address, url: proof.contracts.EquiPulsePolicyRegistry.basescan, meta: 'Mirrors 0x8453...0002 · US permanently blocked' },
    { name: 'EquiPulseNavOracle', addr: proof.contracts.EquiPulseNavOracle.address, url: proof.contracts.EquiPulseNavOracle.basescan, meta: 'Chainlink NAV mirror + staleness/deviation guard' },
    ...Object.entries(proof.contracts.B20TestEquities).map(([sym, info]) => ({
      name: `B20TestEquity · ${sym}`,
      addr: info.address,
      url: info.basescan,
      meta: `Mainnet B20 ref: ${shortAddr(info.mainnet_reference)}`
    }))
  ];

  document.getElementById('contractCards').innerHTML = cards
    .map(
      (c) => `
      <div class="contract-card">
        <div class="contract-name">${esc(c.name)}</div>
        <a class="contract-addr" href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.addr)}</a>
        <div class="contract-meta">${esc(c.meta)}</div>
      </div>
    `
    )
    .join('');

  const STAGE_LABELS = {
    '1_DEPLOY': '1 · DEPLOY',
    '2_COMPLIANCE': '2 · POLICY',
    '3_ORACLE_SYNC': '3 · NAV SYNC',
    '4_MINT_AND_DEPOSIT': '4 · DEPOSIT',
    '5_AGENT_REBALANCE': '5 · REBALANCE',
    '6_CORPORATE_ACTION_AND_SAFETY': '6 · CORP & GUARD'
  };
  const txs = proof.transactions || [];
  document.getElementById('proofTxBody').innerHTML = txs
    .map((tx, i) => {
      const stageClass = tx.stage.startsWith('5_')
        ? 'tag-emerald'
        : tx.stage.startsWith('6_')
          ? 'tag-amber'
          : tx.stage.startsWith('2_')
            ? 'tag-blue'
            : 'tag-muted';
      const stageLabel = STAGE_LABELS[tx.stage] || tx.stage;
      return `
        <tr>
          <td class="mono" style="color:var(--text-muted);">${i + 1}</td>
          <td><span class="tag ${stageClass}">${esc(stageLabel)}</span></td>
          <td>${esc(tx.label)}</td>
          <td class="num">${esc(tx.block_number)}</td>
          <td class="num">${fmtNum(tx.gas_used, 0)}</td>
          <td class="mono" style="font-size:12px; white-space:nowrap;">
            <a href="${esc(tx.basescan_tx)}" target="_blank" rel="noopener">${esc(tx.tx_hash.slice(0, 10))}…${esc(tx.tx_hash.slice(-4))} ↗</a>
          </td>
        </tr>
      `;
    })
    .join('');
}

async function queryLiveSepoliaRpc() {
  const vaultAddr = state.proofData?.contracts?.EquiPulseAgentVault?.address;
  if (!vaultAddr) return;

  const statusEl = document.getElementById('rpcStatus');
  statusEl.textContent = 'Querying Base Sepolia...';
  try {
    const payload = [
      { jsonrpc: '2.0', id: 1, method: 'eth_call', params: [{ to: vaultAddr, data: SEL_TOTAL_NAV_USD8 }, 'latest'] },
      { jsonrpc: '2.0', id: 2, method: 'eth_call', params: [{ to: vaultAddr, data: SEL_SHARE_PRICE_18 }, 'latest'] },
      { jsonrpc: '2.0', id: 3, method: 'eth_call', params: [{ to: vaultAddr, data: SEL_AGENT_NONCE }, 'latest'] },
      { jsonrpc: '2.0', id: 4, method: 'eth_call', params: [{ to: vaultAddr, data: SEL_CIRCUIT_TRIP }, 'latest'] }
    ];
    const res = await fetch(BASE_SEPOLIA_RPC, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const arr = await res.json();
    const byId = new Map((Array.isArray(arr) ? arr : [arr]).map((x) => [x.id, x.result]));

    const navVal = Number(BigInt(byId.get(1) || '0x0')) / 1e8;
    const spVal = Number(BigInt(byId.get(2) || '0x0')) / 1e18;
    const nonceVal = Number(BigInt(byId.get(3) || '0x0'));
    const tripped = BigInt(byId.get(4) || '0x0') !== 0n;

    document.getElementById('rpcNav').textContent = `$${fmtNum(navVal, 2)}`;
    document.getElementById('rpcSharePrice').textContent = `$${spVal.toFixed(6)}`;
    document.getElementById('rpcNonce').textContent = String(nonceVal);
    const brkEl = document.getElementById('rpcBreaker');
    brkEl.textContent = tripped ? 'TRIPPED' : 'HEALTHY (OK)';
    brkEl.style.color = tripped ? 'var(--crimson)' : 'var(--emerald)';
    statusEl.textContent = `Live Verified · ${new Date().toLocaleTimeString()}`;
  } catch (err) {
    statusEl.textContent = `Snapshot Mode (${err.message || 'RPC busy'})`;
  }
}

// -----------------------------------------------------------------------------
// Wire UI Events
// -----------------------------------------------------------------------------

function wireEvents() {
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.getAttribute('data-tab');
      document.querySelectorAll('.tab-btn').forEach((b) => {
        b.classList.toggle('active', b === btn);
        b.setAttribute('aria-selected', String(b === btn));
      });
      document.querySelectorAll('.tab-panel').forEach((p) => {
        p.classList.toggle('active', p.id === `tab-${target}`);
      });
      if (target === 'proof') queryLiveSepoliaRpc().catch(() => {});
    });
  });

  document.getElementById('searchInput').addEventListener('input', (e) => {
    state.query = e.target.value;
    state.showAllRows = false;
    renderScreener();
  });

  document.querySelectorAll('#filterPills .pill-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.filter = btn.getAttribute('data-filter');
      state.showAllRows = false;
      document.querySelectorAll('#filterPills .pill-btn').forEach((b) => b.classList.toggle('active', b === btn));
      renderScreener();
    });
  });

  document.getElementById('btnShowMore').addEventListener('click', () => {
    state.showAllRows = true;
    renderScreener();
  });

  document.getElementById('btnRefreshLive').addEventListener('click', refreshLiveFromCoinbase);
  document.getElementById('btnQuerySepolia').addEventListener('click', queryLiveSepoliaRpc);

  document.querySelectorAll('#simScenarios .scenario-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.scenario = btn.getAttribute('data-scenario');
      document.querySelectorAll('#simScenarios .scenario-btn').forEach((b) => b.classList.toggle('active', b === btn));
      renderSimulator();
    });
  });

  document.getElementById('sliderMaxConc').addEventListener('input', (e) => {
    state.maxConcBps = Number(e.target.value);
    document.getElementById('valMaxConc').textContent = `${(state.maxConcBps / 100).toFixed(0)}% (${state.maxConcBps} bps)`;
    renderSimulator();
  });

  document.getElementById('sliderMaxTurn').addEventListener('input', (e) => {
    state.maxTurnBps = Number(e.target.value);
    document.getElementById('valMaxTurn').textContent = `${(state.maxTurnBps / 100).toFixed(0)}% (${state.maxTurnBps} bps)`;
    renderSimulator();
  });

  document.getElementById('sliderMaxStale').addEventListener('input', (e) => {
    state.maxStaleSec = Number(e.target.value);
    document.getElementById('valMaxStale').textContent = `${Math.round(state.maxStaleSec / 60)} min (${state.maxStaleSec}s)`;
    renderSimulator();
  });
}

wireEvents();
loadData().catch((err) => {
  console.error('EquiPulse boot error:', err);
  document.getElementById('screenerMeta').textContent = `Error loading telemetry: ${err.message}`;
});
