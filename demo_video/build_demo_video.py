#!/usr/bin/env python3
"""
EquiPulse — 90-Second 1080p 30fps Broadcast Demo Video Generator
For Base Builder Quest: Stocks Maxxing Season (Track: Agentic Stock Finance)

100% FREE local tools ($0.00 API cost):
  1. Loads live Base Mainnet B20 data (web/data/live_base_stocks.json) and verified
     Base Sepolia proof manifest (web/data/sepolia_proof.json).
  2. Captures 5 crisp 2x-retina interactive views of https://ngominhtam1998.github.io/equipulse/
     via native headless Chrome DevTools Protocol (CDP) over aiohttp:
       - View 1: Hero + KPI strip + Tab 1 Live Base Mainnet 436-Stock B20 Screener ($45.90M Chainlink TVL)
       - View 2: Tab 2 Corporate-Action Multiplier Inspector (SNDKc 8.00x, SANc 1.010571x, red vs green error bars)
       - View 3: Tab 3 Agentic Risk-Parity Simulator — ANTc 2-for-1 Stock Split ($1.0000 vs $0.8750 + EIP-712 JSON)
       - View 4: Tab 3 Agentic Risk-Parity Simulator — SNDKc-Class 8:1 Jump Circuit Breaker (withdrawBasket open)
       - View 5: Tab 4 Live Base Sepolia Proof Explorer after live RPC eth_call ($40,112.73, $1.002818, HEALTHY)
  3. Synthesizes broadcast voiceover via FREE Microsoft Edge TTS (en-US-BrianMultilingualNeural),
     audits pronunciation via local faster-whisper, mixes a subtle institutional ambient pad,
     and masters via 2-pass linear FFmpeg loudnorm (-14.0 LUFS, TP <= -1.0 dBFS).
  4. Renders deterministic 1920x1080 @ 30fps H.264 High (yuv420p bt709) + AAC 48kHz stereo MP4 (+faststart).
  5. Runs Gate 3 QA: ffprobe sync check (<= 0.05s), ebur128 loudness check (-14.0 +/- 0.5 LUFS),
     filesize < 40 MB, true encoded Frame 0 (qa/frame0_real_encoded.jpg), and 3x3 contact sheet (qa/contact_sheet.jpg).

Usage:
  python demo_video/build_demo_video.py           # Full build + Gate 3 QA
  python demo_video/build_demo_video.py --preview # Capture + audio + 9 preview PNGs only
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import html
import json
import math
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

import aiohttp
import edge_tts
import numpy as np

DEMO_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEMO_DIR.parent
LIVE_STOCKS_JSON = REPO_ROOT / "web" / "data" / "live_base_stocks.json"
SEPOLIA_PROOF_JSON = REPO_ROOT / "web" / "data" / "sepolia_proof.json"

BUILD_DIR = DEMO_DIR / "build"
CAP_DIR = BUILD_DIR / "captures"
AUDIO_DIR = BUILD_DIR / "audio"
QA_DIR = DEMO_DIR / "qa"
OUT_MP4 = DEMO_DIR / "equipulse_demo_90s.mp4"

LIVE_WEB_URL = "https://ngominhtam1998.github.io/equipulse/"
GITHUB_URL = "https://github.com/ngominhtam1998/equipulse"
VAULT_ADDR = "0x742cf35C26f470f3e8ECd0e8F2aBCea3141ce006"
VAULT_SCAN_SHORT = "sepolia.basescan.org/address/0x742cf35C...ce006"

VOICE = "en-US-BrianMultilingualNeural"
VOICE_RATE = "+12%"
FPS = 30


def short_hex(val: str | None, head: int = 10, tail: int = 6) -> str:
    if not val:
        return "—"
    s = str(val).strip()
    if len(s) <= head + tail + 3:
        return s
    return f"{s[:head]}...{s[-tail:]}"


def find_browser() -> str:
    candidates = [
        os.environ.get("CHROME_BIN", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chrome") or "",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    raise RuntimeError("No Chromium/Chrome/Edge executable found. Set CHROME_BIN env var.")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def load_project_data() -> dict[str, Any]:
    live_data = json.loads(LIVE_STOCKS_JSON.read_text(encoding="utf-8"))
    proof_data = json.loads(SEPOLIA_PROOF_JSON.read_text(encoding="utf-8"))
    return {"live": live_data, "proof": proof_data}


class CDPBrowser:
    """Minimal pure-Python Chrome DevTools Protocol driver over aiohttp WebSocket."""

    def __init__(self, width: int = 1920, height: int = 1080):
        self.width = width
        self.height = height
        self.proc: subprocess.Popen[bytes] | None = None
        self.tmp_dir: str | None = None
        self.session: aiohttp.ClientSession | None = None
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self._msg_id = 0

    async def __aenter__(self) -> "CDPBrowser":
        chrome = find_browser()
        port = free_port()
        self.tmp_dir = tempfile.mkdtemp(prefix="equipulse_cdp_")
        cmd = [
            chrome,
            "--headless=new",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-gpu-vsync",
            "--disable-dev-shm-usage",
            "--hide-scrollbars",
            f"--window-size={self.width},{self.height}",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={self.tmp_dir}",
            "about:blank",
        ]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.session = aiohttp.ClientSession()

        ws_url = None
        deadline = time.time() + 20.0
        while time.time() < deadline:
            try:
                async with self.session.get(
                    f"http://127.0.0.1:{port}/json/list", timeout=aiohttp.ClientTimeout(total=2)
                ) as r:
                    targets = await r.json()
                    for t in targets:
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                            ws_url = t["webSocketDebuggerUrl"]
                            break
                    if ws_url:
                        break
            except Exception:
                await asyncio.sleep(0.25)

        if not ws_url:
            raise RuntimeError("Failed to attach to headless Chrome CDP endpoint.")

        self.ws = await self.session.ws_connect(ws_url, max_msg_size=64 * 1024 * 1024)
        await self.send("Page.enable")
        await self.send("Runtime.enable")
        await self.set_viewport(self.width, self.height, 1.0)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            if self.ws:
                await self.ws.close()
        except Exception:
            pass
        try:
            if self.session:
                await self.session.close()
        except Exception:
            pass
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        if self.tmp_dir:
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self.ws is not None
        self._msg_id += 1
        cid = self._msg_id
        payload: dict[str, Any] = {"id": cid, "method": method}
        if params:
            payload["params"] = params
        await self.ws.send_json(payload)
        while True:
            msg = await self.ws.receive()
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data.get("id") == cid:
                    if "error" in data:
                        raise RuntimeError(f"CDP error on {method}: {data['error']}")
                    return data.get("result", {})
            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                raise RuntimeError(f"CDP WebSocket closed unexpectedly during {method}")

    async def set_viewport(self, w: int, h: int, dpr: float = 1.0) -> None:
        await self.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": w, "height": h, "deviceScaleFactor": dpr, "mobile": False},
        )

    async def navigate(self, url: str, wait_sec: float = 2.0) -> None:
        await self.send("Page.navigate", {"url": url})
        for _ in range(80):
            res = await self.eval_js("document.readyState")
            if res == "complete":
                break
            await asyncio.sleep(0.15)
        await asyncio.sleep(wait_sec)

    async def eval_js(self, expr: str, await_promise: bool = False) -> Any:
        res = await self.send(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": await_promise},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def screenshot_bytes(self, fmt: str = "png", quality: int = 92) -> bytes:
        params: dict[str, Any] = {"format": fmt, "fromSurface": True}
        if fmt == "jpeg":
            params["quality"] = quality
        res = await self.send("Page.captureScreenshot", params)
        return base64.b64decode(res["data"])


async def capture_live_webapp() -> dict[str, Path]:
    """Capture 5 crisp 2x-retina interactive views of https://ngominhtam1998.github.io/equipulse/."""
    CAP_DIR.mkdir(parents=True, exist_ok=True)
    files = {
        "web_screener": CAP_DIR / "web_screener.png",
        "web_multipliers": CAP_DIR / "web_multipliers.png",
        "web_sim_split2x": CAP_DIR / "web_sim_split2x.png",
        "web_sim_split8x": CAP_DIR / "web_sim_split8x.png",
        "web_proof": CAP_DIR / "web_proof.png",
    }

    print(f"[capture] Opening live EquiPulse web app: {LIVE_WEB_URL}", flush=True)
    async with CDPBrowser(1520, 890) as br:
        await br.set_viewport(1520, 890, 2.0)
        await br.navigate(LIVE_WEB_URL, wait_sec=2.5)
        await br.eval_js("document.fonts.ready", await_promise=True)
        # Allow institutional container to breathe cleanly on 1520px viewport so all 9 screener columns fit without horizontal scroll clipping
        await br.eval_js("""
            (() => {
              const st = document.createElement('style');
              st.textContent = '.container { max-width: 1460px !important; }';
              document.head.appendChild(st);
            })()
        """)

        # Wait until live_base_stocks.json & sepolia_proof.json hydrate KPIs
        for _ in range(30):
            ready = await br.eval_js("""
                (() => {
                  const tok = document.getElementById('kpiTotalTokens')?.textContent || '';
                  const tvl = document.getElementById('kpiChainlinkTvl')?.textContent || '';
                  const rows = document.querySelectorAll('#screenerBody tr').length;
                  return tok.includes('436') && tvl.includes('$') && rows > 5;
                })()
            """)
            if ready:
                break
            await asyncio.sleep(0.35)
        await asyncio.sleep(0.4)

        # Helper to compute scroll offset that keeps sticky topbar clean above KPIs or Tabs
        y_kpis = await br.eval_js("""
            (() => {
              const el = document.querySelector('.kpi-grid');
              const tb = document.querySelector('.topbar');
              if (!el) return 0;
              return Math.max(0, Math.round(el.getBoundingClientRect().top + window.scrollY - (tb ? tb.offsetHeight : 66) - 12));
            })()
        """)
        y_tabs = await br.eval_js("""
            (() => {
              const el = document.querySelector('.tabs');
              const tb = document.querySelector('.topbar');
              if (!el) return 0;
              return Math.max(0, Math.round(el.getBoundingClientRect().top + window.scrollY - (tb ? tb.offsetHeight : 66) - 12));
            })()
        """)
        y_kpis = int(y_kpis or 0)
        y_tabs = int(y_tabs or 0)

        # 1. Tab 1: Live Base B20 Screener filtered to Live Chainlink NAV (14) + KPI Strip visible!
        await br.eval_js("""
            (() => {
              const pill = document.querySelector('#filterPills .pill-btn[data-filter="chainlink"]');
              if (pill) pill.click();
            })()
        """)
        await asyncio.sleep(0.35)
        await br.eval_js(f"window.scrollTo(0, {y_kpis})")
        await asyncio.sleep(0.35)
        files["web_screener"].write_bytes(await br.screenshot_bytes("png"))
        print(f"  captured {files['web_screener'].name} (scrollY={y_kpis})", flush=True)

        # 2. Tab 2: Corporate-Action Multiplier Inspector (SNDKc 8.00x selected + SANc 1.010571x visible in table & SVG)
        await br.eval_js("""
            (() => {
              const btn = document.querySelector('.tab-btn[data-tab="multipliers"]');
              if (btn) btn.click();
            })()
        """)
        await asyncio.sleep(0.45)
        await br.eval_js(f"window.scrollTo(0, {y_tabs})")
        await asyncio.sleep(0.35)
        files["web_multipliers"].write_bytes(await br.screenshot_bytes("png"))
        print(f"  captured {files['web_multipliers'].name} (scrollY={y_tabs})", flush=True)

        # 3. Tab 3: Agentic Risk-Parity Simulator -> ANTc 2-for-1 Stock Split
        await br.eval_js("""
            (() => {
              const btn = document.querySelector('.tab-btn[data-tab="simulator"]');
              if (btn) btn.click();
            })()
        """)
        await asyncio.sleep(0.4)
        await br.eval_js("""
            (() => {
              const s = document.querySelector('#simScenarios .scenario-btn[data-scenario="split_2x"]');
              if (s) s.click();
            })()
        """)
        await asyncio.sleep(0.5)
        await br.eval_js(f"window.scrollTo(0, {y_tabs})")
        await asyncio.sleep(0.35)
        files["web_sim_split2x"].write_bytes(await br.screenshot_bytes("png"))
        print(f"  captured {files['web_sim_split2x'].name}", flush=True)

        # 4. Tab 3: Agentic Risk-Parity Simulator -> SNDKc-Class 8:1 Jump (Circuit Breaker)
        await br.eval_js("""
            (() => {
              const s = document.querySelector('#simScenarios .scenario-btn[data-scenario="split_8x"]');
              if (s) s.click();
            })()
        """)
        await asyncio.sleep(0.5)
        await br.eval_js(f"window.scrollTo(0, {y_tabs})")
        await asyncio.sleep(0.35)
        files["web_sim_split8x"].write_bytes(await br.screenshot_bytes("png"))
        print(f"  captured {files['web_sim_split8x'].name}", flush=True)

        # 5. Tab 4: Live Base Sepolia Proof Explorer + Real RPC eth_call verification
        await br.eval_js("""
            (() => {
              const btn = document.querySelector('.tab-btn[data-tab="proof"]');
              if (btn) btn.click();
            })()
        """)
        await asyncio.sleep(0.5)
        # Wait up to 10s for live Base Sepolia RPC readout ($40,112.73 + HEALTHY + Live Verified status)
        for _ in range(25):
            rpc_ok = await br.eval_js("""
                (() => {
                  const nav = document.getElementById('rpcNav')?.textContent || '';
                  const brk = document.getElementById('rpcBreaker')?.textContent || '';
                  const st = document.getElementById('rpcStatus')?.textContent || '';
                  return nav.includes('$') && brk.includes('HEALTHY') && st.includes('Live Verified');
                })()
            """)
            if rpc_ok:
                break
            await asyncio.sleep(0.4)
        await asyncio.sleep(0.35)
        await br.eval_js(f"window.scrollTo(0, {y_tabs})")
        await asyncio.sleep(0.35)
        files["web_proof"].write_bytes(await br.screenshot_bytes("png"))
        rpc_summary = await br.eval_js("""
            (() => ({
              nav: document.getElementById('rpcNav')?.textContent,
              sp: document.getElementById('rpcSharePrice')?.textContent,
              nonce: document.getElementById('rpcNonce')?.textContent,
              breaker: document.getElementById('rpcBreaker')?.textContent,
              status: document.getElementById('rpcStatus')?.textContent
            }))()
        """)
        print(f"  captured {files['web_proof'].name} | live RPC: {rpc_summary}", flush=True)

    return files


def build_narration_beats() -> list[dict[str, str]]:
    """5 tight broadcast beats (~84-89s total) with clean phonetic clarity for en-US-BrianMultilingualNeural."""
    return [
        {
            "id": "beat1",
            "chapter": "01 · B20 Problem",
            "tts": (
                "Tokenized stocks on Base aren't ordinary ERC-twenty tokens. "
                "Right now on Base Mainnet, thirteen B-twenty equities carry live corporate-action multipliers, "
                "like SanDisk at eight-X and Santander at one-point-zero-one-X. "
                "Standard vaults crash on splits. Meet Equi-Pulse."
            ),
        },
        {
            "id": "beat2",
            "chapter": "02 · Multipliers",
            "tts": (
                "Equi-Pulse tracks all four hundred thirty-six Base B-twenty stocks and forty-five-point-nine million dollars "
                "across fourteen live Chainlink net-asset-value feeds. "
                "In our Multiplier Inspector, an eight-to-one split causes an eighty-seven-point-five percent fake crash in naive vaults, "
                "while Equi-Pulse normalizes every balance for zero-basis-point distortion."
            ),
        },
        {
            "id": "beat3",
            "chapter": "03 · Agent & Stress",
            "tts": (
                "In our Agentic Risk-Parity Simulator, watch a two-for-one stock split: "
                "a naive vault drops twelve-point-five percent, while Equi-Pulse holds one dollar flat "
                "with an EIP seven twelve signed rebalance capped at forty percent concentration and twenty-five percent turnover. "
                "On an eight-to-one jump, our circuit breaker latches instantly while withdrawals stay open, "
                "and Policy Registry blocks U.S. addresses on-chain."
            ),
        },
        {
            "id": "beat4",
            "chapter": "04 · On-Chain Proofs",
            "tts": (
                "Everything is proven live on Base Sepolia across seven contracts and thirty-five confirmed Base Scan transactions: "
                "EIP seven twelve rebalancing at seven hundred nine basis points turnover, live dividend accrual with zero dilution, "
                "two-for-one split zero-distortion proof, and eight-to-one breaker trip — "
                "plus thirty-three Foundry smart-contract tests across three thousand seventy-two fuzz and invariant calls and twelve agent tests."
            ),
        },
        {
            "id": "beat5",
            "chapter": "05 · Live Links",
            "tts": (
                "Built for Base Builder Quest, Stocks Maxxing Season, using read-only Mainnet telemetry and a Base Sepolia vault. "
                "Explore the live app and inspect every proof at the links on screen."
            ),
        },
    ]


async def synthesize_voice(beats: list[dict[str, str]], run_asr: bool = True) -> dict[str, Any]:
    """Synthesize FREE Edge TTS narration, audit via faster-whisper, mix institutional pad, 2-pass loudnorm."""
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    results = []

    for b in beats:
        mp3 = AUDIO_DIR / f"{b['id']}.mp3"
        ok = False
        for attempt in range(6):
            try:
                comm = edge_tts.Communicate(b["tts"], VOICE, rate=VOICE_RATE)
                with open(mp3, "wb") as f:
                    async for chunk in comm.stream():
                        if chunk["type"] == "audio":
                            f.write(chunk["data"])
                if mp3.exists() and mp3.stat().st_size > 2000:
                    ok = True
                    break
            except Exception as exc:
                print(f"  [tts retry {attempt + 1}] {b['id']}: {exc}", flush=True)
                await asyncio.sleep(1.8 + attempt)
        if not ok:
            raise RuntimeError(f"Edge TTS failed on {b['id']}")
        dur = probe_duration(mp3)
        results.append({**b, "mp3": str(mp3), "duration": round(dur, 3), "asr": ""})
        print(f"  [tts] {b['id']}: {dur:.3f}s", flush=True)
        await asyncio.sleep(0.35)

    if run_asr:
        try:
            from faster_whisper import WhisperModel

            model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
            for r in results:
                pcm = subprocess.check_output(
                    ["ffmpeg", "-v", "error", "-i", r["mp3"], "-ar", "16000", "-ac", "1", "-f", "f32le", "-"]
                )
                audio = np.frombuffer(pcm, dtype=np.float32)
                segs, _ = model.transcribe(audio, language="en")
                r["asr"] = " ".join(s.text.strip() for s in segs)
                print(f"  [asr] {r['id']}: {r['asr']}", flush=True)
        except Exception as exc:
            print(f"  [asr warn] Skipped ASR check: {exc}", flush=True)

    cur = 0.0
    scenes = []
    for i, r in enumerate(results):
        s_start = cur
        pre_pad = 0.20 if i == 0 else 0.28
        post_pad = 1.20 if i == len(results) - 1 else 0.42
        speech_start = round(s_start + pre_pad, 3)
        speech_end = round(speech_start + r["duration"], 3)
        s_end = round(speech_end + post_pad, 3)
        scenes.append(
            {
                "id": r["id"],
                "chapter": r["chapter"],
                "scene_start": round(s_start, 3),
                "speech_start": speech_start,
                "speech_end": speech_end,
                "scene_end": s_end,
                "speech_dur": r["duration"],
                "tts": r["tts"],
                "asr": r["asr"],
                "mp3": r["mp3"],
            }
        )
        cur = s_end

    total_frames = int(round(cur * FPS))
    total_dur = round(total_frames / FPS, 6)
    scenes[-1]["scene_end"] = total_dur

    print(f"[audio] Timeline total: {total_dur:.3f}s ({total_frames} frames @ {FPS}fps)", flush=True)
    for sc in scenes:
        print(f"  {sc['id']} ({sc['chapter']}): [{sc['scene_start']:.2f}s -> {sc['scene_end']:.2f}s]", flush=True)

    # Subtle institutional fintech ambient pad (Cadd9 -> Am9 -> Fmaj9 -> Gsus2 -> Cadd9)
    pad_wav = AUDIO_DIR / "ambient_pad.wav"
    sr = 48000
    n = int(round(total_dur * sr))
    t = np.linspace(0.0, total_dur, n, endpoint=False, dtype=np.float64)
    chords = [
        [65.41, 130.81, 164.81, 196.00, 293.66],  # Cadd9
        [55.00, 110.00, 164.81, 196.00, 246.94],  # Am9
        [87.31, 130.81, 164.81, 196.00, 261.63],  # Fmaj9
        [98.00, 146.83, 196.00, 220.00, 293.66],  # Gsus2
        [65.41, 130.81, 196.00, 246.94, 293.66],  # Cmaj9 resolve
    ]
    seg = total_dur / len(chords)
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    for idx, freqs in enumerate(chords):
        c0 = idx * seg
        c1 = (idx + 1) * seg
        fade = 1.6
        env = np.clip((t - (c0 - fade * 0.5)) / fade, 0.0, 1.0) * np.clip(((c1 + fade * 0.5) - t) / fade, 0.0, 1.0)
        env = env * env * (3.0 - 2.0 * env)
        for j, freq in enumerate(freqs):
            amp = 0.22 / (j + 1.0)
            det = 0.0020 * (1 if j % 2 == 0 else -1)
            lfo = 1.0 + 0.10 * np.sin(2.0 * math.pi * (0.14 + 0.03 * j) * t + j)
            left += env * amp * lfo * np.sin(2.0 * math.pi * freq * (1.0 + det) * t + j * 0.7)
            right += env * amp * lfo * np.sin(2.0 * math.pi * freq * (1.0 - det) * t + j * 1.1)

    master_env = np.clip(t / 1.0, 0.0, 1.0) * np.clip((total_dur - t) / 1.6, 0.0, 1.0)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    gain = 0.034 / peak
    stereo = np.stack(
        [np.clip(left * gain * master_env, -0.95, 0.95), np.clip(right * gain * master_env, -0.95, 0.95)],
        axis=1,
    )
    with wave.open(str(pad_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((stereo * 32767.0).astype(np.int16).tobytes())

    raw_mix = AUDIO_DIR / "raw_mix.wav"
    inputs = ["-i", str(pad_wav)]
    filters = ["[0:a]aresample=48000,aformat=channel_layouts=stereo[bg]"]
    mix_labels = ["[bg]"]
    for i, sc in enumerate(scenes):
        inputs += ["-i", sc["mp3"]]
        delay_ms = int(round(sc["speech_start"] * 1000))
        lbl = f"[v{i + 1}]"
        filters.append(
            f"[{i + 1}:a]aresample=48000,highpass=f=75,aformat=channel_layouts=stereo,adelay={delay_ms}|{delay_ms}{lbl}"
        )
        mix_labels.append(lbl)
    filters.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
        f"apad=whole_dur={total_dur:.6f},atrim=0:{total_dur:.6f}[out]"
    )
    subprocess.check_call(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            *inputs,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[out]",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(raw_mix),
        ]
    )

    # 2-pass linear loudnorm to -14.0 LUFS, TP -1.5 dBFS
    p1 = subprocess.run(
        ["ffmpeg", "-i", str(raw_mix), "-af", "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p1.stderr, re.S)
    if not m:
        raise RuntimeError(f"loudnorm pass 1 failed:\n{p1.stderr[-800:]}")
    stats = json.loads(m.group(0))

    master_wav = AUDIO_DIR / "master_audio.wav"
    ln_filter = (
        f"loudnorm=I=-14:TP=-1.5:LRA=7:linear=true:"
        f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
        f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
        f"offset={stats['target_offset']},apad=whole_dur={total_dur:.6f},atrim=0:{total_dur:.6f}"
    )
    subprocess.check_call(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(raw_mix),
            "-af",
            ln_filter,
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(master_wav),
        ]
    )

    timeline = {
        "fps": FPS,
        "total_frames": total_frames,
        "total_duration": total_dur,
        "master_wav": str(master_wav),
        "scenes": scenes,
    }
    (AUDIO_DIR / "timeline.json").write_text(json.dumps(timeline, indent=2), encoding="utf-8")
    return timeline


def to_data_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def build_stage_html(pdata: dict[str, Any], timeline: dict[str, Any], captures: dict[str, Path]) -> Path:
    """Build 1920x1080 Base-blue & obsidian broadcast stage driven deterministically by window.renderFrame(t)."""
    scenes = timeline["scenes"]
    s1, s2, s3, s4, s5 = scenes
    summary = pdata["live"]["summary"]
    proof = pdata["proof"]
    inv = proof["verified_invariants"]

    total_tokens = int(summary["total_tokens"])
    cl_tvl_m = float(summary["total_live_chainlink_tvl_usd"]) / 1_000_000.0
    cl_feeds = int(summary["live_chainlink_nav_feeds"])
    corp_count = int(summary["corporate_action_tokens"])
    total_txs = int(proof["gas_accounting"]["total_transactions"])

    # Real headline Base Sepolia confirmed proof rows from sepolia_proof.json
    proof_rows = [
        {
            "tag": "POLICY · #65609782",
            "action": "Non-US Attestation (SG) · US Strictly Reverted On-Chain",
            "detail": "tx: 0x1b9efb8860c5bf8a465c089f1d92a9472f76798d0688c00a53bbf27d132c40bb",
            "badge": "US BLOCKED ✓",
            "tone": "bl",
        },
        {
            "tag": "EIP-712 · #65611253",
            "action": "Autonomous Risk-Parity Rebalance (709 bps · $40,000 NAV)",
            "detail": "tx: 0xc55ceb13165a17734d6a528e4561dabde7e4614d978785ad0096bf112ee5e39c",
            "badge": "NAV EXACT ✓",
            "tone": "em",
        },
        {
            "tag": "DIVIDEND · #65611277",
            "action": "Live SANc 1.010571x Dividend Accrual ($1.0000 → $1.0028)",
            "detail": "tx: 0xe6576fbaf39c61911ff33a697a0fd4926b3296b97031baaec5955e13fb15d960",
            "badge": "0 DILUTION ✓",
            "tone": "em",
        },
        {
            "tag": "2:1 SPLIT · #65611329",
            "action": "ANTc 2.0x Split + 0.5x NAV Sync ($40,112.73 → $40,112.73)",
            "detail": "tx: 0xc261afc7559e340c0d6b1f32be0014f3347bdfdd7623cee96202a2b7a970c79b · sync 0x61d6a6...128c9",
            "badge": "0 BPS ERR ✓",
            "tone": "cy",
        },
        {
            "tag": "BREAKER · #65611386",
            "action": "8:1 Jump CircuitBreakerTripped (80000 > 25000 bps) & Reset",
            "detail": "tx: 0xf7b1bea991ac6b90fd68902c8724142cf29e6b8984d55dde827a4c1763510ce6",
            "badge": "HEALTHY ✓",
            "tone": "am",
        },
    ]

    proof_rows_html = "\n".join(
        f"""
        <div class="tx-row" id="txRow{i}">
          <div class="tx-net">{html.escape(r['tag'])}</div>
          <div>
            <div class="tx-act">{html.escape(r['action'])}</div>
            <div class="tx-hash">{html.escape(r['detail'])}</div>
          </div>
          <div class="tx-badge {r['tone']}">{html.escape(r['badge'])}</div>
        </div>
        """
        for i, r in enumerate(proof_rows, 1)
    )

    def split_captions(sc: dict[str, Any], lines: list[str]) -> list[list[Any]]:
        t0, t1 = sc["scene_start"], sc["scene_end"]
        span = t1 - t0
        weights = [max(len(re.sub(r"<[^>]+>", "", ln)), 15) for ln in lines]
        wsum = sum(weights)
        out = []
        acc = t0
        for idx, (ln, w) in enumerate(zip(lines, weights)):
            nxt = t1 if idx == len(lines) - 1 else round(acc + span * (w / wsum), 3)
            out.append([round(acc, 3), nxt, ln])
            acc = nxt
        return out

    captions = (
        split_captions(
            s1,
            [
                'Base B20 tokenized stocks carry live <span class="am">corporate-action multipliers</span> (<span class="rd">SNDKc 8.00x</span>, <span class="em">SANc 1.0106x</span>).',
                'Naive ERC-20 vaults crash on splits — meet <span class="cy">EquiPulse</span>, multiplier-aware autonomous stock finance on <span class="bl">Base</span>.',
            ],
        )
        + split_captions(
            s2,
            [
                f'Harvests all <span class="cy">{total_tokens} Base Mainnet B20 stocks</span> &amp; <span class="em">${cl_tvl_m:.2f}M</span> across {cl_feeds} live Chainlink NAV feeds.',
                'On an 8:1 adjustment, naive vaults lose <span class="rd">-87.50%</span>; <span class="cy">EquiPulse</span> normalizes <span class="em">raw × multiplier / 1e18</span> for <span class="em">0 bps</span> distortion.',
            ],
        )
        + split_captions(
            s3,
            [
                '<span class="cy">ANTc 2-for-1 Split</span>: Naive vault crashes <span class="rd">-12.50%</span> while <span class="em">EquiPulse holds $1.0000</span> with EIP-712 capped rebalance.',
                '<span class="rd">SNDKc-Class 8:1 Jump</span>: circuit breaker latches instantly while proportional <span class="em">withdrawBasket()</span> stays open.',
                '<span class="bl">EquiPulsePolicyRegistry</span> blocks US addresses on-chain &amp; live <span class="cy">Base Sepolia RPC</span> confirms <span class="em">$40,112.73 NAV</span>.',
            ],
        )
        + split_captions(
            s4,
            [
                f'<span class="cy">7 contracts</span> &amp; <span class="em">{total_txs} confirmed Base Sepolia TXs</span>: EIP-712 rebalance (<span class="em">709 bps</span>), SANc dividend, 2:1 split &amp; 8:1 breaker.',
                '<span class="em">33 / 33 Foundry tests PASS</span> (<span class="cy">3,072 fuzz &amp; invariant calls</span>) + <span class="em">12 / 12 Agent tests PASS</span> with Solidity EIP-712 parity.',
            ],
        )
        + split_captions(
            s5,
            [
                '<span class="bl">Base Builder Quest: Stocks Maxxing Season</span> — read-only Mainnet telemetry + Base Sepolia vault. Try it live now.',
            ],
        )
    )

    stage_cfg = {
        "total": timeline["total_duration"],
        "boundaries": [s1["scene_start"], s2["scene_start"], s3["scene_start"], s4["scene_start"], s5["scene_start"]],
        "captions": captions,
        "proofCount": len(proof_rows),
    }

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1920, initial-scale=1.0" />
<title>EquiPulse — 90s Broadcast Demo</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet" />
<style>
  :root {{
    --bg: #050814;
    --card: rgba(11, 18, 36, 0.92);
    --card2: rgba(15, 24, 48, 0.95);
    --border: rgba(59, 130, 246, 0.28);
    --base: #0052ff;
    --blue: #3b82f6;
    --blue-bright: #60a5fa;
    --blue-dim: rgba(0, 82, 255, 0.20);
    --cyan: #38bdf8;
    --cyan-dim: rgba(56, 189, 248, 0.15);
    --emerald: #34d399;
    --emerald-dim: rgba(16, 185, 129, 0.16);
    --amber: #fbbf24;
    --amber-dim: rgba(251, 191, 36, 0.16);
    --red: #fb7185;
    --red-dim: rgba(244, 63, 94, 0.18);
    --text: #f1f5f9;
    --muted: #94a3b8;
    --sans: 'Inter', 'Segoe UI', system-ui, sans-serif;
    --mono: 'JetBrains Mono', 'Cascadia Code', Consolas, monospace;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1920px; height: 1080px; overflow: hidden;
    background: var(--bg); color: var(--text); font-family: var(--sans);
    -webkit-font-smoothing: antialiased;
  }}
  #bg-canvas {{
    position: absolute; inset: 0;
    background:
      radial-gradient(1100px 620px at 14% 8%, rgba(0, 82, 255, 0.26), transparent 62%),
      radial-gradient(920px 540px at 88% 12%, rgba(56, 189, 248, 0.16), transparent 60%),
      radial-gradient(900px 520px at 50% 100%, rgba(16, 185, 129, 0.12), transparent 65%),
      linear-gradient(180deg, #060a18 0%, #040712 100%);
  }}
  #bg-grid {{
    position: absolute; inset: 0;
    background-image:
      linear-gradient(rgba(59, 130, 246, 0.04) 1px, transparent 1px),
      linear-gradient(90deg, rgba(56, 189, 248, 0.035) 1px, transparent 1px);
    background-size: 64px 64px;
  }}

  /* Top Broadcast Bar */
  .top-bar {{
    position: absolute; top: 0; left: 0; right: 0; height: 62px; padding: 0 40px;
    display: flex; align-items: center; justify-content: space-between;
    background: rgba(5, 8, 20, 0.90); border-bottom: 1px solid rgba(59, 130, 246, 0.28); z-index: 40;
  }}
  .brand-lockup {{ display: flex; align-items: center; gap: 12px; }}
  .brand-mark {{
    width: 36px; height: 36px; border-radius: 10px;
    background: linear-gradient(135deg, #0052ff, #2563eb);
    border: 1.5px solid #60a5fa; display: flex; align-items: center; justify-content: center;
    box-shadow: 0 0 20px rgba(0, 82, 255, 0.48);
  }}
  .brand-name {{ font-size: 20px; font-weight: 800; letter-spacing: -0.02em; color: #fff; }}
  .brand-tag {{
    font-family: var(--mono); font-size: 11.5px; font-weight: 700; color: #93c5fd;
    background: var(--blue-dim); border: 1px solid rgba(96, 165, 250, 0.45);
    padding: 3px 11px; border-radius: 999px;
  }}
  .chapter-pills {{ display: flex; align-items: center; gap: 7px; }}
  .ch-pill {{
    font-size: 12.5px; font-weight: 600; padding: 6px 13px; border-radius: 999px;
    color: var(--muted); background: rgba(12, 19, 38, 0.80); border: 1px solid rgba(255,255,255,0.08);
  }}
  .ch-pill.active {{
    color: #ffffff; background: linear-gradient(90deg, #0052ff, #2563eb);
    border-color: #60a5fa; box-shadow: 0 0 18px rgba(0, 82, 255, 0.50); font-weight: 700;
  }}
  .ch-pill.done {{
    color: var(--emerald); border-color: rgba(52,211,153,0.45); background: var(--emerald-dim);
  }}
  .live-badge {{
    display: flex; align-items: center; gap: 8px; font-family: var(--mono); font-size: 12px; font-weight: 700;
    color: var(--emerald); background: var(--emerald-dim); border: 1px solid rgba(52,211,153,0.45);
    padding: 5px 13px; border-radius: 999px;
  }}
  .pulse-dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--emerald); box-shadow: 0 0 10px var(--emerald); }}
  .progress-track {{ position: absolute; left: 0; right: 0; bottom: -1px; height: 3px; background: rgba(255,255,255,0.06); }}
  .progress-fill {{ height: 100%; width: 0%; background: linear-gradient(90deg, #0052ff, #38bdf8, #34d399); }}

  /* Stage */
  .stage {{ position: absolute; top: 62px; left: 0; right: 0; bottom: 82px; padding: 24px 42px 16px 42px; overflow: hidden; }}
  .scene {{ position: absolute; inset: 24px 42px 16px 42px; opacity: 0; pointer-events: none; }}

  /* Browser Mockup */
  .browser-frame {{
    background: #060911; border-radius: 16px; border: 1.5px solid rgba(59, 130, 246, 0.45);
    box-shadow: 0 24px 68px rgba(0,0,0,0.72), 0 0 36px rgba(0, 82, 255, 0.14);
    overflow: hidden; display: flex; flex-direction: column; position: relative;
    align-self: center; width: 100%; aspect-ratio: 1520 / 964; max-height: 100%;
  }}
  .browser-bar {{
    height: 36px; background: #0c1428; border-bottom: 1px solid rgba(255,255,255,0.08);
    padding: 0 14px; display: flex; align-items: center; gap: 10px; flex-shrink: 0;
  }}
  .mac-dots {{ display: flex; gap: 6px; }}
  .mac-dots span {{ width: 10px; height: 10px; border-radius: 50%; }}
  .mac-dots .d1 {{ background: #ef4444; }} .mac-dots .d2 {{ background: #f59e0b; }} .mac-dots .d3 {{ background: #10b981; }}
  .url-pill {{
    flex: 1; background: rgba(5,8,20,0.88); border: 1px solid rgba(255,255,255,0.09); border-radius: 7px;
    padding: 3px 12px; font-family: var(--mono); font-size: 12px; color: #cbd5e1;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .url-tag {{
    font-family: var(--mono); font-size: 11px; font-weight: 700; padding: 3px 10px; border-radius: 6px;
    background: var(--blue-dim); color: #93c5fd; border: 1px solid rgba(96, 165, 250, 0.5); white-space: nowrap;
  }}
  .url-tag.red {{ background: var(--red-dim); color: var(--red); border-color: rgba(251,113,133,0.5); }}
  .url-tag.green {{ background: var(--emerald-dim); color: var(--emerald); border-color: rgba(52,211,153,0.5); }}
  .url-tag.amber {{ background: var(--amber-dim); color: var(--amber); border-color: rgba(251,191,36,0.5); }}
  .browser-viewport {{ position: relative; flex: 1; overflow: hidden; background: #060911; }}
  .browser-viewport img {{
    position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; object-position: top center;
    transform-origin: center top;
  }}
  .browser-footer {{
    height: 36px; flex-shrink: 0; padding: 0 16px;
    display: flex; align-items: center; justify-content: space-between;
    background: #091122; border-top: 1px solid rgba(59, 130, 246, 0.28);
    font-family: var(--mono); font-size: 12.2px; font-weight: 700; color: #93c5fd;
  }}
  .browser-footer.green {{ border-top-color: rgba(52, 211, 153, 0.45); color: var(--emerald); background: rgba(7, 24, 22, 0.96); }}
  .browser-footer.red {{ border-top-color: rgba(251, 113, 133, 0.50); color: var(--red); background: rgba(30, 10, 18, 0.96); }}
  .browser-footer.amber {{ border-top-color: rgba(251, 191, 36, 0.45); color: var(--amber); background: rgba(28, 20, 8, 0.96); }}

  /* Scene 1: Hook & Problem */
  .s1-grid {{ display: grid; grid-template-columns: 650px 1fr; gap: 30px; height: 100%; align-items: stretch; }}
  .s1-left {{ display: flex; flex-direction: column; justify-content: center; gap: 17px; }}
  .eyebrow {{
    display: inline-flex; align-items: center; gap: 8px; align-self: flex-start;
    font-family: var(--mono); font-size: 12px; font-weight: 700; letter-spacing: 0.04em;
    color: var(--cyan); background: var(--cyan-dim); border: 1px solid rgba(56,189,248,0.44);
    padding: 6px 14px; border-radius: 999px;
  }}
  .hero-title {{ font-size: 56px; font-weight: 900; line-height: 1.04; letter-spacing: -0.035em; color: #fff; }}
  .hero-title .grad {{
    background: linear-gradient(90deg, #60a5fa, #38bdf8, #34d399);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
  }}
  .hero-sub {{ font-size: 18.5px; line-height: 1.48; color: #cbd5e1; }}
  .hero-sub code {{
    font-family: var(--mono); font-size: 15.5px; color: #fde68a;
    background: rgba(251, 191, 36, 0.14); padding: 2px 7px; border-radius: 5px;
  }}
  .compare-box {{
    display: grid; grid-template-columns: 1fr 28px 1fr; align-items: center; gap: 10px;
    background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 15px 17px;
  }}
  .cmp h4 {{ font-family: var(--mono); font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 5px; }}
  .cmp.bad h4 {{ color: var(--red); }} .cmp.good h4 {{ color: var(--emerald); }}
  .cmp p {{ font-size: 13.8px; color: #e2e8f0; line-height: 1.38; font-weight: 500; }}
  .cmp-arrow {{ text-align: center; font-size: 22px; font-weight: 800; color: var(--blue-bright); }}
  .kpi-row {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }}
  .kpi-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px 15px; }}
  .kpi-lbl {{ font-family: var(--mono); font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }}
  .kpi-val {{ font-family: var(--mono); font-size: 25px; font-weight: 800; margin-top: 5px; color: var(--cyan); }}
  .kpi-val.em {{ color: var(--emerald); }} .kpi-val.am {{ color: var(--amber); }}
  .kpi-note {{ font-size: 12px; color: #94a3b8; margin-top: 2px; }}
  .ticker-strip {{
    display: flex; align-items: center; justify-content: space-between;
    background: linear-gradient(90deg, rgba(0, 82, 255, 0.22), rgba(56, 189, 248, 0.14), rgba(16, 185, 129, 0.16));
    border: 1px solid rgba(96, 165, 250, 0.45); border-radius: 12px; padding: 12px 18px; font-family: var(--mono);
  }}
  .ticker-lbl {{ font-size: 12px; color: #cbd5e1; font-weight: 600; }}
  .ticker-num {{ font-size: 19px; font-weight: 800; color: var(--emerald); }}

  /* Scene 2: Multiplier Accounting + Inspector */
  .s2-grid {{ display: grid; grid-template-columns: 600px 1fr; gap: 28px; height: 100%; align-items: stretch; }}
  .s2-left {{ display: flex; flex-direction: column; justify-content: space-between; gap: 13px; }}
  .sec-head {{ font-size: 35px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.12; }}
  .sec-head span {{ color: var(--cyan); }}
  .mult-list {{ display: flex; flex-direction: column; gap: 11px; }}
  .mult-card {{
    background: var(--card); border: 1.5px solid rgba(59, 130, 246, 0.22); border-radius: 14px; padding: 14px 16px;
    display: flex; justify-content: space-between; align-items: center; gap: 12px;
  }}
  .mult-card.lit {{ border-color: var(--cyan); background: rgba(15, 29, 58, 0.96); box-shadow: 0 0 22px rgba(56,189,248,0.22); }}
  .mult-card.lit-rd {{ border-color: var(--red); background: rgba(42, 14, 28, 0.94); box-shadow: 0 0 22px rgba(244,63,94,0.24); }}
  .mult-card.lit-em {{ border-color: var(--emerald); background: rgba(10, 34, 30, 0.94); box-shadow: 0 0 22px rgba(16,185,129,0.24); }}
  .mc-title {{ font-size: 16px; font-weight: 700; color: #fff; }}
  .mc-sub {{ font-size: 13px; color: #94a3b8; margin-top: 3px; line-height: 1.35; }}
  .mc-pill {{
    font-family: var(--mono); font-size: 12px; font-weight: 700; padding: 5px 11px; border-radius: 8px;
    white-space: nowrap; background: var(--blue-dim); color: #93c5fd; border: 1px solid rgba(96,165,250,0.4);
  }}
  .mc-pill.rd {{ background: var(--red-dim); color: var(--red); border-color: rgba(251,113,133,0.45); }}
  .mc-pill.em {{ background: var(--emerald-dim); color: var(--emerald); border-color: rgba(52,211,153,0.45); }}
  .mc-pill.am {{ background: var(--amber-dim); color: var(--amber); border-color: rgba(251,191,36,0.45); }}
  .code-box {{
    background: #050a16; border: 1px solid rgba(56,189,248,0.34); border-radius: 13px; padding: 14px 16px;
    font-family: var(--mono); font-size: 12.8px; line-height: 1.60; color: #cbd5e1;
  }}
  .code-box .kw {{ color: #fbbf24; }} .code-box .fn {{ color: #38bdf8; }} .code-box .em {{ color: #34d399; }} .code-box .cm {{ color: #64748b; }}

  /* Scene 3: Agentic Simulator + Live Sepolia RPC Walkthrough */
  .s3-grid {{ display: grid; grid-template-columns: 560px 1fr; gap: 28px; height: 100%; align-items: stretch; }}
  .s3-left {{ display: flex; flex-direction: column; justify-content: space-between; gap: 14px; }}
  .step-card {{
    background: var(--card); border: 1.5px solid rgba(59,130,246,0.22); border-radius: 14px; padding: 16px 18px;
  }}
  .step-card.lit-bl {{ border-color: var(--blue-bright); box-shadow: 0 0 24px rgba(0,82,255,0.30); }}
  .step-card.lit-rd {{ border-color: var(--red); box-shadow: 0 0 24px rgba(244,63,94,0.26); }}
  .step-card.lit-em {{ border-color: var(--emerald); box-shadow: 0 0 24px rgba(16,185,129,0.26); }}
  .step-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; gap: 8px; }}
  .step-name {{ font-size: 16.5px; font-weight: 800; color: #fff; }}
  .step-pill {{ font-family: var(--mono); font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px; background: var(--blue-dim); color: #93c5fd; white-space: nowrap; }}
  .step-pill.rd {{ background: var(--red-dim); color: var(--red); }}
  .step-pill.em {{ background: var(--emerald-dim); color: var(--emerald); }}
  .step-body {{ font-size: 13.8px; line-height: 1.46; color: #cbd5e1; }}
  .step-body code {{ font-family: var(--mono); font-size: 12.2px; color: #fde68a; background: rgba(255,255,255,0.07); padding: 1px 6px; border-radius: 4px; }}

  /* Scene 4: Base Sepolia 35-TX Proofs + Foundry 33/33 Terminal */
  .s4-grid {{ display: grid; grid-template-columns: 920px 1fr; gap: 26px; height: 100%; align-items: stretch; }}
  .s4-left {{ display: flex; flex-direction: column; gap: 13px; }}
  .tx-table {{
    background: var(--card); border: 1.5px solid var(--border); border-radius: 16px; overflow: hidden; flex: 1; display: flex; flex-direction: column;
  }}
  .tx-head {{
    display: grid; grid-template-columns: 185px 1fr 145px; padding: 12px 20px;
    background: rgba(0, 82, 255, 0.18); border-bottom: 1px solid var(--border);
    font-family: var(--mono); font-size: 12px; font-weight: 700; color: #93c5fd; text-transform: uppercase;
  }}
  .tx-row {{
    display: grid; grid-template-columns: 185px 1fr 145px; padding: 13px 20px; align-items: center;
    border-bottom: 1px solid rgba(255,255,255,0.06); flex: 1;
  }}
  .tx-row:last-child {{ border-bottom: none; }}
  .tx-row.active {{ background: linear-gradient(90deg, rgba(0,82,255,0.22), rgba(56,189,248,0.10)); box-shadow: inset 4px 0 0 #38bdf8; }}
  .tx-net {{ font-family: var(--mono); font-size: 12px; font-weight: 700; color: var(--amber); }}
  .tx-act {{ font-size: 14.5px; font-weight: 700; color: #fff; }}
  .tx-hash {{ font-family: var(--mono); font-size: 11.4px; color: #94a3b8; margin-top: 2px; word-break: break-all; }}
  .tx-badge {{
    justify-self: end; font-family: var(--mono); font-size: 11px; font-weight: 700; padding: 5px 11px; border-radius: 999px; white-space: nowrap;
  }}
  .tx-badge.em {{ background: var(--emerald-dim); color: var(--emerald); border: 1px solid rgba(52,211,153,0.45); }}
  .tx-badge.cy {{ background: var(--cyan-dim); color: var(--cyan); border: 1px solid rgba(56,189,248,0.45); }}
  .tx-badge.bl {{ background: var(--blue-dim); color: #93c5fd; border: 1px solid rgba(96,165,250,0.45); }}
  .tx-badge.am {{ background: var(--amber-dim); color: var(--amber); border: 1px solid rgba(251,191,36,0.45); }}

  .term-box {{
    background: #050a14; border: 1.5px solid rgba(52,211,153,0.40); border-radius: 16px;
    display: flex; flex-direction: column; overflow: hidden; box-shadow: 0 20px 55px rgba(0,0,0,0.65);
  }}
  .term-head {{
    height: 38px; padding: 0 16px; background: #0b1324; border-bottom: 1px solid rgba(255,255,255,0.08);
    display: flex; align-items: center; justify-content: space-between; font-family: var(--mono); font-size: 12px; color: var(--muted);
  }}
  .term-body {{ flex: 1; padding: 16px 20px; font-family: var(--mono); font-size: 13.4px; line-height: 1.50; overflow: hidden; display: flex; flex-direction: column; gap: 10px; }}
  #termScroll {{ flex: 1; display: flex; flex-direction: column; justify-content: space-between; }}
  .term-cmd {{ color: var(--cyan); font-weight: 700; flex-shrink: 0; }}
  .t-line {{ color: #d1e2fa; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .t-pass {{ color: var(--emerald); font-weight: 700; }}
  .t-ok {{ color: var(--amber); font-weight: 700; display: inline-block; margin-top: 6px; }}
  .term-foot {{
    padding: 13px 18px; background: rgba(16,185,129,0.12); border-top: 1px solid rgba(52,211,153,0.34);
    display: flex; align-items: center; justify-content: space-between;
  }}
  .pass-big {{ font-family: var(--mono); font-size: 19px; font-weight: 800; color: var(--emerald); }}
  .pass-sub {{ font-size: 12px; color: #a7f3d0; margin-top: 2px; }}

  /* Scene 5: CTA */
  .s5-wrap {{
    height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 22px; text-align: center;
  }}
  .s5-wrap .eyebrow {{ align-self: center; }}
  .cta-logo-row {{ display: flex; align-items: center; gap: 18px; }}
  .cta-icon {{
    width: 68px; height: 68px; border-radius: 18px;
    background: linear-gradient(135deg, #0052ff, #2563eb);
    border: 2px solid #60a5fa; display: flex; align-items: center; justify-content: center;
    box-shadow: 0 0 38px rgba(0, 82, 255, 0.50);
  }}
  .cta-title {{ font-size: 64px; font-weight: 900; letter-spacing: -0.035em; color: #fff; }}
  .cta-sub {{ font-size: 22.5px; color: #cbd5e1; max-width: 1280px; line-height: 1.4; }}
  .cta-chips {{ display: flex; flex-wrap: wrap; gap: 12px; justify-content: center; }}
  .cta-chip {{
    font-family: var(--mono); font-size: 13.5px; font-weight: 700; padding: 8px 17px; border-radius: 999px;
    background: var(--emerald-dim); color: var(--emerald); border: 1px solid rgba(52,211,153,0.45);
  }}
  .cta-chip.bl {{ background: var(--blue-dim); color: #93c5fd; border-color: rgba(96,165,250,0.48); }}
  .cta-chip.am {{ background: var(--amber-dim); color: var(--amber); border-color: rgba(251,191,36,0.45); }}
  .cta-links {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; width: 100%; max-width: 1640px; margin-top: 6px; }}
  .link-card {{
    background: var(--card2); border: 1.5px solid rgba(59,130,246,0.40); border-radius: 16px; padding: 20px 22px; text-align: left;
  }}
  .link-lbl {{ font-family: var(--mono); font-size: 12px; color: var(--amber); font-weight: 700; text-transform: uppercase; margin-bottom: 8px; }}
  .link-url {{ font-family: var(--mono); font-size: 14.8px; color: #fff; font-weight: 700; word-break: break-all; }}
  .cta-compliance {{
    font-family: var(--mono); font-size: 13px; color: #fde68a;
    background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.40);
    padding: 8px 18px; border-radius: 10px;
  }}

  /* Bottom Subtitle Ribbon */
  .sub-bar {{
    position: absolute; left: 0; right: 0; bottom: 0; height: 82px; padding: 0 42px;
    display: flex; align-items: center; justify-content: center;
    background: linear-gradient(180deg, rgba(5,8,20,0.0), rgba(5,8,20,0.96) 35%); z-index: 45;
  }}
  .sub-pill {{
    background: rgba(9, 15, 32, 0.95); border: 1px solid rgba(59,130,246,0.38); border-radius: 12px;
    padding: 11px 26px; font-size: 20px; font-weight: 600; color: #f1f5f9;
    white-space: nowrap; max-width: 1830px; overflow: hidden; text-overflow: ellipsis;
    box-shadow: 0 10px 30px rgba(0,0,0,0.58);
  }}
  .sub-pill .cy {{ color: #38bdf8; font-weight: 700; }}
  .sub-pill .bl {{ color: #60a5fa; font-weight: 700; }}
  .sub-pill .am {{ color: #fbbf24; font-weight: 700; }}
  .sub-pill .em {{ color: #34d399; font-weight: 700; }}
  .sub-pill .rd {{ color: #fb7185; font-weight: 700; }}
</style>
</head>
<body>
  <div id="bg-canvas"></div>
  <div id="bg-grid"></div>

  <!-- Top Broadcast Bar -->
  <div class="top-bar">
    <div class="brand-lockup">
      <div class="brand-mark">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
          <path d="M3 12h4l3-7 4 14 3-7h4" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
      </div>
      <div class="brand-name">EquiPulse</div>
      <div class="brand-tag">Base Stocks Maxxing · Agentic Stock Finance</div>
    </div>
    <div class="chapter-pills">
      <div class="ch-pill active" id="ch1">01 · B20 Problem</div>
      <div class="ch-pill" id="ch2">02 · Multipliers</div>
      <div class="ch-pill" id="ch3">03 · Agent &amp; Stress</div>
      <div class="ch-pill" id="ch4">04 · On-Chain Proofs</div>
      <div class="ch-pill" id="ch5">05 · Live Links</div>
    </div>
    <div class="live-badge"><span class="pulse-dot" id="liveDot"></span>BASE 8453 READ-ONLY · SEPOLIA 84532</div>
    <div class="progress-track"><div class="progress-fill" id="progFill"></div></div>
  </div>

  <div class="stage">
    <!-- SCENE 1: HOOK & PROBLEM (Bright & Sharp at Frame 0!) -->
    <div class="scene" id="scene1" style="opacity:1;">
      <div class="s1-grid">
        <div class="s1-left">
          <div class="eyebrow">● BASE BUILDER QUEST · AGENTIC STOCK FINANCE ($20K USDC)</div>
          <div class="hero-title">EquiPulse<br/><span class="grad">B20 Autonomous Vault</span></div>
          <div class="hero-sub">
            Base Mainnet B20 tokenized stocks carry live corporate-action multipliers
            (<code>SNDKc 8.00x</code>, <code>PMc 1.56x</code>, <code>SANc 1.0106x</code>).
            EquiPulse pairs live Chainlink NAV telemetry with an EIP-712 autonomous risk-parity vault on Base Sepolia.
          </div>
          <div class="compare-box">
            <div class="cmp bad">
              <h4>Naive ERC-20 Vault</h4>
              <p>Prices <code>raw × price</code> → -50% to -87.5% fake NAV crash on splits &amp; silent dividend dilution.</p>
            </div>
            <div class="cmp-arrow">→</div>
            <div class="cmp good">
              <h4>EquiPulse Vault (eqB20)</h4>
              <p>Normalizes <code>raw × mult / 1e18</code> → <strong>0 bps</strong> split distortion &amp; Non-US PolicyRegistry gate.</p>
            </div>
          </div>
          <div class="kpi-row">
            <div class="kpi-card">
              <div class="kpi-lbl">Base B20 Stocks</div>
              <div class="kpi-val">{total_tokens}</div>
              <div class="kpi-note">Live Mainnet catalog</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-lbl">Chainlink NAV TVL</div>
              <div class="kpi-val em">${cl_tvl_m:.2f}M</div>
              <div class="kpi-note">{cl_feeds} on-chain Base feeds</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-lbl">Active Multipliers</div>
              <div class="kpi-val am">{corp_count}</div>
              <div class="kpi-note">Live B20 mult ≠ 1.00x</div>
            </div>
          </div>
          <div class="ticker-strip">
            <span class="ticker-lbl">BASE SEPOLIA 2:1 SPLIT DISTORTION · LIVE VERIFIED</span>
            <span class="ticker-num">0.0000% (0 BPS) ✓</span>
          </div>
        </div>

        <div class="browser-frame">
          <div class="browser-bar">
            <div class="mac-dots"><span class="d1"></span><span class="d2"></span><span class="d3"></span></div>
            <div class="url-pill">{html.escape(LIVE_WEB_URL)}</div>
            <div class="url-tag green">436 B20 STOCKS · $45.90M TVL</div>
          </div>
          <div class="browser-viewport">
            <img id="imgScreener" src="{to_data_uri(captures['web_screener'])}" alt="EquiPulse Live Base Mainnet B20 Screener" />
          </div>
          <div class="browser-footer green">
            <span>✓ Live Base Mainnet 436-Stock B20 Screener &amp; 14 Chainlink NAV Feeds ($45.90M TVL)</span>
            <span>READ-ONLY · $0</span>
          </div>
        </div>
      </div>
    </div>

    <!-- SCENE 2: CORPORATE-ACTION MULTIPLIER INSPECTOR -->
    <div class="scene" id="scene2">
      <div class="s2-grid">
        <div class="s2-left">
          <div>
            <div class="eyebrow" style="margin-bottom:9px;">LIVE BASE MAINNET CORPORATE-ACTION TELEMETRY</div>
            <div class="sec-head">Multiplier-Normalized <span>B20 Vault Math</span></div>
          </div>

          <div class="mult-list">
            <div class="mult-card lit-rd" id="mc1">
              <div>
                <div class="mc-title">SNDKc · 8.000000x Live Base Multiplier</div>
                <div class="mc-sub">Naive ERC-20 vault suffers <strong>-87.50%</strong> mispricing (-$87,500 on $100K); EquiPulse trips &gt;2.5x breaker cleanly.</div>
              </div>
              <div class="mc-pill rd">BREAKER &gt; 2.5x</div>
            </div>

            <div class="mult-card" id="mc2">
              <div>
                <div class="mc-title">PMc 1.5588x · INFYc 1.0216x · SANc 1.010571x</div>
                <div class="mc-sub">Live dividend &amp; adjustment drift across 13 Base Mainnet B20 equities auto-synced with zero shareholder dilution.</div>
              </div>
              <div class="mc-pill am">13 ACTIVE</div>
            </div>

            <div class="mult-card" id="mc3">
              <div>
                <div class="mc-title">EquiPulseNavOracle · Market-Hours Guard</div>
                <div class="mc-sub">Halts stale market-open NAV feeds while tolerating closed weekend sessions + corporateActionOverride for splits.</div>
              </div>
              <div class="mc-pill em">0 BPS SPLIT</div>
            </div>
          </div>

          <div class="code-box">
            <span class="cm">// EquiPulseAgentVault.sol — exact corporate-action invariant</span><br/>
            <span class="kw">uint256</span> effBal = <span class="fn">Math.mulDiv</span>(rawBal, token.<span class="fn">multiplier</span>(), <span class="em">1e18</span>);<br/>
            <span class="kw">uint256</span> posUsd8 = <span class="fn">Math.mulDiv</span>(effBal, navUsd8, <span class="em">1e8</span>);<br/>
            <span class="cm">// 2:1 split: mult 2.0x × nav 0.5x ⇒ posUsd8 unchanged (0 bps)</span>
          </div>
        </div>

        <div class="browser-frame">
          <div class="browser-bar">
            <div class="mac-dots"><span class="d1"></span><span class="d2"></span><span class="d3"></span></div>
            <div class="url-pill">{html.escape(LIVE_WEB_URL)} — Tab 2: Corporate-Action Inspector</div>
            <div class="url-tag amber">SNDKc 8.00x · SANc 1.010571x</div>
          </div>
          <div class="browser-viewport">
            <img id="imgMult" src="{to_data_uri(captures['web_multipliers'])}" alt="EquiPulse Corporate-Action Multiplier Inspector" />
          </div>
          <div class="browser-footer amber">
            <span>Red: Naive ERC-20 Loss (-87.50%) vs Green: EquiPulse (0.00% Distortion)</span>
            <span>13 LIVE EVENTS</span>
          </div>
        </div>
      </div>
    </div>

    <!-- SCENE 3: INTERACTIVE AGENTIC SIMULATOR + LIVE SEPOLIA RPC EXPLORER -->
    <div class="scene" id="scene3">
      <div class="s3-grid">
        <div class="s3-left">
          <div>
            <div class="eyebrow" style="margin-bottom:9px;">LIVE INTERACTIVE TERMINAL · BASE SEPOLIA (84532)</div>
            <div class="sec-head" style="font-size:33px;">EIP-712 Agent, <span>Breaker</span> &amp; Live RPC</div>
          </div>

          <div class="step-card lit-bl" id="s3Card1">
            <div class="step-top"><div class="step-name">1. ANTc 2-for-1 Split + EIP-712 Agent</div><span class="step-pill">0 BPS INVARIANT</span></div>
            <div class="step-body">ANTc doubles multiplier (<code>2.0x</code>) &amp; halves NAV (<code>0.5x</code>). Naive vault crashes to <code>$0.8750</code>; EquiPulse holds <code>$1.0000</code> with deterministic water-filling weights (<code>≤40%</code> cap, <code>≤25%</code> turnover).</div>
          </div>

          <div class="step-card" id="s3Card2">
            <div class="step-top"><div class="step-name">2. SNDKc-Class 8:1 Jump Breaker</div><span class="step-pill rd">80000 &gt; 25000 BPS</span></div>
            <div class="step-body">Extreme <code>8:1</code> multiplier jump latches <code>CircuitBreakerTripped</code>, halting risky deposits/rebalances while keeping pro-rata <code>withdrawBasket()</code> 100% open &amp; blocking US addresses via <code>PolicyRegistry</code>.</div>
          </div>

          <div class="step-card" id="s3Card3">
            <div class="step-top"><div class="step-name">3. Live Base Sepolia RPC Proof Explorer</div><span class="step-pill em">35 CONFIRMED TXS</span></div>
            <div class="step-body">Direct browser <code>eth_call</code> to <code>sepolia.base.org</code> reads live Vault NAV (<code>${inv['final_vault_nav_usd']}</code>), Share Price (<code>${inv['final_share_price_usd']}</code>), <code>Nonce {inv['final_agent_nonce']}</code>, and <code>HEALTHY (OK)</code> status.</div>
          </div>
        </div>

        <div class="browser-frame">
          <div class="browser-bar">
            <div class="mac-dots"><span class="d1"></span><span class="d2"></span><span class="d3"></span></div>
            <div class="url-pill" id="s3Url">{html.escape(LIVE_WEB_URL)} — Tab 3: Agentic Risk-Parity Simulator</div>
            <div class="url-tag" id="s3Tag">ANTc 2:1 SPLIT · 0 BPS</div>
          </div>
          <div class="browser-viewport">
            <img id="imgSim2x" src="{to_data_uri(captures['web_sim_split2x'])}" alt="ANTc 2-for-1 Stock Split Zero-Distortion Proof" />
            <img id="imgSim8x" src="{to_data_uri(captures['web_sim_split8x'])}" alt="SNDKc-Class 8:1 Jump Circuit Breaker" style="opacity:0;" />
            <img id="imgProof" src="{to_data_uri(captures['web_proof'])}" alt="Live Base Sepolia Proof Explorer RPC Readout" style="opacity:0;" />
          </div>
          <div class="browser-footer" id="s3Callout">
            <span id="s3CalloutText">EquiPulse $1.0000 vs Naive $0.8750 · EIP-712 ResearchAttestation Ready</span>
            <span id="s3CalloutBadge">BASE SEPOLIA 84532</span>
          </div>
        </div>
      </div>
    </div>

    <!-- SCENE 4: LIVE BASE SEPOLIA 35-TX PROOFS + FOUNDRY 33/33 & AGENT 12/12 -->
    <div class="scene" id="scene4">
      <div class="s4-grid">
        <div class="s4-left">
          <div>
            <div class="eyebrow" style="margin-bottom:8px;">LIVE BASE SEPOLIA (84532) · 7 CONTRACTS · 35 CONFIRMED BASESCAN TXS</div>
            <div class="sec-head" style="font-size:33px;">Verified On-Chain <span>Basescan Proofs</span></div>
          </div>

          <div class="tx-table">
            <div class="tx-head">
              <div>Stage · Block</div>
              <div>Confirmed Base Sepolia Transaction Proof</div>
              <div style="text-align:right;">Invariant</div>
            </div>
            {proof_rows_html}
          </div>
        </div>

        <div class="term-box">
          <div class="term-head">
            <span>forge test -vv &amp;&amp; npm run test:agent</span>
            <span style="color:var(--emerald); font-weight:700;">0 WARNINGS · 100% PASS</span>
          </div>
          <div class="term-body">
            <div class="term-cmd">$ forge test -vv &amp;&amp; node --test agent/agent.test.mjs</div>
            <div id="termScroll"></div>
          </div>
          <div class="term-foot">
            <div>
              <div class="pass-big">33/33 Foundry · 12/12 Agent</div>
              <div class="pass-sub">3,072 fuzz &amp; invariant calls (525 live dividend mutations)</div>
            </div>
            <div class="tx-badge em">AUDIT-READY ✓</div>
          </div>
        </div>
      </div>
    </div>

    <!-- SCENE 5: CLOSING & COMPLIANCE CALLOUT -->
    <div class="scene" id="scene5">
      <div class="s5-wrap">
        <div class="eyebrow">● BASE BUILDER QUEST: STOCKS MAXXING SEASON · TRACK: AGENTIC STOCK FINANCE</div>
        <div class="cta-logo-row">
          <div class="cta-icon">
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none">
              <path d="M3 12h4l3-7 4 14 3-7h4" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </div>
          <div class="cta-title">EquiPulse</div>
        </div>
        <div class="cta-sub">
          Multiplier-Aware Autonomous Research-to-Portfolio Rebalancing Vault for Base B20 Tokenized Stocks
        </div>
        <div class="cta-chips">
          <div class="cta-chip">✓ 33/33 Foundry (3,072 Fuzz &amp; Invariant Calls)</div>
          <div class="cta-chip bl">✓ 12/12 Agent Tests (EIP-712 Parity)</div>
          <div class="cta-chip">✓ 7 Contracts · 35 Base Sepolia TXs</div>
          <div class="cta-chip am">✓ 0 bps Split Distortion · US Blocked On-Chain</div>
        </div>
        <div class="cta-links">
          <div class="link-card">
            <div class="link-lbl">Live Interactive Terminal</div>
            <div class="link-url">{html.escape(LIVE_WEB_URL)}</div>
          </div>
          <div class="link-card">
            <div class="link-lbl">Open-Source GitHub Repo (MIT)</div>
            <div class="link-url">{html.escape(GITHUB_URL)}</div>
          </div>
          <div class="link-card">
            <div class="link-lbl">Live Base Sepolia Vault (eqB20)</div>
            <div class="link-url">{html.escape(VAULT_SCAN_SHORT)}</div>
          </div>
        </div>
        <div class="cta-compliance">
          NON-US COMPLIANCE MODE: Strictly Read-Only Base Mainnet (8453) Telemetry + Base Sepolia (84532) Testnet Vault Only
        </div>
      </div>
    </div>
  </div>

  <!-- Subtitle Ribbon -->
  <div class="sub-bar">
    <div class="sub-pill" id="subPill">{captions[0][2]}</div>
  </div>

<script>
const CFG = {json.dumps(stage_cfg)};
const TEST_LINES = [
  {{ t: 'pass', s: '[PASS] test_PolicyRegistry_USAlwaysBlocked()' }},
  {{ t: 'pass', s: '[PASS] test_PolicyRegistry_AttestRevokeAndExpiration()' }},
  {{ t: 'pass', s: '[PASS] test_B20_EffectiveBalanceReflectsMultiplier()' }},
  {{ t: 'pass', s: '[PASS] test_Oracle_DeviationGuardAndSplitOverride()' }},
  {{ t: 'pass', s: '[PASS] test_Oracle_StaleFeedRevertsWhenMarketOpen()' }},
  {{ t: 'pass', s: '[PASS] test_Oracle_ClosedMarketAllowsWeekendPrice()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_ZeroDilutionOnSANcDividendMultiplierUpdate()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_ZeroDistortionOnTwoForOneStockSplit()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_USAndUnattestedDepositAndShareTransferRevert()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_ProportionalWithdrawReturnsAllBasketAssets()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_EIP712AgentRebalanceSucceedsAndConservesNav()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_ReplayedNonceExpiredDeadlineAndHighSRevert()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_ConcentrationTurnoverAndSlippageCapsEnforced()' }},
  {{ t: 'pass', s: '[PASS] test_Vault_StaleNavWatchdogAnd8xJumpBreakerOpenWithdraw()' }},
  {{ t: 'pass', s: '[PASS] testFuzz_DividendZeroDilution + SplitZeroDistortion (512 runs)' }},
  {{ t: 'pass', s: '[PASS] testFuzz_RebalanceConservesNav + RoundTripNoFreeMoney (512 runs)' }},
  {{ t: 'pass', s: '[PASS] invariant_USNeverEligible / NavBacked / MultGe1x (2,048 calls)' }},
  {{ t: 'pass', s: '[PASS] agent.test.mjs: 12/12 PASS (436 B20 + SNDKc 8x + EIP-712 parity)' }},
  {{ t: 'ok',   s: 'Foundry: 33 passed; 0 failed (3,072 fuzz/inv) · Agent: 12/12 PASS' }},
];
document.getElementById('termScroll').innerHTML = TEST_LINES.map(l =>
  l.t === 'ok'
    ? `<div class="t-line"><span class="t-ok">${{l.s}}</span></div>`
    : `<div class="t-line"><span class="t-pass">✓</span> ${{l.s}}</div>`
).join('');

function clamp(v, a, b) {{ return Math.max(a, Math.min(b, v)); }}
function smooth(x) {{ const c = clamp(x, 0, 1); return c * c * (3 - 2 * c); }}

window.renderFrame = function(t) {{
  document.getElementById('progFill').style.width = `${{clamp((t / CFG.total) * 100, 0, 100).toFixed(3)}}%`;
  document.getElementById('liveDot').style.opacity = (0.62 + 0.38 * Math.sin(t * 4.5)).toFixed(3);

  const B = CFG.boundaries;
  let sIdx = 0;
  for (let i = B.length - 1; i >= 0; i--) {{
    if (t >= B[i]) {{ sIdx = i; break; }}
  }}
  for (let i = 0; i < 5; i++) {{
    document.getElementById(`ch${{i+1}}`).className = 'ch-pill' + (i === sIdx ? ' active' : (i < sIdx ? ' done' : ''));
    document.getElementById(`scene${{i+1}}`).style.opacity = (i === sIdx) ? '1' : '0';
  }}

  let cap = CFG.captions[CFG.captions.length - 1][2];
  for (const [a, b, h] of CFG.captions) {{
    if (t >= a && t < b) {{ cap = h; break; }}
  }}
  const sub = document.getElementById('subPill');
  if (sub._last !== cap) {{ sub.innerHTML = cap; sub._last = cap; }}

  // Scene 1 subtle Ken Burns zoom on live Base Mainnet B20 screener
  if (sIdx === 0) {{
    const p = clamp(t / Math.max(B[1], 1), 0, 1);
    document.getElementById('imgScreener').style.transform = `scale(${{(1.0 + p * 0.028).toFixed(4)}})`;
  }}

  // Scene 2 subtle Ken Burns + 3-card progressive highlight
  if (sIdx === 1) {{
    const dur = B[2] - B[1];
    const p = clamp((t - B[1]) / Math.max(dur, 1), 0, 1);
    document.getElementById('imgMult').style.transform = `scale(${{(1.0 + p * 0.028).toFixed(4)}})`;
    const active = p < 0.36 ? 1 : (p < 0.70 ? 2 : 3);
    document.getElementById('mc1').className = 'mult-card' + (active === 1 ? ' lit-rd' : '');
    document.getElementById('mc2').className = 'mult-card' + (active === 2 ? ' lit' : '');
    document.getElementById('mc3').className = 'mult-card' + (active === 3 ? ' lit-em' : '');
  }}

  // Scene 3 crossfade: ANTc 2:1 Split -> SNDKc 8:1 Circuit Breaker -> Live Base Sepolia RPC Proof Explorer
  if (sIdx === 2) {{
    const dur = B[3] - B[2];
    const lt = t - B[2];
    const p1End = dur * 0.42;
    const p2End = dur * 0.72;
    const i2x = document.getElementById('imgSim2x');
    const i8x = document.getElementById('imgSim8x');
    const iPr = document.getElementById('imgProof');
    const tag = document.getElementById('s3Tag');
    const url = document.getElementById('s3Url');
    const call = document.getElementById('s3Callout');
    const callTxt = document.getElementById('s3CalloutText');
    const callBdg = document.getElementById('s3CalloutBadge');
    const c1 = document.getElementById('s3Card1');
    const c2 = document.getElementById('s3Card2');
    const c3 = document.getElementById('s3Card3');

    if (lt < p1End) {{
      const p = clamp(lt / p1End, 0, 1);
      i2x.style.opacity = '1'; i2x.style.transform = `scale(${{(1.0 + p * 0.026).toFixed(4)}})`;
      i8x.style.opacity = '0'; iPr.style.opacity = '0';
      c1.className = 'step-card lit-bl'; c2.className = 'step-card'; c3.className = 'step-card';
      url.textContent = '{LIVE_WEB_URL} — Tab 3: Agentic Risk-Parity Simulator';
      tag.className = 'url-tag'; tag.textContent = 'ANTc 2:1 SPLIT · 0 BPS';
      call.className = 'browser-footer';
      callTxt.textContent = 'EquiPulse $1.0000 vs Naive $0.8750 · EIP-712 ResearchAttestation Ready';
      callBdg.textContent = '0 BPS DISTORTION';
    }} else if (lt < p2End) {{
      const f = smooth((lt - p1End) / 0.45);
      const p = clamp((lt - p1End) / (p2End - p1End), 0, 1);
      i2x.style.opacity = (1 - f).toFixed(3);
      i8x.style.opacity = f.toFixed(3); i8x.style.transform = `scale(${{(1.0 + p * 0.026).toFixed(4)}})`;
      iPr.style.opacity = '0';
      c1.className = 'step-card'; c2.className = 'step-card lit-rd'; c3.className = 'step-card';
      url.textContent = '{LIVE_WEB_URL} — Tab 3: SNDKc-Class 8:1 Jump Breaker';
      tag.className = 'url-tag red'; tag.textContent = 'CIRCUIT BREAKER TRIPPED';
      call.className = 'browser-footer red';
      callTxt.textContent = 'CircuitBreakerTripped(MULTIPLIER_JUMP, 80000 bps) · withdrawBasket() OPEN';
      callBdg.textContent = 'BREAKER ACTIVE';
    }} else {{
      const f = smooth((lt - p2End) / 0.45);
      const p = clamp((lt - p2End) / Math.max(dur - p2End, 1), 0, 1);
      i2x.style.opacity = '0';
      i8x.style.opacity = (1 - f).toFixed(3);
      iPr.style.opacity = f.toFixed(3); iPr.style.transform = `scale(${{(1.0 + p * 0.026).toFixed(4)}})`;
      c1.className = 'step-card'; c2.className = 'step-card'; c3.className = 'step-card lit-em';
      url.textContent = '{LIVE_WEB_URL} — Tab 4: Live Base Sepolia Proof Explorer';
      tag.className = 'url-tag green'; tag.textContent = 'LIVE BASE SEPOLIA RPC';
      call.className = 'browser-footer green';
      callTxt.textContent = 'Live eth_call: NAV $40,112.73 · Share $1.002818 · Nonce 1 · HEALTHY (OK)';
      callBdg.textContent = '35 CONFIRMED TXS';
    }}
  }}

  // Scene 4 row highlight + terminal progressive reveal
  if (sIdx === 3) {{
    const dur = B[4] - B[3];
    const lt = clamp((t - B[3]) / Math.max(dur, 1), 0, 0.999);
    const activeRow = Math.min(CFG.proofCount, Math.floor(lt * CFG.proofCount) + 1);
    for (let i = 1; i <= CFG.proofCount; i++) {{
      const el = document.getElementById(`txRow${{i}}`);
      if (el) el.className = 'tx-row' + (i === activeRow ? ' active' : '');
    }}
    const nodes = document.getElementById('termScroll').children;
    const vis = Math.min(nodes.length, Math.max(6, Math.floor(6 + lt * (nodes.length - 5))));
    for (let i = 0; i < nodes.length; i++) {{
      nodes[i].style.opacity = i < vis ? '1' : '0.24';
    }}
  }}
}};
</script>
</body>
</html>
"""
    stage_path = BUILD_DIR / "stage.html"
    stage_path.write_text(html_doc, encoding="utf-8")
    return stage_path


async def render_stage_to_mp4(stage_path: Path, timeline: dict[str, Any], preview_only: bool = False) -> None:
    """Render stage.html frames via pure-Python CDP into FFmpeg H.264/AAC MP4."""
    total_frames = int(timeline["total_frames"])
    total_dur = float(timeline["total_duration"])
    master_wav = timeline["master_wav"]
    stage_url = stage_path.resolve().as_uri()
    scenes = timeline["scenes"]
    s1, s2, s3, s4, s5 = scenes

    async with CDPBrowser(1920, 1080) as br:
        await br.set_viewport(1920, 1080, 1.0)
        await br.navigate(stage_url, wait_sec=1.2)
        await br.eval_js("document.fonts.ready", await_promise=True)

        if preview_only:
            QA_DIR.mkdir(parents=True, exist_ok=True)
            sample_times = [
                0.0,
                s1["scene_start"] + (s1["scene_end"] - s1["scene_start"]) * 0.65,
                s2["scene_start"] + (s2["scene_end"] - s2["scene_start"]) * 0.25,
                s2["scene_start"] + (s2["scene_end"] - s2["scene_start"]) * 0.80,
                s3["scene_start"] + (s3["scene_end"] - s3["scene_start"]) * 0.20,
                s3["scene_start"] + (s3["scene_end"] - s3["scene_start"]) * 0.56,
                s3["scene_start"] + (s3["scene_end"] - s3["scene_start"]) * 0.86,
                s4["scene_start"] + (s4["scene_end"] - s4["scene_start"]) * 0.55,
                s5["scene_start"] + (s5["scene_end"] - s5["scene_start"]) * 0.50,
            ]
            from PIL import Image

            thumbs: list[Path] = []
            for idx, sec in enumerate(sample_times, 1):
                await br.eval_js(f"window.renderFrame({sec:.3f})")
                p = QA_DIR / f"preview_{idx}.png"
                p.write_bytes(await br.screenshot_bytes("png"))
                thumbs.append(p)
            sheet = Image.new("RGB", (640 * 3, 360 * 3), (5, 8, 20))
            for i, tp in enumerate(thumbs):
                im = Image.open(tp).convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
                sheet.paste(im, ((i % 3) * 640, (i // 3) * 360))
                im.close()
            sheet.save(QA_DIR / "preview_sheet.jpg", quality=92)
            print(f"[preview] Wrote 9 preview PNGs + preview_sheet.jpg to {QA_DIR}", flush=True)
            return

        DEMO_DIR.mkdir(parents=True, exist_ok=True)
        ff_cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "warning",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-framerate",
            str(FPS),
            "-i",
            "pipe:0",
            "-i",
            master_wav,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-level",
            "4.1",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
            "-r",
            str(FPS),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-shortest",
            str(OUT_MP4),
        ]
        ff = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE)
        assert ff.stdin is not None
        t0 = time.time()
        try:
            for f in range(total_frames):
                sec = f / FPS
                await br.eval_js(f"window.renderFrame({sec:.6f})")
                frame_bytes = await br.screenshot_bytes("jpeg", quality=92)
                ff.stdin.write(frame_bytes)
                if f % 300 == 0 or f == total_frames - 1:
                    el = time.time() - t0
                    pct = (f + 1) / total_frames * 100.0
                    print(f"  [render] frame {f + 1}/{total_frames} ({pct:.1f}%) in {el:.1f}s", flush=True)
        finally:
            ff.stdin.close()
        rc = ff.wait()
        if rc != 0:
            raise RuntimeError(f"FFmpeg exited with code {rc}")
        print(f"[render] COMPLETE: {OUT_MP4} ({OUT_MP4.stat().st_size / (1024 * 1024):.2f} MiB)", flush=True)


def run_qa(timeline: dict[str, Any]) -> dict[str, Any]:
    """Run Gate 3 QA: ffprobe sync, ebur128 loudness, filesize < 40 MB, true Frame 0, and 3x3 contact sheet."""
    QA_DIR.mkdir(parents=True, exist_ok=True)
    probe = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(OUT_MP4)],
            text=True,
        )
    )
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    v_dur = float(v_stream.get("duration") or probe["format"]["duration"])
    a_dur = float(a_stream.get("duration") or probe["format"]["duration"])
    sync_diff = abs(v_dur - a_dur)
    size_mb = OUT_MP4.stat().st_size / (1024 * 1024)

    eb = subprocess.run(
        ["ffmpeg", "-i", str(OUT_MP4), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    i_match = re.findall(r"I:\s*(-?\d+\.\d+)\s*LUFS", eb.stderr)
    tp_match = re.findall(r"Peak:\s*(-?\d+\.\d+)\s*dBFS", eb.stderr)
    lufs = float(i_match[-1]) if i_match else float("nan")
    peak_dbfs = float(tp_match[-1]) if tp_match else float("nan")

    # True encoded Frame 0
    frame0_path = QA_DIR / "frame0_real_encoded.jpg"
    subprocess.check_call(
        ["ffmpeg", "-y", "-v", "error", "-i", str(OUT_MP4), "-frames:v", "1", "-q:v", "2", str(frame0_path)]
    )

    # 3x3 Contact Sheet covering all 5 chapters + all 3 interactive states in Scene 3
    cs_path = QA_DIR / "contact_sheet.jpg"
    scenes = timeline["scenes"]
    s1, s2, s3, s4, s5 = scenes
    sample_times = [
        0.04,
        s1["scene_start"] + (s1["scene_end"] - s1["scene_start"]) * 0.70,
        s2["scene_start"] + (s2["scene_end"] - s2["scene_start"]) * 0.30,
        s2["scene_start"] + (s2["scene_end"] - s2["scene_start"]) * 0.80,
        s3["scene_start"] + (s3["scene_end"] - s3["scene_start"]) * 0.20,  # ANTc 2:1 Split
        s3["scene_start"] + (s3["scene_end"] - s3["scene_start"]) * 0.56,  # SNDKc 8:1 Breaker
        s3["scene_start"] + (s3["scene_end"] - s3["scene_start"]) * 0.86,  # Live Sepolia RPC
        s4["scene_start"] + (s4["scene_end"] - s4["scene_start"]) * 0.55,  # 35 TXs + 33/33 Foundry
        s5["scene_start"] + (s5["scene_end"] - s5["scene_start"]) * 0.50,  # Closing CTA
    ]
    thumbs: list[Path] = []
    for idx, ts in enumerate(sample_times, 1):
        ts_clamped = max(0.0, min(v_dur - 0.1, ts))
        tp = QA_DIR / f"_cs_{idx}.jpg"
        subprocess.check_call(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{ts_clamped:.3f}",
                "-i",
                str(OUT_MP4),
                "-frames:v",
                "1",
                "-vf",
                "scale=640:360",
                "-q:v",
                "2",
                str(tp),
            ]
        )
        thumbs.append(tp)

    from PIL import Image

    sheet = Image.new("RGB", (640 * 3, 360 * 3), (5, 8, 20))
    for i, tp in enumerate(thumbs):
        im = Image.open(tp)
        sheet.paste(im, ((i % 3) * 640, (i // 3) * 360))
        im.close()
        tp.unlink(missing_ok=True)
    sheet.save(cs_path, quality=92)

    qa = {
        "mp4": str(OUT_MP4),
        "size_mib": round(size_mb, 2),
        "size_bytes": OUT_MP4.stat().st_size,
        "width": int(v_stream["width"]),
        "height": int(v_stream["height"]),
        "fps": v_stream.get("r_frame_rate"),
        "v_codec": v_stream.get("codec_name"),
        "a_codec": a_stream.get("codec_name"),
        "sample_rate": int(a_stream.get("sample_rate", 0)),
        "video_dur": round(v_dur, 4),
        "audio_dur": round(a_dur, 4),
        "sync_diff": round(sync_diff, 4),
        "lufs": lufs,
        "peak_dbfs": peak_dbfs,
        "frame0": str(frame0_path),
        "contact_sheet": str(cs_path),
        "pass": (
            int(v_stream["width"]) == 1920
            and int(v_stream["height"]) == 1080
            and 75.0 <= v_dur <= 95.0
            and sync_diff <= 0.05
            and (-14.5 <= lufs <= -13.5)
            and (peak_dbfs <= -1.0)
            and size_mb < 40.0
        ),
    }
    (QA_DIR / "qa_report.json").write_text(json.dumps(qa, indent=2), encoding="utf-8")
    print("[qa] REPORT:", json.dumps(qa, indent=2), flush=True)
    if not qa["pass"]:
        raise RuntimeError(f"Gate 3 QA FAILED: {qa}")
    return qa


async def main() -> None:
    parser = argparse.ArgumentParser(description="Build EquiPulse 90s broadcast demo MP4.")
    parser.add_argument("--preview", action="store_true", help="Capture + TTS + 9 preview PNGs only.")
    parser.add_argument("--skip-asr", action="store_true", help="Skip faster-whisper ASR audit.")
    parser.add_argument("--reuse-assets", action="store_true", help="Reuse existing captures & audio for fast stage rebuild.")
    args = parser.parse_args()

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    pdata = load_project_data()

    cap_files = {
        "web_screener": CAP_DIR / "web_screener.png",
        "web_multipliers": CAP_DIR / "web_multipliers.png",
        "web_sim_split2x": CAP_DIR / "web_sim_split2x.png",
        "web_sim_split8x": CAP_DIR / "web_sim_split8x.png",
        "web_proof": CAP_DIR / "web_proof.png",
    }
    if args.reuse_assets and all(p.exists() for p in cap_files.values()):
        print("[capture] Reusing existing captures.", flush=True)
        captures = cap_files
    else:
        captures = await capture_live_webapp()

    tl_path = AUDIO_DIR / "timeline.json"
    if args.reuse_assets and tl_path.exists() and (AUDIO_DIR / "master_audio.wav").exists():
        print("[audio] Reusing existing timeline & master_audio.wav.", flush=True)
        timeline = json.loads(tl_path.read_text(encoding="utf-8"))
    else:
        beats = build_narration_beats()
        timeline = await synthesize_voice(beats, run_asr=not args.skip_asr)

    stage_path = build_stage_html(pdata, timeline, captures)
    await render_stage_to_mp4(stage_path, timeline, preview_only=args.preview)
    if not args.preview:
        run_qa(timeline)


if __name__ == "__main__":
    asyncio.run(main())
