"""Web server for Kripto Trend Radarı (local + Render cloud hosting)."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hmac
import os
import time
from pathlib import Path
from typing import Any

from aiohttp import web

from analyzer import analyze_symbol
from exchanges import EXCHANGE_LABELS, TIMEFRAME_CONFIG, fetch_market_snapshot
from telegram_notifier import TelegramNotifier

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

MAX_CACHE_ENTRIES = 12
_SCAN_CACHE: dict[tuple[str, str, float, int], tuple[float, dict[str, Any]]] = {}


def resolve_bind_address(host_arg: str | None, port_arg: int | None) -> tuple[str, int]:
    """Resolve host/port using Render's PORT env var when present, else local defaults."""
    env_port = os.environ.get("PORT", "").strip()
    default_host = "0.0.0.0" if env_port else "127.0.0.1"
    default_port = int(env_port) if env_port else 8765
    return (
        host_arg if host_arg is not None else default_host,
        port_arg if port_arg is not None else default_port,
    )


async def handle_index(_: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC_DIR / "index.html")


async def handle_health(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "timestamp": int(time.time())})


async def handle_scan(request: web.Request) -> web.Response:
    exchange = request.query.get("exchange", "bybit_futures")
    if exchange not in EXCHANGE_LABELS:
        return web.json_response(
            {"error": f"Geçersiz borsa: {exchange}"}, status=400
        )

    timeframe = request.query.get("timeframe", "15m")
    if timeframe not in TIMEFRAME_CONFIG:
        return web.json_response(
            {"error": f"Geçersiz zaman dilimi: {timeframe}"}, status=400
        )
    tf_cfg = TIMEFRAME_CONFIG[timeframe]

    try:
        min_volume = float(request.query.get("min_volume", "20000000"))
    except ValueError:
        min_volume = 20_000_000.0
    min_volume = max(500_000.0, min_volume)

    try:
        limit = int(request.query.get("limit", "60"))
    except ValueError:
        limit = 60
    limit = max(10, min(100, limit))

    force = request.query.get("force", "0") == "1"
    cache_key = (exchange, timeframe, min_volume, limit)
    now = time.monotonic()

    if not force and cache_key in _SCAN_CACHE:
        cached_at, payload = _SCAN_CACHE[cache_key]
        if now - cached_at < tf_cfg["cache_ttl"]:
            return web.json_response({**payload, "cached": True})

    t0 = time.perf_counter()
    try:
        snapshots = await fetch_market_snapshot(
            exchange=exchange,
            min_volume=min_volume,
            limit=limit,
            timeframe=timeframe,
        )
    except Exception as exc:
        return web.json_response(
            {"error": f"Piyasa verisi alınamadı: {exc}"}, status=502
        )

    items: list[dict[str, Any]] = []
    for snap in snapshots:
        try:
            analyzed = analyze_symbol(
                symbol=snap["meta"]["symbol"],
                candles_15m=snap["candles_primary"],
                candles_1h=snap["candles_htf"],
                ticker_meta=snap["meta"],
                exchange=exchange,
                chart_url=snap["chart_url"],
                tradingview_url=snap["tradingview_url"],
                timeframe=timeframe,
                htf_label=snap["htf_label"],
            )
            items.append(analyzed)
        except Exception:
            continue

    items.sort(
        key=lambda x: (
            1 if x["is_clear_trend"] else 0,
            0 if x["is_spike_trap"] else 1,
            x["score"],
            x["volume_24h"],
        ),
        reverse=True,
    )

    clear_up = sum(1 for x in items if x["is_clear_trend"] and x["direction"] == "UP")
    clear_down = sum(1 for x in items if x["is_clear_trend"] and x["direction"] == "DOWN")
    spike_traps = sum(1 for x in items if x["is_spike_trap"])
    developing = sum(
        1
        for x in items
        if not x["is_clear_trend"] and not x["is_spike_trap"] and x["score"] >= 55
    )
    choppy = len(items) - clear_up - clear_down - spike_traps - developing

    duration_sec = round(time.perf_counter() - t0, 2)
    payload = {
        "items": items,
        "summary": {
            "exchange": exchange,
            "exchange_label": EXCHANGE_LABELS[exchange],
            "timeframe": timeframe,
            "htf_label": tf_cfg["htf_label"],
            "scanned": len(items),
            "clear_up": clear_up,
            "clear_down": clear_down,
            "developing": developing,
            "spike_traps": spike_traps,
            "choppy": max(0, choppy),
            "duration_sec": duration_sec,
            "timestamp": int(time.time()),
        },
        "cached": False,
    }
    if cache_key not in _SCAN_CACHE and len(_SCAN_CACHE) >= MAX_CACHE_ENTRIES:
        oldest_key = min(_SCAN_CACHE, key=lambda k: _SCAN_CACHE[k][0])
        _SCAN_CACHE.pop(oldest_key, None)
    _SCAN_CACHE[cache_key] = (now, payload)
    return web.json_response(payload)


@web.middleware
async def basic_auth_middleware(
    request: web.Request, handler: Any
) -> web.StreamResponse:
    expected = os.environ.get("ACCESS_PASSWORD", "").strip()
    if not expected or request.path in ("/health", "/api/health"):
        return await handler(request)

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            if ":" in decoded:
                _, _, provided_pwd = decoded.partition(":")
                if hmac.compare_digest(provided_pwd, expected):
                    return await handler(request)
        except Exception:
            pass

    return web.Response(
        status=401,
        text="Yetkisiz erişim",
        headers={"WWW-Authenticate": 'Basic realm="Kripto Trend Radari"'},
    )


@web.middleware
async def no_cache_static_middleware(
    request: web.Request, handler: Any
) -> web.StreamResponse:
    response = await handler(request)
    if request.path == "/" or request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


async def handle_telegram_status(request: web.Request) -> web.Response:
    notifier: TelegramNotifier = request.app["telegram"]
    return web.json_response(notifier.status_dict())


async def handle_telegram_test(request: web.Request) -> web.Response:
    notifier: TelegramNotifier = request.app["telegram"]
    ok, msg = await notifier.send_test_message()
    return web.json_response({"ok": ok, "message": msg}, status=200 if ok else 400)


def create_app(enable_telegram: bool = True) -> web.Application:
    app = web.Application(middlewares=[basic_auth_middleware, no_cache_static_middleware])
    notifier = TelegramNotifier()
    app["telegram"] = notifier
    app["telegram_task"] = None

    if enable_telegram and notifier.enabled:
        async def _start_telegram(a: web.Application) -> None:
            a["telegram_task"] = asyncio.create_task(notifier.run_forever())

        async def _stop_telegram(a: web.Application) -> None:
            task = a.get("telegram_task")
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        app.on_startup.append(_start_telegram)
        app.on_cleanup.append(_stop_telegram)

    app.router.add_get("/", handle_index)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/api/scan", handle_scan)
    app.router.add_get("/api/telegram/status", handle_telegram_status)
    app.router.add_post("/api/telegram/test", handle_telegram_test)
    app.router.add_static("/static", STATIC_DIR)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Kripto Trend Radarı Sunucusu")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    host, port = resolve_bind_address(args.host, args.port)
    app = create_app()
    print(f"Kripto Trend Radarı çalışıyor: http://{host}:{port}")
    web.run_app(app, host=host, port=port, print=None)


if __name__ == "__main__":
    main()
