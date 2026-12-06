"""Async Telegram alert notifier and background scanner for Kripto Trend Radarı."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import html
import os
import time
from typing import Any

import aiohttp

from analyzer import analyze_symbol
from exchanges import EXCHANGE_LABELS, TIMEFRAME_CONFIG, fetch_market_snapshot

MAX_COOLDOWN_ENTRIES = 500
MAX_ALERTS_PER_CYCLE = 4


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "evet", "on")


def _fmt_price(val: float) -> str:
    num = float(val)
    if num >= 1000:
        return f"{num:,.2f}"
    if num >= 10:
        return f"{num:,.4f}"
    if num >= 0.1:
        return f"{num:,.5f}"
    return f"{num:,.7f}"


def _fmt_ts(ts_ms: int) -> str:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone()
    return dt.strftime("%d.%m %H:%M")


def format_telegram_alert(
    item: dict[str, Any], app_public_url: str = ""
) -> tuple[str, dict[str, Any]]:
    """Format a trend & A->B guide alert as Telegram HTML + inline link buttons."""
    symbol = html.escape(str(item.get("symbol", "")))
    tf = html.escape(str(item.get("timeframe", "15m")))
    htf_lbl = html.escape(str(item.get("htf_label", "1H")))
    htf_status = html.escape(str(item.get("htf_status", "")))
    verdict = html.escape(str(item.get("verdict", "")))
    structure = html.escape(str(item.get("structure_label", "")))
    stage = html.escape(str(item.get("stage_label", "")))
    direction = item.get("direction", "UP")
    icon = "🟢" if direction == "UP" else "🔴"

    g = item.get("guide") or {}
    pa = g.get("point_a") or {}
    pb = g.get("point_b") or {}

    lines = [
        f"{icon} <b>{verdict} — {symbol} ({tf})</b>",
        f"Skor: <b>{item.get('score', 0)}/100</b> | Yapı: <b>{structure}</b> | {htf_lbl}: <b>{htf_status}</b>",
        (
            f"Fiyat: <code>{_fmt_price(item.get('price', 0.0))}</code> | "
            f"ADX: <b>{item.get('adx', 0.0)}</b> | RSI: <b>{item.get('rsi', 0.0)}</b>"
        ),
        f"Aşama: {stage}",
    ]

    if g:
        draw_dir = html.escape(str(g.get("draw_direction", "")))
        a_time = _fmt_ts(int(pa.get("time", 0))) if pa.get("time") else "—"
        b_time = _fmt_ts(int(pb.get("time", 0))) if pb.get("time") else "—"
        lines.extend(
            [
                "",
                f"🧭 <b>Çekim Rehberi ({html.escape(str(g.get('status_label', '')))}):</b>",
                f"Yön: <b>{draw_dir}</b>",
                f"A Fitili: <code>{_fmt_price(pa.get('price', 0.0))}</code> ({a_time})",
                f"B Fitili: <code>{_fmt_price(pb.get('price', 0.0))}</code> ({b_time}) · Dalga %{g.get('leg_pct', 0.0)}",
                f"🛑 SL: <code>{_fmt_price(g.get('sl_price', 0.0))}</code> (-%{g.get('sl_pct', 0.0)})",
                f"🎯 TP1: <code>{_fmt_price(g.get('tp1_price', 0.0))}</code> (+%{g.get('tp1_pct', 0.0)} · 1:{g.get('rr1', 0.0)}R)",
                f"🚀 TP2: <code>{_fmt_price(g.get('tp2_price', 0.0))}</code> (+%{g.get('tp2_pct', 0.0)} · 1:{g.get('rr2', 0.0)}R)",
            ]
        )

    buttons: list[list[dict[str, str]]] = [[]]
    if item.get("chart_url"):
        buttons[0].append({"text": f"📊 GoCharting {tf}", "url": str(item["chart_url"])})
    if item.get("tradingview_url"):
        buttons[0].append({"text": f"📈 TradingView {tf}", "url": str(item["tradingview_url"])})
    if not buttons[0]:
        buttons.pop()

    clean_app_url = app_public_url.strip()
    if clean_app_url:
        buttons.append([{"text": "🌐 Web Panelini Aç", "url": clean_app_url}])

    reply_markup = {"inline_keyboard": buttons} if buttons else {}
    return "\n".join(lines), reply_markup


class TelegramNotifier:
    """Periodic background market scanner that pushes qualifying trend alerts to Telegram."""

    def __init__(self) -> None:
        self.bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        raw_chats = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self.chat_ids = [c.strip() for c in raw_chats.split(",") if c.strip()]

        exchange = os.environ.get("TG_EXCHANGE", "bybit_futures").strip()
        self.exchange = exchange if exchange in EXCHANGE_LABELS else "bybit_futures"

        raw_tfs = os.environ.get("TG_TIMEFRAMES", "15m").strip()
        parsed_tfs = [t.strip() for t in raw_tfs.split(",") if t.strip() in TIMEFRAME_CONFIG]
        self.timeframes = parsed_tfs or ["15m"]

        self.min_volume = max(500_000.0, float(os.environ.get("TG_MIN_VOLUME", "20000000")))
        self.limit = max(10, min(100, int(os.environ.get("TG_LIMIT", "60"))))
        self.min_score = max(50, min(100, int(os.environ.get("TG_MIN_SCORE", "82"))))
        self.require_htf = _env_bool("TG_REQUIRE_HTF", True)
        self.only_ready = _env_bool("TG_ONLY_READY", True)
        self.scan_interval = max(60, int(os.environ.get("TG_SCAN_INTERVAL", "180")))
        self.cooldown_sec = max(60, int(os.environ.get("TG_COOLDOWN_MINUTES", "90")) * 60)
        self.app_public_url = os.environ.get("APP_PUBLIC_URL", "").strip()

        self._cooldowns: dict[tuple[str, str, str], float] = {}
        self.sent_count = 0
        self.last_scan_ts: int | None = None
        self.last_error: str | None = None
        self.running = False

    @property
    def enabled(self) -> bool:
        return bool(self.bot_token and self.chat_ids)

    def should_notify(self, item: dict[str, Any], now_ts: float | None = None) -> bool:
        if not item.get("is_clear_trend") or item.get("is_spike_trap"):
            return False
        if int(item.get("score", 0)) < self.min_score:
            return False
        if self.require_htf and item.get("htf_status") != "UYUMLU":
            return False
        guide = item.get("guide") or {}
        if self.only_ready and guide.get("status") != "ready":
            return False

        now = time.time() if now_ts is None else now_ts
        key = (
            str(item.get("symbol", "")),
            str(item.get("timeframe", "15m")),
            str(item.get("direction", "")),
        )
        last_sent = self._cooldowns.get(key)
        if last_sent is not None and (now - last_sent) < self.cooldown_sec:
            return False
        return True

    def mark_notified(self, item: dict[str, Any], now_ts: float | None = None) -> None:
        now = time.time() if now_ts is None else now_ts
        key = (
            str(item.get("symbol", "")),
            str(item.get("timeframe", "15m")),
            str(item.get("direction", "")),
        )
        if key not in self._cooldowns and len(self._cooldowns) >= MAX_COOLDOWN_ENTRIES:
            oldest = min(self._cooldowns, key=lambda k: self._cooldowns[k])
            self._cooldowns.pop(oldest, None)
        self._cooldowns[key] = now

    async def send_message(
        self,
        session: aiohttp.ClientSession,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        if not self.enabled:
            return False
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        ok_any = False
        for chat_id in self.chat_ids:
            payload: dict[str, Any] = {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            if reply_markup:
                payload["reply_markup"] = reply_markup
            async with session.post(url, json=payload) as resp:
                if resp.status == 200:
                    ok_any = True
                else:
                    body = await resp.text()
                    raise RuntimeError(f"Telegram HTTP {resp.status}: {body[:200]}")
        return ok_any

    async def send_startup_ping(self) -> bool:
        if not self.enabled:
            return False
        timeout = aiohttp.ClientTimeout(total=10)
        msg = (
            "🤖 <b>Kripto Trend Radarı Başlatıldı (7/24 Bulut)</b>\n"
            f"Borsa: <b>{html.escape(EXCHANGE_LABELS[self.exchange])}</b>\n"
            f"Zaman Dilimleri: <b>{', '.join(self.timeframes)}</b>\n"
            f"Min Skor: <b>{self.min_score}/100</b> | Tarama Aralığı: <b>{self.scan_interval} sn</b>"
        )
        markup = (
            {"inline_keyboard": [[{"text": "🌐 Web Panelini Aç", "url": self.app_public_url}]]}
            if self.app_public_url
            else None
        )
        async with aiohttp.ClientSession(timeout=timeout) as session:
            return await self.send_message(session, msg, reply_markup=markup)

    async def send_test_message(self) -> tuple[bool, str]:
        if not self.enabled:
            return False, "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID ayarlı değil."
        timeout = aiohttp.ClientTimeout(total=10)
        msg = "✅ <b>Kripto Trend Radarı Telegram Bağlantısı Çalışıyor!</b>"
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                await self.send_message(session, msg)
            return True, "Test mesajı gönderildi."
        except Exception as exc:
            self.last_error = str(exc)
            return False, str(exc)

    async def scan_once(self) -> int:
        if not self.enabled:
            return 0

        qualifying: list[dict[str, Any]] = []
        now = time.time()

        for tf in self.timeframes:
            snapshots = await fetch_market_snapshot(
                exchange=self.exchange,
                min_volume=self.min_volume,
                limit=self.limit,
                timeframe=tf,
            )
            for snap in snapshots:
                try:
                    analyzed = analyze_symbol(
                        symbol=snap["meta"]["symbol"],
                        candles_15m=snap["candles_primary"],
                        candles_1h=snap["candles_htf"],
                        ticker_meta=snap["meta"],
                        exchange=self.exchange,
                        chart_url=snap["chart_url"],
                        tradingview_url=snap["tradingview_url"],
                        timeframe=tf,
                        htf_label=snap["htf_label"],
                    )
                    if self.should_notify(analyzed, now_ts=now):
                        qualifying.append(analyzed)
                except Exception:
                    continue

        qualifying.sort(key=lambda x: (x["score"], x["volume_24h"]), reverse=True)
        to_send = qualifying[:MAX_ALERTS_PER_CYCLE]

        sent_this_cycle = 0
        if to_send:
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                for item in to_send:
                    text, markup = format_telegram_alert(item, self.app_public_url)
                    if await self.send_message(session, text, reply_markup=markup):
                        self.mark_notified(item, now_ts=now)
                        self.sent_count += 1
                        sent_this_cycle += 1

        self.last_scan_ts = int(time.time())
        self.last_error = None
        return sent_this_cycle

    async def run_forever(self) -> None:
        self.running = True
        try:
            try:
                await self.send_startup_ping()
            except Exception as exc:
                self.last_error = str(exc)

            while True:
                try:
                    await self.scan_once()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.last_error = str(exc)
                await asyncio.sleep(self.scan_interval)
        except asyncio.CancelledError:
            pass
        finally:
            self.running = False

    def status_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "running": self.running,
            "exchange": self.exchange,
            "timeframes": self.timeframes,
            "min_score": self.min_score,
            "require_htf": self.require_htf,
            "only_ready": self.only_ready,
            "scan_interval": self.scan_interval,
            "cooldown_minutes": self.cooldown_sec // 60,
            "sent_count": self.sent_count,
            "last_scan_ts": self.last_scan_ts,
            "last_error": self.last_error,
        }
