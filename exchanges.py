"""Async public market data adapters for Binance Futures, Bybit Futures, and Binance Spot."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

EXCLUDED_SYMBOLS = {
    "USDCUSDT",
    "FDUSDUSDT",
    "TUSDUSDT",
    "USDPUSDT",
    "BUSDUSDT",
    "DAIUSDT",
    "EURUSDT",
    "AEURUSDT",
    "USDEUSDT",
    "USD1USDT",
    "BFUSDUSDT",
    "XUSDUSDT",
    "RLUSDUSDT",
    "USDCEUSDT",
    "USDTUSDT",
}

LEVERAGED_SUFFIXES = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")

EXCHANGE_LABELS = {
    "bybit_futures": "Bybit Futures (Linear)",
    "binance_futures": "Binance Futures (USDT-M)",
    "binance_spot": "Binance Spot (USDT)",
}

TIMEFRAME_CONFIG: dict[str, dict[str, Any]] = {
    "15m": {
        "binance_tf": "15m",
        "binance_htf": "1h",
        "bybit_tf": "15",
        "bybit_htf": "60",
        "tv_interval": "15",
        "htf_label": "1H",
        "min_atr_pct": 0.22,
        "cache_ttl": 20.0,
    },
    "5m": {
        "binance_tf": "5m",
        "binance_htf": "15m",
        "bybit_tf": "5",
        "bybit_htf": "15",
        "tv_interval": "5",
        "htf_label": "15m",
        "min_atr_pct": 0.10,
        "cache_ttl": 15.0,
    },
    "1m": {
        "binance_tf": "1m",
        "binance_htf": "5m",
        "bybit_tf": "1",
        "bybit_htf": "5",
        "tv_interval": "1",
        "htf_label": "5m",
        "min_atr_pct": 0.04,
        "cache_ttl": 8.0,
    },
}


def gocharting_url(exchange: str, symbol: str, timeframe: str = "15m") -> str:
    """Return the GoCharting terminal URL opened on the selected timeframe."""
    clean = symbol.upper()
    tf = timeframe if timeframe in TIMEFRAME_CONFIG else "15m"
    if exchange == "binance_spot":
        ticker = f"BINANCE:SPOT:{clean}"
    else:
        ticker = f"BYBIT:FUTURE:{clean}"
    return (
        f"https://gocharting.com/terminal?ticker={ticker}"
        f"&etag=1&resolution={tf}&theme=dark&showgrid=true"
    )


def tradingview_url(exchange: str, symbol: str, timeframe: str = "15m") -> str:
    """Return the TradingView chart URL opened on the selected timeframe."""
    clean = symbol.upper()
    tf = timeframe if timeframe in TIMEFRAME_CONFIG else "15m"
    tv_int = TIMEFRAME_CONFIG[tf]["tv_interval"]
    if exchange == "bybit_futures":
        return f"https://www.tradingview.com/chart/?symbol=BYBIT:{clean}.P&interval={tv_int}"
    if exchange == "binance_futures":
        return f"https://www.tradingview.com/chart/?symbol=BINANCE:{clean}.P&interval={tv_int}"
    return f"https://www.tradingview.com/chart/?symbol=BINANCE:{clean}&interval={tv_int}"


async def _fetch_json(
    session: aiohttp.ClientSession,
    url: str,
    params: dict[str, Any] | None = None,
) -> Any:
    async with session.get(url, params=params) as resp:
        if resp.status != 200:
            text = await resp.text()
            raise RuntimeError(f"HTTP {resp.status} for {url}: {text[:180]}")
        return await resp.json()


def _parse_binance_klines(raw_rows: list[list[Any]]) -> list[list[float]]:
    candles: list[list[float]] = []
    for r in raw_rows:
        candles.append(
            [
                int(r[0]),
                float(r[1]),
                float(r[2]),
                float(r[3]),
                float(r[4]),
                float(r[5]),
            ]
        )
    candles.sort(key=lambda c: c[0])
    return candles


def _parse_bybit_klines(raw_rows: list[list[Any]]) -> list[list[float]]:
    # Bybit v5 returns klines newest-first; reverse and sort ascending by timestamp.
    candles: list[list[float]] = []
    for r in reversed(raw_rows):
        candles.append(
            [
                int(r[0]),
                float(r[1]),
                float(r[2]),
                float(r[3]),
                float(r[4]),
                float(r[5]),
            ]
        )
    candles.sort(key=lambda c: c[0])
    return candles


async def _get_top_binance_futures(
    session: aiohttp.ClientSession, min_volume: float, limit: int
) -> list[dict[str, Any]]:
    info_url = "https://fapi.binance.com/fapi/v1/exchangeInfo"
    ticker_url = "https://fapi.binance.com/fapi/v1/ticker/24hr"
    info_data, ticker_data = await asyncio.gather(
        _fetch_json(session, info_url),
        _fetch_json(session, ticker_url),
    )

    active_symbols = {
        s["symbol"]
        for s in info_data.get("symbols", [])
        if s.get("status") == "TRADING"
        and s.get("contractType") == "PERPETUAL"
        and s.get("quoteAsset") == "USDT"
    }

    candidates: list[dict[str, Any]] = []
    for row in ticker_data:
        sym = row.get("symbol", "")
        if sym not in active_symbols or sym in EXCLUDED_SYMBOLS:
            continue
        vol = float(row.get("quoteVolume") or 0.0)
        last_price = float(row.get("lastPrice") or 0.0)
        if vol < min_volume or last_price <= 0:
            continue
        candidates.append(
            {
                "symbol": sym,
                "last_price": last_price,
                "price_change_pct": float(row.get("priceChangePercent") or 0.0),
                "volume_24h": vol,
            }
        )

    candidates.sort(key=lambda x: x["volume_24h"], reverse=True)
    return candidates[:limit]


async def _get_top_bybit_futures(
    session: aiohttp.ClientSession, min_volume: float, limit: int
) -> list[dict[str, Any]]:
    url = "https://api.bybit.com/v5/market/tickers"
    data = await _fetch_json(session, url, params={"category": "linear"})
    if data.get("retCode") != 0:
        raise RuntimeError(f"Bybit API error: {data.get('retMsg')}")

    rows = data.get("result", {}).get("list", [])
    candidates: list[dict[str, Any]] = []
    for row in rows:
        sym = row.get("symbol", "")
        if not sym.endswith("USDT") or "-" in sym or sym in EXCLUDED_SYMBOLS:
            continue
        vol = float(row.get("turnover24h") or 0.0)
        last_price = float(row.get("lastPrice") or 0.0)
        if vol < min_volume or last_price <= 0:
            continue
        pct = float(row.get("price24hPcnt") or 0.0) * 100.0
        candidates.append(
            {
                "symbol": sym,
                "last_price": last_price,
                "price_change_pct": pct,
                "volume_24h": vol,
            }
        )

    candidates.sort(key=lambda x: x["volume_24h"], reverse=True)
    return candidates[:limit]


async def _get_top_binance_spot(
    session: aiohttp.ClientSession, min_volume: float, limit: int
) -> list[dict[str, Any]]:
    info_url = "https://api.binance.com/api/v3/exchangeInfo"
    ticker_url = "https://api.binance.com/api/v3/ticker/24hr"
    info_data, ticker_data = await asyncio.gather(
        _fetch_json(session, info_url),
        _fetch_json(session, ticker_url),
    )

    active_symbols = {
        s["symbol"]
        for s in info_data.get("symbols", [])
        if s.get("status") == "TRADING"
        and s.get("quoteAsset") == "USDT"
        and s.get("isSpotTradingAllowed", True)
        and not s["symbol"].endswith(LEVERAGED_SUFFIXES)
    }

    candidates: list[dict[str, Any]] = []
    for row in ticker_data:
        sym = row.get("symbol", "")
        if sym not in active_symbols or sym in EXCLUDED_SYMBOLS:
            continue
        vol = float(row.get("quoteVolume") or 0.0)
        last_price = float(row.get("lastPrice") or 0.0)
        if vol < min_volume or last_price <= 0:
            continue
        candidates.append(
            {
                "symbol": sym,
                "last_price": last_price,
                "price_change_pct": float(row.get("priceChangePercent") or 0.0),
                "volume_24h": vol,
            }
        )

    candidates.sort(key=lambda x: x["volume_24h"], reverse=True)
    return candidates[:limit]


async def _fetch_symbol_candles(
    session: aiohttp.ClientSession,
    sem: asyncio.Semaphore,
    exchange: str,
    meta: dict[str, Any],
    timeframe: str = "15m",
) -> dict[str, Any] | None:
    symbol = meta["symbol"]
    tf = timeframe if timeframe in TIMEFRAME_CONFIG else "15m"
    cfg = TIMEFRAME_CONFIG[tf]
    async with sem:
        try:
            if exchange == "binance_futures":
                base = "https://fapi.binance.com/fapi/v1/klines"
                raw_primary, raw_htf = await asyncio.gather(
                    _fetch_json(session, base, {"symbol": symbol, "interval": cfg["binance_tf"], "limit": 225}),
                    _fetch_json(session, base, {"symbol": symbol, "interval": cfg["binance_htf"], "limit": 125}),
                )
                c_primary = _parse_binance_klines(raw_primary)
                c_htf = _parse_binance_klines(raw_htf)
            elif exchange == "bybit_futures":
                base = "https://api.bybit.com/v5/market/kline"
                raw_primary, raw_htf = await asyncio.gather(
                    _fetch_json(
                        session,
                        base,
                        {"category": "linear", "symbol": symbol, "interval": cfg["bybit_tf"], "limit": 225},
                    ),
                    _fetch_json(
                        session,
                        base,
                        {"category": "linear", "symbol": symbol, "interval": cfg["bybit_htf"], "limit": 125},
                    ),
                )
                if raw_primary.get("retCode") != 0 or raw_htf.get("retCode") != 0:
                    return None
                c_primary = _parse_bybit_klines(raw_primary.get("result", {}).get("list", []))
                c_htf = _parse_bybit_klines(raw_htf.get("result", {}).get("list", []))
            elif exchange == "binance_spot":
                base = "https://api.binance.com/api/v3/klines"
                raw_primary, raw_htf = await asyncio.gather(
                    _fetch_json(session, base, {"symbol": symbol, "interval": cfg["binance_tf"], "limit": 225}),
                    _fetch_json(session, base, {"symbol": symbol, "interval": cfg["binance_htf"], "limit": 125}),
                )
                c_primary = _parse_binance_klines(raw_primary)
                c_htf = _parse_binance_klines(raw_htf)
            else:
                raise ValueError(f"Unsupported exchange: {exchange}")
        except Exception:
            return None

    if len(c_primary) < 210 or len(c_htf) < 60:
        return None

    return {
        "meta": meta,
        "candles_primary": c_primary,
        "candles_htf": c_htf,
        "timeframe": tf,
        "htf_label": cfg["htf_label"],
        "chart_url": gocharting_url(exchange, symbol, tf),
        "tradingview_url": tradingview_url(exchange, symbol, tf),
    }


async def fetch_market_snapshot(
    exchange: str = "bybit_futures",
    min_volume: float = 20_000_000.0,
    limit: int = 60,
    timeframe: str = "15m",
) -> list[dict[str, Any]]:
    """Fetch top liquid symbols and their primary + HTF candles concurrently."""
    tf = timeframe if timeframe in TIMEFRAME_CONFIG else "15m"
    timeout = aiohttp.ClientTimeout(total=10)
    connector = aiohttp.TCPConnector(limit=24)
    headers = {"User-Agent": "KriptoTrendRadari/1.0"}

    async with aiohttp.ClientSession(
        timeout=timeout, connector=connector, headers=headers
    ) as session:
        if exchange == "binance_futures":
            top_symbols = await _get_top_binance_futures(session, min_volume, limit)
        elif exchange == "bybit_futures":
            top_symbols = await _get_top_bybit_futures(session, min_volume, limit)
        elif exchange == "binance_spot":
            top_symbols = await _get_top_binance_spot(session, min_volume, limit)
        else:
            raise ValueError(f"Desteklenmeyen borsa: {exchange}")

        sem = asyncio.Semaphore(12)
        tasks = [
            _fetch_symbol_candles(session, sem, exchange, meta, tf) for meta in top_symbols
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    return [r for r in results if isinstance(r, dict)]
