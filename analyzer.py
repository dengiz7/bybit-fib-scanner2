"""Pure NumPy multi-variable 15m trend analysis engine (without Fibonacci overlays)."""

from __future__ import annotations

from typing import Any

import numpy as np

EPS = 1e-12


def compute_ema(values: np.ndarray, period: int) -> np.ndarray:
    """Compute exponential moving average seeded with initial SMA."""
    n = len(values)
    ema = np.empty(n, dtype=np.float64)
    if n == 0:
        return ema
    if n < period:
        alpha = 2.0 / (period + 1.0)
        ema[0] = values[0]
        for i in range(1, n):
            ema[i] = alpha * values[i] + (1.0 - alpha) * ema[i - 1]
        return ema

    alpha = 2.0 / (period + 1.0)
    seed = float(np.mean(values[:period]))
    ema[:period] = seed
    for i in range(period, n):
        ema[i] = alpha * values[i] + (1.0 - alpha) * ema[i - 1]
    return ema


def compute_true_range(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray
) -> np.ndarray:
    """Compute True Range array."""
    tr = np.empty(len(closes), dtype=np.float64)
    tr[0] = highs[0] - lows[0]
    if len(closes) > 1:
        tr[1:] = np.maximum.reduce(
            [
                highs[1:] - lows[1:],
                np.abs(highs[1:] - closes[:-1]),
                np.abs(lows[1:] - closes[:-1]),
            ]
        )
    return np.maximum(tr, 0.0)


def _wilder_smooth(values: np.ndarray, period: int) -> np.ndarray:
    n = len(values)
    out = np.zeros(n, dtype=np.float64)
    if n < period:
        return out
    out[period - 1] = float(np.mean(values[:period]))
    for i in range(period, n):
        out[i] = (out[i - 1] * (period - 1) + values[i]) / period
    return out


def compute_atr(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14
) -> np.ndarray:
    """Compute Wilder ATR."""
    tr = compute_true_range(highs, lows, closes)
    return _wilder_smooth(tr, period)


def compute_adx(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute Wilder ADX, +DI, and -DI."""
    n = len(closes)
    if n < period * 2 + 2:
        zeros = np.zeros(n, dtype=np.float64)
        return zeros, zeros.copy(), zeros.copy()

    tr = compute_true_range(highs, lows, closes)
    up_move = np.zeros(n, dtype=np.float64)
    down_move = np.zeros(n, dtype=np.float64)
    up_move[1:] = highs[1:] - highs[:-1]
    down_move[1:] = lows[:-1] - lows[1:]

    plus_dm = np.where((up_move > down_move) & (up_move > 0.0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0.0), down_move, 0.0)

    sm_tr = np.zeros(n, dtype=np.float64)
    sm_plus = np.zeros(n, dtype=np.float64)
    sm_minus = np.zeros(n, dtype=np.float64)

    sm_tr[period] = float(np.sum(tr[1 : period + 1]))
    sm_plus[period] = float(np.sum(plus_dm[1 : period + 1]))
    sm_minus[period] = float(np.sum(minus_dm[1 : period + 1]))

    for i in range(period + 1, n):
        sm_tr[i] = sm_tr[i - 1] - (sm_tr[i - 1] / period) + tr[i]
        sm_plus[i] = sm_plus[i - 1] - (sm_plus[i - 1] / period) + plus_dm[i]
        sm_minus[i] = sm_minus[i - 1] - (sm_minus[i - 1] / period) + minus_dm[i]

    plus_di = np.zeros(n, dtype=np.float64)
    minus_di = np.zeros(n, dtype=np.float64)
    dx = np.zeros(n, dtype=np.float64)

    valid = sm_tr > EPS
    plus_di[valid] = 100.0 * sm_plus[valid] / sm_tr[valid]
    minus_di[valid] = 100.0 * sm_minus[valid] / sm_tr[valid]
    di_sum = plus_di + minus_di
    valid_dx = di_sum > EPS
    dx[valid_dx] = 100.0 * np.abs(plus_di[valid_dx] - minus_di[valid_dx]) / di_sum[valid_dx]

    adx = np.zeros(n, dtype=np.float64)
    start_idx = period * 2 - 1
    if start_idx < n:
        adx[start_idx] = float(np.mean(dx[period : start_idx + 1]))
        for i in range(start_idx + 1, n):
            adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / period

    return adx, plus_di, minus_di


def compute_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Compute Wilder RSI(14)."""
    n = len(closes)
    rsi = np.full(n, 50.0, dtype=np.float64)
    if n <= period:
        return rsi

    deltas = np.diff(closes)
    gains = np.where(deltas > 0.0, deltas, 0.0)
    losses = np.where(deltas < 0.0, -deltas, 0.0)

    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))

    for i in range(period, n):
        if i > period:
            avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        if avg_loss <= EPS and avg_gain <= EPS:
            rsi[i] = 50.0
        elif avg_loss <= EPS:
            rsi[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[i] = 100.0 - (100.0 / (1.0 + rs))
    return rsi


def compute_choppiness(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14
) -> float:
    """Compute Choppiness Index (0-100; lower = cleaner directional trend)."""
    if len(closes) < period + 1:
        return 50.0
    tr = compute_true_range(highs, lows, closes)
    sum_tr = float(np.sum(tr[-period:]))
    hh = float(np.max(highs[-period:]))
    ll = float(np.min(lows[-period:]))
    span = max(hh - ll, EPS)
    ratio = max(sum_tr / span, 1.0)
    chop = 100.0 * np.log10(ratio) / np.log10(float(period))
    return float(min(100.0, max(0.0, chop)))


def compute_linreg_r2(closes: np.ndarray, window: int = 32) -> tuple[float, float]:
    """Compute R^2 and percentage slope per bar on log(close)."""
    w = min(window, len(closes))
    if w < 6:
        return 0.0, 0.0
    y = np.log(np.maximum(closes[-w:], EPS))
    x = np.arange(w, dtype=np.float64)
    dx = x - np.mean(x)
    dy = y - np.mean(y)
    ss_xx = float(np.sum(dx * dx))
    ss_xy = float(np.sum(dx * dy))
    ss_yy = float(np.sum(dy * dy))
    if ss_yy < 1e-18 or ss_xx < EPS:
        return 0.0, 0.0
    slope = ss_xy / ss_xx
    r2 = float(min(1.0, max(0.0, (ss_xy * ss_xy) / (ss_xx * ss_yy))))
    slope_pct = float((np.exp(slope) - 1.0) * 100.0)
    return r2, slope_pct


def detect_swings(
    highs: np.ndarray, lows: np.ndarray, left: int = 3, right: int = 3, lookback: int = 85
) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Detect confirmed fractal swing highs and swing lows over recent bars."""
    n = len(highs)
    start = max(left, n - lookback)
    end = n - right
    swing_highs: list[tuple[int, float]] = []
    swing_lows: list[tuple[int, float]] = []

    for i in range(start, end):
        h_win = highs[i - left : i + right + 1]
        if highs[i] == np.max(h_win) and highs[i] > np.max(highs[i - left : i]):
            if not swing_highs or (i - swing_highs[-1][0]) >= right:
                swing_highs.append((i, float(highs[i])))

        l_win = lows[i - left : i + right + 1]
        if lows[i] == np.min(l_win) and lows[i] < np.min(lows[i - left : i]):
            if not swing_lows or (i - swing_lows[-1][0]) >= right:
                swing_lows.append((i, float(lows[i])))

    return swing_highs, swing_lows


TIMEFRAME_MIN_ATR = {"15m": 0.22, "5m": 0.10, "1m": 0.04}
TIMEFRAME_HTF_LABEL = {"15m": "1H", "5m": "15m", "1m": "5m"}


def detect_spike_trap(
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: np.ndarray,
    timeframe: str = "15m",
) -> tuple[bool, str]:
    """Filter out single-candle pump/dump traps and massive rejection wicks."""
    w = min(24, len(closes))
    o_w = opens[-w:]
    h_w = highs[-w:]
    l_w = lows[-w:]
    c_w = closes[-w:]

    median_atr = max(float(np.median(atr[-w:])), EPS)
    bodies = np.abs(c_w - o_w)
    ranges = np.maximum(h_w - l_w, 0.0)

    max_body = float(np.max(bodies))
    total_body_sum = max(float(np.sum(bodies)), EPS)
    net_disp = max(abs(float(c_w[-1] - o_w[0])), EPS)
    full_span = max(float(np.max(h_w) - np.min(l_w)), EPS)

    body_vs_net = max_body / net_disp
    body_vs_sum = max_body / total_body_sum
    body_vs_span = max_body / full_span

    if max_body > 3.8 * median_atr and (
        (body_vs_net > 0.58 and body_vs_sum > 0.35) or body_vs_span > 0.62
    ):
        share_pct = int(round(min(99.0, max(body_vs_net, body_vs_span) * 100.0)))
        mult = max_body / median_atr
        return (
            True,
            f"Son hareketin %{share_pct}'i tek {timeframe} mumda ({mult:.1f}x ATR) oluştu — ani pump/dump tuzağı riski",
        )

    max_range_idx = int(np.argmax(ranges))
    max_range = float(ranges[max_range_idx])
    wick_ratio = (max_range - float(bodies[max_range_idx])) / max(max_range, EPS)
    if max_range > 5.5 * median_atr and wick_ratio > 0.55:
        mult = max_range / median_atr
        return (
            True,
            f"Tek mumda {mult:.1f}x ATR uzunluğunda ve %{int(round(wick_ratio * 100))} iğneli sert savrulma tespit edildi",
        )

    return False, ""


def compute_structure_guide(
    candles_all: np.ndarray,
    start_c: int,
    direction: str,
    last_atr: float,
    live_price: float,
    is_clear_trend: bool,
    is_spike_trap: bool,
    spike_reason: str = "",
) -> dict[str, Any]:
    """Compute exact A -> B structural swing guide on visible chart candles (no Fib levels)."""
    n = len(candles_all)
    times = candles_all[:, 0]
    highs = candles_all[:, 2]
    lows = candles_all[:, 3]
    closes = candles_all[:, 4]

    b_start = min(n - 2, max(start_c + 4, n - 45))
    fb_span = 45

    if direction == "UP":
        b_abs = b_start + int(np.argmax(highs[b_start:]))
        b_price = float(highs[b_abs])
        b_is_forming = bool(b_abs >= n - 2)

        sh3, _ = detect_swings(
            highs[: b_abs + 1], lows[: b_abs + 1], left=3, right=3, lookback=max(10, b_abs + 1 - start_c)
        )
        prev_shs = [(idx, val) for idx, val in sh3 if start_c <= idx <= b_abs - 2 and val < b_price * 0.999]
        if not prev_shs:
            sh2, _ = detect_swings(
                highs[: b_abs + 1], lows[: b_abs + 1], left=2, right=2, lookback=max(10, b_abs + 1 - start_c)
            )
            prev_shs = [(idx, val) for idx, val in sh2 if start_c <= idx <= b_abs - 2 and val < b_price * 0.999]

        fb_start = max(start_c, b_abs - fb_span)
        fb_a = fb_start + int(np.argmin(lows[fb_start : max(fb_start + 1, b_abs - 1)]))

        if prev_shs:
            bos_confirmed = True
            prev_sh_idx = prev_shs[-1][0]
            a_cand = prev_sh_idx + int(np.argmin(lows[prev_sh_idx:b_abs]))
            if (b_price - float(lows[a_cand])) < 1.8 * last_atr and float(lows[fb_a]) < float(lows[a_cand]):
                a_abs = fb_a
            else:
                a_abs = a_cand
        else:
            bos_confirmed = False
            a_abs = fb_a

        a_price = float(lows[a_abs])
        invalidation_broken = bool(float(closes[-1]) < a_price)
        leg_pct = max(0.0, ((b_price - a_price) / max(a_price, EPS)) * 100.0)
        draw_direction = "Aşağıdan Yukarıya (A Dip → B Tepe)"
        action_bias = "LONG (Geri Çekilme Bekle)"
        a_label, a_wick = "Başlangıç Dibi (A)", "Fitil Düşüğü (Low)"
        b_label, b_wick = "Bitiş Tepesi (B)", "Fitil Yükseği (High)"
    else:
        b_abs = b_start + int(np.argmin(lows[b_start:]))
        b_price = float(lows[b_abs])
        b_is_forming = bool(b_abs >= n - 2)

        _, sl3 = detect_swings(
            highs[: b_abs + 1], lows[: b_abs + 1], left=3, right=3, lookback=max(10, b_abs + 1 - start_c)
        )
        prev_sls = [(idx, val) for idx, val in sl3 if start_c <= idx <= b_abs - 2 and val > b_price * 1.001]
        if not prev_sls:
            _, sl2 = detect_swings(
                highs[: b_abs + 1], lows[: b_abs + 1], left=2, right=2, lookback=max(10, b_abs + 1 - start_c)
            )
            prev_sls = [(idx, val) for idx, val in sl2 if start_c <= idx <= b_abs - 2 and val > b_price * 1.001]

        fb_start = max(start_c, b_abs - fb_span)
        fb_a = fb_start + int(np.argmax(highs[fb_start : max(fb_start + 1, b_abs - 1)]))

        if prev_sls:
            bos_confirmed = True
            prev_sl_idx = prev_sls[-1][0]
            a_cand = prev_sl_idx + int(np.argmax(highs[prev_sl_idx:b_abs]))
            if (float(highs[a_cand]) - b_price) < 1.8 * last_atr and float(highs[fb_a]) > float(highs[a_cand]):
                a_abs = fb_a
            else:
                a_abs = a_cand
        else:
            bos_confirmed = False
            a_abs = fb_a

        a_price = float(highs[a_abs])
        invalidation_broken = bool(float(closes[-1]) > a_price)
        leg_pct = max(0.0, ((a_price - b_price) / max(a_price, EPS)) * 100.0)
        draw_direction = "Yukarıdan Aşağıya (A Tepe → B Dip)"
        action_bias = "SHORT (Tepki Yükselişi Bekle)"
        a_label, a_wick = "Başlangıç Tepesi (A)", "Fitil Yükseği (High)"
        b_label, b_wick = "Bitiş Dibi (B)", "Fitil Düşüğü (Low)"

    leg_bars = int(max(1, b_abs - a_abs))
    a_chart_idx = int(max(0, a_abs - start_c))
    b_chart_idx = int(max(a_chart_idx + 1 if b_abs > a_abs else a_chart_idx, b_abs - start_c))

    # Structure-based SL / TP1 / TP2 plan (no Fibonacci levels)
    entry_ref = max(float(live_price), EPS)
    sl_buffer = max(0.25 * last_atr, a_price * 0.0012)
    if direction == "UP":
        sl_price = max(a_price * 0.0001, a_price - sl_buffer)
        if entry_ref > sl_price:
            risk_dist = max(entry_ref - sl_price, last_atr * 0.5, entry_ref * 0.002)
        else:
            risk_dist = max((b_price - a_price) * 0.5, last_atr, entry_ref * 0.005)
        if b_price >= entry_ref + 1.0 * risk_dist:
            tp1_price = float(b_price)
            tp1_label = "B Tepesi (Likidite)"
        else:
            tp1_price = float(entry_ref + 1.5 * risk_dist)
            tp1_label = "1.5R Hedef"
        tp2_price = float(max(tp1_price + risk_dist, entry_ref + 2.5 * risk_dist))
        tp2_label = "Trend Devam (2.5R+)"
        sl_pct = abs(entry_ref - sl_price) / entry_ref * 100.0
        tp1_pct = max(0.0, (tp1_price - entry_ref) / entry_ref * 100.0)
        tp2_pct = max(0.0, (tp2_price - entry_ref) / entry_ref * 100.0)
        rr1 = max(0.0, (tp1_price - entry_ref) / max(risk_dist, EPS))
        rr2 = max(0.0, (tp2_price - entry_ref) / max(risk_dist, EPS))
    else:
        sl_price = float(a_price + sl_buffer)
        if sl_price > entry_ref:
            risk_dist = max(sl_price - entry_ref, last_atr * 0.5, entry_ref * 0.002)
        else:
            risk_dist = max((a_price - b_price) * 0.5, last_atr, entry_ref * 0.005)
        if b_price <= entry_ref - 1.0 * risk_dist:
            tp1_price = float(b_price)
            tp1_label = "B Dibi (Likidite)"
        else:
            tp1_price = float(max(entry_ref * 0.0001, entry_ref - 1.5 * risk_dist))
            tp1_label = "1.5R Hedef"
        tp2_price = float(max(entry_ref * 0.0001, min(tp1_price - risk_dist, entry_ref - 2.5 * risk_dist)))
        tp2_label = "Trend Devam (2.5R+)"
        sl_pct = abs(sl_price - entry_ref) / entry_ref * 100.0
        tp1_pct = max(0.0, (entry_ref - tp1_price) / entry_ref * 100.0)
        tp2_pct = max(0.0, (entry_ref - tp2_price) / entry_ref * 100.0)
        rr1 = max(0.0, (entry_ref - tp1_price) / max(risk_dist, EPS))
        rr2 = max(0.0, (entry_ref - tp2_price) / max(risk_dist, EPS))

    if not is_clear_trend or invalidation_broken:
        valid = False
        status = "caution"
        status_label = "Çekim Önerilmez"
        if is_spike_trap and spike_reason:
            advice = f"Dikkat: {spike_reason}. Tek mum kaynaklı hareketlerde çekim önerilmez."
        elif invalidation_broken:
            advice = "Yapı bozulma seviyesi (A) kırıldığı için bu dalga üzerinde çekim önerilmez."
        else:
            advice = "Trend henüz tüm kriterlerden net onay almadı; yalnızca net trendlerde A → B çekimi yapmanız önerilir."
    elif b_is_forming:
        valid = True
        status = "forming"
        status_label = "B Noktası Oluşuyor"
        if direction == "UP":
            advice = (
                "Yükseliş trendi aktif ancak B tepesi son mumlarda hâlâ uzuyor. "
                "Yeni zirve durulup geri çekilme başlayana kadar B noktasını güncellemeye devam edin."
            )
        else:
            advice = (
                "Düşüş trendi aktif ancak B dibi son mumlarda hâlâ derinleşiyor. "
                "Yeni dip durulup tepki yükselişi başlayana kadar B noktasını güncellemeye devam edin."
            )
    else:
        valid = True
        status = "ready"
        status_label = "Çekime Hazır"
        if direction == "UP":
            advice = (
                "Net yükseliş yapısı ve kırılım teyitli. GoCharting'de A dip fitilinden B tepe fitiline "
                "aşağıdan yukarıya çekip kendi geri çekilme bölgenizi izleyebilirsiniz (A altı yapı bozulur)."
            )
        else:
            advice = (
                "Net düşüş yapısı ve kırılım teyitli. GoCharting'de A tepe fitilinden B dip fitiline "
                "yukarıdan aşağıya çekip kendi tepki bölgenizi izleyebilirsiniz (A üstü yapı bozulur)."
            )

    return {
        "valid": bool(valid),
        "direction": direction,
        "draw_direction": draw_direction,
        "action_bias": action_bias,
        "point_a": {
            "index": a_chart_idx,
            "time": int(times[a_abs]),
            "price": float(a_price),
            "label": a_label,
            "wick": a_wick,
        },
        "point_b": {
            "index": b_chart_idx,
            "time": int(times[b_abs]),
            "price": float(b_price),
            "label": b_label,
            "wick": b_wick,
            "is_forming": bool(b_is_forming),
        },
        "invalidation_price": float(a_price),
        "invalidation_broken": bool(invalidation_broken),
        "entry_ref": float(entry_ref),
        "sl_price": float(sl_price),
        "sl_pct": round(sl_pct, 2),
        "tp1_price": float(tp1_price),
        "tp1_pct": round(tp1_pct, 2),
        "tp1_label": tp1_label,
        "rr1": round(rr1, 2),
        "tp2_price": float(tp2_price),
        "tp2_pct": round(tp2_pct, 2),
        "tp2_label": tp2_label,
        "rr2": round(rr2, 2),
        "bos_confirmed": bool(bos_confirmed),
        "leg_pct": round(leg_pct, 2),
        "leg_bars": leg_bars,
        "status": status,
        "status_label": status_label,
        "advice": advice,
    }


def _status_from_score(score: int, max_score: int) -> str:
    ratio = score / max(max_score, 1)
    if ratio >= 0.68:
        return "ok"
    if ratio >= 0.42:
        return "warn"
    return "bad"


def analyze_symbol(
    symbol: str,
    candles_15m: list[list[float]],
    candles_1h: list[list[float]],
    ticker_meta: dict[str, Any] | None = None,
    exchange: str = "bybit_futures",
    chart_url: str = "",
    tradingview_url: str = "",
    timeframe: str = "15m",
    htf_label: str | None = None,
) -> dict[str, Any]:
    """Analyze a single coin using 6 independent variables on closed primary & HTF candles."""
    if len(candles_15m) < 206 or len(candles_1h) < 56:
        raise ValueError(f"{symbol}: yetersiz mum verisi")

    tf = timeframe if timeframe in TIMEFRAME_MIN_ATR else "15m"
    htf_lbl = htf_label or TIMEFRAME_HTF_LABEL[tf]
    min_atr_pct = TIMEFRAME_MIN_ATR[tf]

    live_price = float(candles_15m[-1][4])
    if ticker_meta and float(ticker_meta.get("last_price") or 0.0) > 0:
        live_price = float(ticker_meta["last_price"])

    arr_15 = np.asarray(candles_15m[:-1], dtype=np.float64)
    arr_1h = np.asarray(candles_1h[:-1], dtype=np.float64)

    o15, h15, l15, c15, v15 = (
        arr_15[:, 1],
        arr_15[:, 2],
        arr_15[:, 3],
        arr_15[:, 4],
        arr_15[:, 5],
    )
    h1h, l1h, c1h = arr_1h[:, 2], arr_1h[:, 3], arr_1h[:, 4]

    # Core 15m indicators
    ema20 = compute_ema(c15, 20)
    ema50 = compute_ema(c15, 50)
    ema100 = compute_ema(c15, 100)
    ema200 = compute_ema(c15, 200)
    atr15 = compute_atr(h15, l15, c15, 14)
    adx15, pdi15, mdi15 = compute_adx(h15, l15, c15, 14)
    rsi15 = compute_rsi(c15, 14)
    chop15 = compute_choppiness(h15, l15, c15, 14)
    r2_32, slope_pct = compute_linreg_r2(c15, 32)
    swing_highs, swing_lows = detect_swings(h15, l15, left=3, right=3, lookback=85)
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        swing_highs, swing_lows = detect_swings(h15, l15, left=2, right=2, lookback=90)

    last_close = float(c15[-1])
    last_atr = max(float(atr15[-1]), EPS)
    atr_pct = (last_atr / max(last_close, EPS)) * 100.0
    last_adx = float(adx15[-1])
    last_pdi = float(pdi15[-1])
    last_mdi = float(mdi15[-1])
    last_rsi = float(rsi15[-1])

    e20, e50, e100, e200 = (
        float(ema20[-1]),
        float(ema50[-1]),
        float(ema100[-1]),
        float(ema200[-1]),
    )

    # Filter 1: Liquidity/activity & spike traps
    is_low_vol = atr_pct < min_atr_pct
    is_glitch_vol = atr_pct > 7.5
    is_spike_trap, spike_reason = detect_spike_trap(o15, h15, l15, c15, atr15, timeframe=tf)

    # Candidate direction consensus
    dir_votes = 0
    if e20 > e50:
        dir_votes += 1
    elif e20 < e50:
        dir_votes -= 1

    if slope_pct > 0.0:
        dir_votes += 1
    elif slope_pct < 0.0:
        dir_votes -= 1

    if last_pdi > last_mdi:
        dir_votes += 1
    elif last_mdi > last_pdi:
        dir_votes -= 1

    if last_close > e200:
        dir_votes += 1
    elif last_close < e200:
        dir_votes -= 1

    if dir_votes > 0:
        direction = "UP"
    elif dir_votes < 0:
        direction = "DOWN"
    else:
        direction = "UP" if slope_pct >= 0.0 else "DOWN"

    # 1. EMA Alignment & Slope (max 20)
    ema_score = 0
    e20_rising = float(ema20[-1]) > float(ema20[-6])
    e50_rising = float(ema50[-1]) > float(ema50[-6])
    spread_atr = abs(e20 - e50) / last_atr

    if direction == "UP":
        if e20 > e50:
            ema_score += 4
        if e50 > e100:
            ema_score += 3
        if e100 > e200:
            ema_score += 2
        if last_close > e50:
            ema_score += 2
        if e20_rising:
            ema_score += 3
        if e50_rising:
            ema_score += 2
        stack_desc = (
            "EMA20 > EMA50 > EMA100 > EMA200 tam yükseliş dizilimi"
            if (e20 > e50 > e100 > e200)
            else ("EMA20 > EMA50 pozitif hizalı" if e20 > e50 else "EMA'lar karışık / iç içe")
        )
        if last_close < e20 and last_close > e50:
            stack_desc += " (EMA20'ye kontrollü geri çekilme)"
    else:
        if e20 < e50:
            ema_score += 4
        if e50 < e100:
            ema_score += 3
        if e100 < e200:
            ema_score += 2
        if last_close < e50:
            ema_score += 2
        if not e20_rising:
            ema_score += 3
        if not e50_rising:
            ema_score += 2
        stack_desc = (
            "EMA20 < EMA50 < EMA100 < EMA200 tam düşüş dizilimi"
            if (e20 < e50 < e100 < e200)
            else ("EMA20 < EMA50 negatif hizalı" if e20 < e50 else "EMA'lar karışık / iç içe")
        )
        if last_close > e20 and last_close < e50:
            stack_desc += " (EMA20'ye kontrollü tepki yükselişi)"

    if spread_atr >= 0.6:
        ema_score += 4
    elif spread_atr >= 0.3:
        ema_score += 2
    elif spread_atr >= 0.15:
        ema_score += 1
    ema_score = min(20, ema_score)

    # 2. Market Structure (max 20)
    structure_score = 6
    structure_label = "KARIŞIK"
    structure_detail = "Yeterli teyitli tepe/dip oluşmadı"

    if len(swing_highs) < 2 or len(swing_lows) < 2:
        # Fallback for monotonic impulse moves with shallow pullbacks
        seg_len = min(75, len(h15)) // 3
        if seg_len >= 8:
            h_seg = [
                float(np.max(h15[-3 * seg_len : -2 * seg_len])),
                float(np.max(h15[-2 * seg_len : -seg_len])),
                float(np.max(h15[-seg_len:])),
            ]
            l_seg = [
                float(np.min(l15[-3 * seg_len : -2 * seg_len])),
                float(np.min(l15[-2 * seg_len : -seg_len])),
                float(np.min(l15[-seg_len:])),
            ]
            if direction == "UP" and h_seg[2] > h_seg[1] > h_seg[0] and l_seg[2] > l_seg[1] > l_seg[0]:
                structure_score = 15
                structure_label = "HH / HL (Sürekli)"
                structure_detail = "Geri çekilmesiz sürekli yükselen tepe ve dip blokları (HH/HL)"
            elif direction == "DOWN" and h_seg[2] < h_seg[1] < h_seg[0] and l_seg[2] < l_seg[1] < l_seg[0]:
                structure_score = 15
                structure_label = "LH / LL (Sürekli)"
                structure_detail = "Tepkisiz sürekli alçalan tepe ve dip blokları (LH/LL)"

    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        sh1, sh2 = swing_highs[-2][1], swing_highs[-1][1]
        sl1, sl2 = swing_lows[-2][1], swing_lows[-1][1]
        sh3_ok = len(swing_highs) >= 3 and (
            (swing_highs[-1][1] > swing_highs[-2][1] > swing_highs[-3][1])
            if direction == "UP"
            else (swing_highs[-1][1] < swing_highs[-2][1] < swing_highs[-3][1])
        )
        sl3_ok = len(swing_lows) >= 3 and (
            (swing_lows[-1][1] > swing_lows[-2][1] > swing_lows[-3][1])
            if direction == "UP"
            else (swing_lows[-1][1] < swing_lows[-2][1] < swing_lows[-3][1])
        )

        if direction == "UP":
            hh = sh2 > sh1 * 1.0005
            hl = sl2 > sl1 * 1.0005
            broken = last_close < sl2 * 0.9985
            if broken:
                structure_score = 3
                structure_label = "YAPI KIRILDI"
                structure_detail = "Son yükselen dip (HL) aşağı kırıldı; yükseliş yapısı bozuldu"
            elif hh and hl:
                structure_score = 20 if (sh3_ok or sl3_ok) else 18
                structure_label = "HH / HL"
                structure_detail = "Yükselen tepeler ve yükselen dipler (HH/HL) korunuyor"
            elif hl and last_close >= sh2 * 0.995:
                structure_score = 14
                structure_label = "HH / HL"
                structure_detail = "Yükselen dip (HL) korunuyor, fiyat son tepe bölgesini zorluyor"
            elif hh or hl:
                structure_score = 10
                structure_label = "GELİŞEN"
                structure_detail = "Kısmi yükseliş yapısı var ancak tepe/dip uyumu tam değil"
            else:
                structure_score = 4
                structure_label = "KARIŞIK"
                structure_detail = "Tepe ve dipler yatay veya zıt ilerliyor"
        else:
            lh = sh2 < sh1 * 0.9995
            ll = sl2 < sl1 * 0.9995
            broken = last_close > sh2 * 1.0015
            if broken:
                structure_score = 3
                structure_label = "YAPI KIRILDI"
                structure_detail = "Son alçalan tepe (LH) yukarı kırıldı; düşüş yapısı bozuldu"
            elif lh and ll:
                structure_score = 20 if (sh3_ok or sl3_ok) else 18
                structure_label = "LH / LL"
                structure_detail = "Alçalan tepeler ve alçalan dipler (LH/LL) korunuyor"
            elif lh and last_close <= sl2 * 1.005:
                structure_score = 14
                structure_label = "LH / LL"
                structure_detail = "Alçalan tepe (LH) korunuyor, fiyat son dip bölgesini zorluyor"
            elif lh or ll:
                structure_score = 10
                structure_label = "GELİŞEN"
                structure_detail = "Kısmi düşüş yapısı var ancak tepe/dip uyumu tam değil"
            else:
                structure_score = 4
                structure_label = "KARIŞIK"
                structure_detail = "Tepe ve dipler yatay veya zıt ilerliyor"

    # 3. Trend Strength — ADX & DI (max 15)
    di_aligned = (last_pdi > last_mdi) if direction == "UP" else (last_mdi > last_pdi)
    di_gap = abs(last_pdi - last_mdi)
    if not di_aligned:
        adx_score = 2
        adx_detail = f"ADX {last_adx:.1f}, ancak DI yönü (+DI:{last_pdi:.1f} / -DI:{last_mdi:.1f}) trendle uyumsuz"
    else:
        adx_pts = (
            10
            if last_adx >= 30.0
            else 8
            if last_adx >= 24.0
            else 6
            if last_adx >= 19.0
            else 3
            if last_adx >= 15.0
            else 1
        )
        gap_pts = 5 if di_gap >= 12.0 else 3 if di_gap >= 7.0 else 2 if di_gap >= 3.0 else 1
        adx_score = min(15, adx_pts + gap_pts)
        strength_word = (
            "güçlü"
            if last_adx >= 28.0
            else "sağlam"
            if last_adx >= 22.0
            else "orta"
            if last_adx >= 19.0
            else "zayıf"
        )
        adx_detail = f"ADX {last_adx:.1f} ({strength_word}), +DI {last_pdi:.1f} / -DI {last_mdi:.1f}"

    # 4. Trend Cleanliness — Regression R^2 & Choppiness (max 15)
    slope_aligned = (slope_pct > 0.0) if direction == "UP" else (slope_pct < 0.0)
    r2_pts = 0
    if slope_aligned:
        r2_pts = (
            8
            if r2_32 >= 0.78
            else 6
            if r2_32 >= 0.62
            else 4
            if r2_32 >= 0.45
            else 2
            if r2_32 >= 0.30
            else 0
        )
    chop_pts = (
        7
        if chop15 <= 38.0
        else 5
        if chop15 <= 45.0
        else 3
        if chop15 <= 52.0
        else 1
        if chop15 <= 58.0
        else 0
    )
    clean_score = min(15, r2_pts + chop_pts)
    clean_detail = f"Regresyon R²: {r2_32:.2f}, Choppiness: {chop15:.1f}" + (
        " (pürüzsüz kanal)"
        if (r2_32 >= 0.65 and chop15 <= 45.0 and slope_aligned)
        else (" (testere / gürültülü)" if chop15 > 55.0 else "")
    )

    # 5. Higher Timeframe 1H Alignment (max 15)
    h_ema20 = compute_ema(c1h, 20)
    h_ema50 = compute_ema(c1h, 50)
    _, h_pdi, h_mdi = compute_adx(h1h, l1h, c1h, 14)
    hc = float(c1h[-1])
    he20, he50 = float(h_ema20[-1]), float(h_ema50[-1])
    hpdi, hmdi = float(h_pdi[-1]), float(h_mdi[-1])
    he20_rising = float(h_ema20[-1]) > float(h_ema20[-4])

    htf_score = 0
    if direction == "UP":
        if hc > he20 and he20 > he50:
            htf_score += 8
        elif hc > he50 or he20 > he50:
            htf_score += 4
        if hpdi > hmdi:
            htf_score += 4
        if he20_rising:
            htf_score += 3
        opposite_1h = hc < he50 and he20 < he50 and hmdi > hpdi
    else:
        if hc < he20 and he20 < he50:
            htf_score += 8
        elif hc < he50 or he20 < he50:
            htf_score += 4
        if hmdi > hpdi:
            htf_score += 4
        if not he20_rising:
            htf_score += 3
        opposite_1h = hc > he50 and he20 > he50 and hpdi > hmdi

    htf_score = min(15, htf_score)
    if opposite_1h or htf_score < 5:
        htf_status = "TERS"
        htf_detail = f"{htf_lbl} grafik {tf} trend yönüne ters duruyor"
    elif htf_score >= 11:
        htf_status = "UYUMLU"
        htf_detail = f"{htf_lbl} EMA20/50 ve DI yönü {tf} trendi destekliyor"
    else:
        htf_status = "NÖTR"
        htf_detail = f"{htf_lbl} grafik henüz tam teyit vermemiş / geçiş aşamasında"

    # 6. Volume & Momentum Harmony (max 15)
    if direction == "UP":
        if 50.0 <= last_rsi <= 72.0:
            rsi_pts = 8
            rsi_note = "sağlıklı alım bölgesi"
        elif 45.0 <= last_rsi < 50.0 or 72.0 < last_rsi <= 78.0:
            rsi_pts = 6
            rsi_note = "kabul edilebilir momentum"
        elif last_rsi > 78.0:
            rsi_pts = 4
            rsi_note = "aşırı uzamış (geri çekilme riski)"
        else:
            rsi_pts = 2
            rsi_note = "zayıf momentum"
    else:
        if 28.0 <= last_rsi <= 50.0:
            rsi_pts = 8
            rsi_note = "sağlıklı satım bölgesi"
        elif 50.0 < last_rsi <= 55.0 or 22.0 <= last_rsi < 28.0:
            rsi_pts = 6
            rsi_note = "kabul edilebilir momentum"
        elif last_rsi < 22.0:
            rsi_pts = 4
            rsi_note = "aşırı satım (tepki riski)"
        else:
            rsi_pts = 2
            rsi_note = "zayıf düşüş momentumu"

    vw = min(20, len(c15))
    o_v, c_v, v_v = o15[-vw:], c15[-vw:], v15[-vw:]
    if direction == "UP":
        trend_mask = c_v >= o_v
    else:
        trend_mask = c_v <= o_v
    counter_mask = ~trend_mask

    avg_trend_vol = float(np.mean(v_v[trend_mask])) if np.any(trend_mask) else 0.0
    avg_counter_vol = float(np.mean(v_v[counter_mask])) if np.any(counter_mask) else 0.0

    if np.any(trend_mask) and not np.any(counter_mask):
        vol_ratio = 2.0
    elif avg_counter_vol <= EPS:
        vol_ratio = 1.0
    else:
        vol_ratio = avg_trend_vol / avg_counter_vol

    vol_pts = (
        7
        if vol_ratio >= 1.35
        else 5
        if vol_ratio >= 1.10
        else 3
        if vol_ratio >= 0.90
        else 1
    )
    mom_score = min(15, rsi_pts + vol_pts)
    mom_detail = f"RSI(14): {last_rsi:.1f} ({rsi_note}), yön hacim oranı: {vol_ratio:.2f}x"

    variables = [
        {
            "key": "ema",
            "name": "EMA Dizilimi & Eğim",
            "score": int(ema_score),
            "max": 20,
            "status": _status_from_score(ema_score, 20),
            "detail": stack_desc,
        },
        {
            "key": "structure",
            "name": "Piyasa Yapısı",
            "score": int(structure_score),
            "max": 20,
            "status": _status_from_score(structure_score, 20),
            "detail": f"{structure_label}: {structure_detail}",
        },
        {
            "key": "adx",
            "name": "Trend Gücü (ADX & DI)",
            "score": int(adx_score),
            "max": 15,
            "status": _status_from_score(adx_score, 15),
            "detail": adx_detail,
        },
        {
            "key": "cleanliness",
            "name": "Trend Temizliği (R² & CHOP)",
            "score": int(clean_score),
            "max": 15,
            "status": _status_from_score(clean_score, 15),
            "detail": clean_detail,
        },
        {
            "key": "htf",
            "name": f"Üst Zaman Dilimi ({htf_lbl})",
            "score": int(htf_score),
            "max": 15,
            "status": "ok" if htf_status == "UYUMLU" else ("warn" if htf_status == "NÖTR" else "bad"),
            "detail": f"{htf_status}: {htf_detail}",
        },
        {
            "key": "momentum",
            "name": "Hacim & Momentum Uyumu",
            "score": int(mom_score),
            "max": 15,
            "status": _status_from_score(mom_score, 15),
            "detail": mom_detail,
        },
    ]

    total_score = int(sum(v["score"] for v in variables))
    ok_count = sum(1 for v in variables if v["status"] == "ok")

    is_clear_trend = bool(
        not is_spike_trap
        and not is_low_vol
        and not is_glitch_vol
        and total_score >= 70
        and ok_count >= 4
        and structure_score >= 10
        and last_adx >= 19.0
    )

    if is_spike_trap:
        verdict = "TEK MUM TUZAĞI"
        verdict_type = "trap"
    elif is_low_vol:
        verdict = "HACİMSİZ / DURGUN"
        verdict_type = "choppy"
    elif is_glitch_vol:
        verdict = "ANORMAL VOLATİLİTE"
        verdict_type = "trap"
    elif is_clear_trend:
        if total_score >= 82:
            verdict = "GÜÇLÜ YÜKSELİŞ" if direction == "UP" else "GÜÇLÜ DÜŞÜŞ"
        else:
            verdict = "NET YÜKSELİŞ" if direction == "UP" else "NET DÜŞÜŞ"
        verdict_type = "up" if direction == "UP" else "down"
    elif total_score >= 55:
        verdict = "ZAYIF / GELİŞİYOR"
        verdict_type = "developing"
    else:
        verdict = "YATAY / KARARSIZ"
        verdict_type = "choppy"

    # Non-Fib trend stage label relative to EMA20
    dist_ema20_atr = (
        (last_close - e20) / last_atr if direction == "UP" else (e20 - last_close) / last_atr
    )
    if dist_ema20_atr < 0.5:
        stage_label = "EMA20 Yakını (Dengeli)"
        stage_key = "balanced"
    elif dist_ema20_atr <= 1.8:
        stage_label = "Sağlıklı İtki"
        stage_key = "impulse"
    else:
        stage_label = "Aşırı Uzamış (Geri Çekilme Olası)"
        stage_key = "extended"

    # Chart series: last 75 closed candles + 1 live candle = 76 candles with EMA 20/50/200
    all_arr = np.asarray(candles_15m, dtype=np.float64)
    c_all = all_arr[:, 4]
    e20_all = compute_ema(c_all, 20)
    e50_all = compute_ema(c_all, 50)
    e200_all = compute_ema(c_all, 200)

    chart_n = min(76, len(candles_15m))
    start_c = len(candles_15m) - chart_n
    chart_candles = []
    for idx in range(start_c, len(candles_15m)):
        row = candles_15m[idx]
        chart_candles.append(
            {
                "t": int(row[0]),
                "o": float(row[1]),
                "h": float(row[2]),
                "l": float(row[3]),
                "c": float(row[4]),
                "v": float(row[5]),
                "ema20": float(e20_all[idx]),
                "ema50": float(e50_all[idx]),
                "ema200": float(e200_all[idx]),
            }
        )

    vol_24h = float(ticker_meta.get("volume_24h", 0.0)) if ticker_meta else 0.0
    chg_24h = float(ticker_meta.get("price_change_pct", 0.0)) if ticker_meta else 0.0
    guide = compute_structure_guide(
        candles_all=all_arr,
        start_c=start_c,
        direction=direction,
        last_atr=last_atr,
        live_price=live_price,
        is_clear_trend=is_clear_trend,
        is_spike_trap=is_spike_trap,
        spike_reason=spike_reason,
    )

    return {
        "symbol": symbol,
        "exchange": exchange,
        "timeframe": tf,
        "htf_label": htf_lbl,
        "chart_url": chart_url,
        "tradingview_url": tradingview_url,
        "tv_url": tradingview_url or chart_url,
        "price": float(live_price),
        "price_change_24h": float(chg_24h),
        "volume_24h": float(vol_24h),
        "direction": direction,
        "score": int(total_score),
        "is_clear_trend": bool(is_clear_trend),
        "verdict": verdict,
        "verdict_type": verdict_type,
        "is_spike_trap": bool(is_spike_trap),
        "spike_reason": spike_reason if is_spike_trap else (
            f"Çok düşük volatilite (ATR %{atr_pct:.2f})" if is_low_vol else (
                f"Aşırı volatilite (ATR %{atr_pct:.2f})" if is_glitch_vol else ""
            )
        ),
        "structure_label": structure_label,
        "structure_score": int(structure_score),
        "htf_status": htf_status,
        "htf_score": int(htf_score),
        "adx": round(last_adx, 1),
        "plus_di": round(last_pdi, 1),
        "minus_di": round(last_mdi, 1),
        "rsi": round(last_rsi, 1),
        "r2": round(r2_32, 2),
        "chop": round(chop15, 1),
        "atr": float(last_atr),
        "atr_pct": round(atr_pct, 2),
        "ema20": float(e20),
        "ema50": float(e50),
        "ema200": float(e200),
        "stage_label": stage_label,
        "stage_key": stage_key,
        "ok_count": int(ok_count),
        "variables": variables,
        "guide": guide,
        "chart": chart_candles,
    }
