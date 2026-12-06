const HTF_LABELS = {
  "15m": "1H",
  "5m": "15m",
  "1m": "5m",
};

const state = {
  items: [],
  summary: null,
  timeframe: "15m",
  activeTab: "clear",
  search: "",
  sort: "score",
  expandedSymbol: null,
  autoRefreshTimer: null,
  calcDirection: "LONG",
  calcSymbol: "",
  loading: false,
  scanController: null,
};

const el = (id) => document.getElementById(id);

const TV_INTERVALS = {
  "15m": "15",
  "5m": "5",
  "1m": "1",
};

function buildGoChartingUrl(exchange, symbol, timeframe = state.timeframe) {
  const clean = String(symbol || "").toUpperCase();
  const tf = HTF_LABELS[timeframe] ? timeframe : "15m";
  const ticker = exchange === "binance_spot" ? `BINANCE:SPOT:${clean}` : `BYBIT:FUTURE:${clean}`;
  return `https://gocharting.com/terminal?ticker=${ticker}&etag=1&resolution=${tf}&theme=dark&showgrid=true`;
}

function buildTradingViewUrl(exchange, symbol, timeframe = state.timeframe) {
  const clean = String(symbol || "").toUpperCase();
  const tvInt = TV_INTERVALS[timeframe] || "15";
  if (exchange === "bybit_futures") {
    return `https://www.tradingview.com/chart/?symbol=BYBIT:${clean}.P&interval=${tvInt}`;
  }
  if (exchange === "binance_futures") {
    return `https://www.tradingview.com/chart/?symbol=BINANCE:${clean}.P&interval=${tvInt}`;
  }
  return `https://www.tradingview.com/chart/?symbol=BINANCE:${clean}&interval=${tvInt}`;
}

function formatPrice(val) {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  const num = Number(val);
  if (num >= 1000) return num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (num >= 10) return num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  if (num >= 0.1) return num.toLocaleString("en-US", { minimumFractionDigits: 4, maximumFractionDigits: 5 });
  return num.toLocaleString("en-US", { minimumFractionDigits: 5, maximumFractionDigits: 7 });
}

function formatVolume(vol) {
  const v = Number(vol || 0);
  if (v >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  return `$${Math.round(v).toLocaleString("en-US")}`;
}

function scoreColor(score) {
  if (score >= 78) return "#10b981";
  if (score >= 70) return "#34d399";
  if (score >= 55) return "#f59e0b";
  return "#64748b";
}

function varBarColor(status) {
  if (status === "ok") return "#10b981";
  if (status === "warn") return "#f59e0b";
  return "#ef4444";
}

function badgeClassForItem(item) {
  if (item.verdict_type === "up") return "badge-up";
  if (item.verdict_type === "down") return "badge-down";
  if (item.verdict_type === "developing") return "badge-developing";
  if (item.verdict_type === "trap") return "badge-trap";
  return "badge-choppy";
}

function htfBadgeClass(htfStatus) {
  if (htfStatus === "UYUMLU") return "badge-up";
  if (htfStatus === "NÖTR") return "badge-developing";
  return "badge-down";
}

function stageClass(stageKey) {
  if (stageKey === "balanced") return "stage-balanced";
  if (stageKey === "impulse") return "stage-impulse";
  return "stage-extended";
}

function setStatusBanner(message, isError = false) {
  const banner = el("statusBanner");
  if (!message) {
    banner.classList.add("hidden");
    banner.textContent = "";
    banner.classList.remove("error");
    return;
  }
  banner.textContent = message;
  banner.classList.toggle("error", isError);
  banner.classList.remove("hidden");
}

function setLoading(isLoading) {
  state.loading = isLoading;
  el("scanNowBtn").disabled = isLoading;
  el("scanSpinner").classList.toggle("hidden", !isLoading);
  el("scanBtnText").textContent = isLoading ? "Taranıyor..." : "Şimdi Tara";
}

async function runScan(force = false) {
  if (state.scanController) {
    state.scanController.abort();
  }
  const controller = new AbortController();
  state.scanController = controller;
  setLoading(true);
  setStatusBanner("");

  const exchange = el("exchangeSelect").value;
  const minVolume = el("minVolumeSelect").value;
  const limit = el("limitSelect").value;
  const timeframe = state.timeframe;

  const url = `/api/scan?exchange=${encodeURIComponent(exchange)}&timeframe=${encodeURIComponent(timeframe)}&min_volume=${encodeURIComponent(minVolume)}&limit=${encodeURIComponent(limit)}&force=${force ? "1" : "0"}`;

  try {
    const resp = await fetch(url, { signal: controller.signal });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    state.items = data.items || [];
    state.summary = data.summary || null;
    updateKpis(data.summary, data.cached);
    renderCoinList();
  } catch (err) {
    if (err.name === "AbortError") return;
    setStatusBanner(`Tarama hatası: ${err.message}`, true);
  } finally {
    if (state.scanController === controller) {
      state.scanController = null;
      setLoading(false);
    }
  }
}

function updateKpis(summary, cached) {
  if (!summary) return;
  el("kpiScanned").textContent = summary.scanned ?? "0";
  el("kpiUp").textContent = summary.clear_up ?? "0";
  el("kpiDown").textContent = summary.clear_down ?? "0";
  el("kpiTraps").textContent = summary.spike_traps ?? "0";

  const dt = new Date((summary.timestamp || Date.now() / 1000) * 1000);
  const timeStr = dt.toLocaleTimeString("tr-TR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  el("kpiUpdated").textContent = `${timeStr} (${summary.duration_sec}s${cached ? " · önbellek" : ""})`;
}

function getFilteredItems() {
  const onlyClear = el("onlyClearToggle").checked;
  const hideTraps = el("hideTrapsToggle").checked;
  const requireHtf = el("requireHtfToggle").checked;
  const q = state.search.trim().toUpperCase();

  let list = state.items.filter((item) => {
    if (q && !item.symbol.toUpperCase().includes(q)) return false;

    if (state.activeTab === "traps") {
      return item.is_spike_trap || item.verdict_type === "trap";
    }

    if (hideTraps && item.is_spike_trap) return false;
    if (requireHtf && item.htf_status !== "UYUMLU") return false;

    if (state.activeTab === "clear") {
      return item.is_clear_trend;
    }
    if (state.activeTab === "up") {
      return item.direction === "UP" && (!onlyClear || item.is_clear_trend);
    }
    if (state.activeTab === "down") {
      return item.direction === "DOWN" && (!onlyClear || item.is_clear_trend);
    }
    if (state.activeTab === "developing") {
      return !item.is_clear_trend && !item.is_spike_trap && item.score >= 55;
    }
    if (state.activeTab === "all") {
      return !onlyClear || item.is_clear_trend;
    }
    return true;
  });

  list.sort((a, b) => {
    if (state.sort === "adx") return b.adx - a.adx || b.score - a.score;
    if (state.sort === "volume") return b.volume_24h - a.volume_24h;
    if (state.sort === "change") return Math.abs(b.price_change_24h) - Math.abs(a.price_change_24h);
    return (
      (b.is_clear_trend ? 1 : 0) - (a.is_clear_trend ? 1 : 0) ||
      b.score - a.score ||
      b.volume_24h - a.volume_24h
    );
  });

  return list;
}

function renderCoinList() {
  const container = el("coinList");
  const filtered = getFilteredItems();

  if (state.items.length === 0) {
    container.innerHTML = `<div class="empty-state">Seçili kriterlere uygun coin bulunamadı. Minimum hacmi düşürüp tekrar tarayabilirsiniz.</div>`;
    return;
  }

  if (filtered.length === 0) {
    container.innerHTML = `<div class="empty-state">Bu filtrede eşleşen coin yok. <strong>"Gelişen"</strong> veya <strong>"Tümü"</strong> sekmesine geçebilir ya da <strong>"Sadece Net Trendler"</strong> filtresini kapatabilirsiniz.</div>`;
    return;
  }

  container.innerHTML = "";

  filtered.forEach((item) => {
    const isExpanded = state.expandedSymbol === item.symbol;
    const row = document.createElement("div");
    row.className = `coin-row${isExpanded ? " expanded" : ""}`;

    const chg = item.price_change_24h;
    const chgClass = chg >= 0 ? "chg-pos" : "chg-neg";
    const chgSign = chg >= 0 ? "+" : "";
    const tf = item.timeframe || state.timeframe;
    const htfLbl = item.htf_label || HTF_LABELS[tf] || "1H";
    const goUrl = item.chart_url || buildGoChartingUrl(item.exchange, item.symbol, tf);
    const tvUrl = item.tradingview_url || buildTradingViewUrl(item.exchange, item.symbol, tf);

    row.innerHTML = `
      <div class="coin-summary" data-symbol="${item.symbol}">
        <div class="symbol-cell">
          <span class="symbol-name">${item.symbol}</span>
          <span class="symbol-sub">${item.direction === "UP" ? "▲ Yükseliş Eğilimi" : "▼ Düşüş Eğilimi"}</span>
        </div>

        <div>
          <span class="badge ${badgeClassForItem(item)}">${item.verdict}</span>
        </div>

        <div class="score-cell">
          <span class="score-num">${item.score}<span class="muted">/100</span></span>
          <div class="mini-bar">
            <span style="width:${item.score}%; background:${scoreColor(item.score)}"></span>
          </div>
        </div>

        <div>
          <div class="price-main">${formatPrice(item.price)}</div>
          <div class="${chgClass}">${chgSign}${chg.toFixed(2)}%</div>
        </div>

        <div class="price-main">${formatVolume(item.volume_24h)}</div>

        <div><span class="muted" style="color:var(--text);font-weight:600">${item.structure_label}</span></div>

        <div>
          <span class="badge ${htfBadgeClass(item.htf_status)}">${htfLbl} ${item.htf_status}</span>
        </div>

        <div>
          <div style="font-weight:600">${item.adx.toFixed(1)}</div>
          <div class="muted">RSI ${item.rsi.toFixed(1)}</div>
        </div>

        <div>
          <span class="stage-pill ${stageClass(item.stage_key)}">${item.stage_label}</span>
        </div>

        <div class="row-actions">
          <a class="btn btn-outline btn-xs" href="${goUrl}" target="_blank" rel="noopener noreferrer" title="GoCharting Bybit Futures (${tf})" onclick="event.stopPropagation()">GC ${tf}</a>
          <a class="btn btn-outline btn-xs" href="${tvUrl}" target="_blank" rel="noopener noreferrer" title="TradingView (${tf})" onclick="event.stopPropagation()">TV ${tf}</a>
          <button type="button" class="btn btn-outline btn-xs calc-fill-btn" data-symbol="${item.symbol}">Hesapla</button>
        </div>
      </div>
    `;

    if (isExpanded) {
      const detail = document.createElement("div");
      detail.className = "coin-detail";
      detail.innerHTML = buildDetailHtml(item);
      row.appendChild(detail);
    }

    container.appendChild(row);

    if (isExpanded) {
      const canvas = row.querySelector(".chart-canvas");
      const tooltipEl = row.querySelector(".chart-tooltip");
      if (canvas) {
        requestAnimationFrame(() => drawCandleChart(canvas, item, tooltipEl));
      }
    }
  });
}

function formatCandleTime(tsMs) {
  if (!tsMs) return "—";
  return new Date(tsMs).toLocaleString("tr-TR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function buildGuideHtml(item) {
  const g = item.guide;
  if (!g) return "";

  const statusCls = g.status === "ready" ? "ready" : g.status === "forming" ? "forming" : "caution";
  const bState = g.point_b.is_forming ? "Oluşuyor (son mumlar)" : "Teyitli tepe/dip";
  const stopBtn = g.invalidation_broken
    ? ""
    : `<button type="button" class="btn btn-outline btn-xs guide-stop-btn" data-symbol="${item.symbol}">SL / TP1 Hesapla</button>`;

  return `
    <div class="guide-card guide-${statusCls}">
      <div class="guide-header">
        <div class="guide-title-wrap">
          <span class="guide-title">Yapı &amp; Çekim Noktası Rehberi (A → B)</span>
          <span class="guide-pill ${statusCls}">${g.status_label}</span>
          <span class="muted">${g.action_bias}</span>
        </div>
        <div>${stopBtn}</div>
      </div>
      <div class="guide-grid">
        <div class="guide-cell">
          <span class="guide-cell-label">Çekim Yönü</span>
          <strong class="guide-cell-main">${g.draw_direction}</strong>
          <span class="guide-cell-sub">${g.bos_confirmed ? "Kırılım (BOS) teyitli" : "Mevcut ana dalga"}</span>
        </div>
        <div class="guide-cell">
          <span class="guide-cell-label">${g.point_a.label}</span>
          <strong class="guide-cell-main">${formatPrice(g.point_a.price)}</strong>
          <span class="guide-cell-sub">${formatCandleTime(g.point_a.time)} · ${g.point_a.wick}</span>
        </div>
        <div class="guide-cell">
          <span class="guide-cell-label">${g.point_b.label}</span>
          <strong class="guide-cell-main">${formatPrice(g.point_b.price)}</strong>
          <span class="guide-cell-sub">${formatCandleTime(g.point_b.time)} · ${bState}</span>
        </div>
        <div class="guide-cell">
          <span class="guide-cell-label">Yapı Bozulma (Invalidation)</span>
          <strong class="guide-cell-main" style="color:${g.invalidation_broken ? "var(--down)" : "#fbbf24"}">${formatPrice(g.invalidation_price)}</strong>
          <span class="guide-cell-sub">Dalga: %${g.leg_pct.toFixed(2)} (${g.leg_bars} mum)</span>
        </div>
      </div>
      <div class="guide-plan-grid">
        <div class="guide-cell sl-cell">
          <span class="guide-cell-label">Stop-Loss (SL)</span>
          <strong class="guide-cell-main sl-val">${formatPrice(g.sl_price)}</strong>
          <span class="guide-cell-sub">-%${g.sl_pct.toFixed(2)} · A fitili + ATR payı</span>
        </div>
        <div class="guide-cell tp-cell">
          <span class="guide-cell-label">Hedef 1 (TP1)</span>
          <strong class="guide-cell-main tp-val">${formatPrice(g.tp1_price)}</strong>
          <span class="guide-cell-sub">+%${g.tp1_pct.toFixed(2)} · 1:${g.rr1.toFixed(2)} R · ${g.tp1_label}</span>
        </div>
        <div class="guide-cell tp-cell">
          <span class="guide-cell-label">Hedef 2 (TP2)</span>
          <strong class="guide-cell-main tp-val">${formatPrice(g.tp2_price)}</strong>
          <span class="guide-cell-sub">+%${g.tp2_pct.toFixed(2)} · 1:${g.rr2.toFixed(2)} R · ${g.tp2_label}</span>
        </div>
      </div>
      <p class="guide-advice">${g.advice}</p>
    </div>
  `;
}

function buildDetailHtml(item) {
  const alertHtml = item.spike_reason
    ? `<div class="trap-alert">⚠ Filtre Uyarısı: ${item.spike_reason}</div>`
    : "";
  const guideHtml = buildGuideHtml(item);

  const varsHtml = item.variables
    .map((v) => {
      const pct = Math.round((v.score / Math.max(v.max, 1)) * 100);
      return `
        <div class="var-card">
          <div class="var-head">
            <span class="var-name">${v.name}</span>
            <span class="var-score ${v.status}">${v.score}/${v.max}</span>
          </div>
          <div class="var-bar">
            <span style="width:${pct}%; background:${varBarColor(v.status)}"></span>
          </div>
          <p class="var-detail">${v.detail}</p>
        </div>
      `;
    })
    .join("");

  return `
    ${alertHtml}
    ${guideHtml}
    <div class="detail-grid">
      <div class="variables-grid">
        ${varsHtml}
      </div>
      <div class="chart-box">
        <div class="chart-head">
          <span class="chart-title">${item.symbol} — Son 76 Mum (${item.timeframe || state.timeframe}) &amp; EMA Dizilimi</span>
          <div class="chart-legend">
            <span class="legend-item"><span class="dot" style="background:#38bdf8"></span>EMA 20</span>
            <span class="legend-item"><span class="dot" style="background:#f59e0b"></span>EMA 50</span>
            <span class="legend-item"><span class="dot" style="background:#c084fc"></span>EMA 200</span>
            <span class="legend-item"><span class="dot" style="background:#e2e8f0"></span>A→B Yapı</span>
          </div>
        </div>
        <div class="chart-wrap">
          <canvas class="chart-canvas"></canvas>
        </div>
        <div class="chart-tooltip">Fiyat ve EMA değerlerini görmek için grafik üzerinde gezinin (Fibonacci çizimi içermez).</div>
      </div>
    </div>
  `;
}

function drawCandleChart(canvas, item, tooltipEl) {
  const candles = item.chart || [];
  if (!candles.length) return;

  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const width = Math.max(300, rect.width);
  const height = Math.max(220, rect.height);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);

  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);

  const padL = 10;
  const padR = 72;
  const padT = 14;
  const padB = 22;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  let minP = Infinity;
  let maxP = -Infinity;
  candles.forEach((c) => {
    minP = Math.min(minP, c.l, c.ema20, c.ema50, c.ema200);
    maxP = Math.max(maxP, c.h, c.ema20, c.ema50, c.ema200);
  });
  if (item.guide && item.guide.valid) {
    if (item.guide.sl_price > 0) minP = Math.min(minP, item.guide.sl_price);
    if (item.guide.tp1_price > 0) maxP = Math.max(maxP, item.guide.tp1_price);
    if (item.guide.sl_price > 0) maxP = Math.max(maxP, item.guide.sl_price);
    if (item.guide.tp1_price > 0) minP = Math.min(minP, item.guide.tp1_price);
  }
  const span = Math.max(maxP - minP, minP * 0.002, 1e-9);
  minP -= span * 0.06;
  maxP += span * 0.06;

  const yOf = (p) => padT + ((maxP - p) / (maxP - minP)) * plotH;
  const stepX = plotW / candles.length;
  const candleW = Math.max(2, Math.min(8, stepX * 0.65));
  const xOf = (idx) => padL + idx * stepX + stepX / 2;

  function paint(hoverIdx = -1) {
    ctx.clearRect(0, 0, width, height);

    // Background grid + right axis prices
    ctx.strokeStyle = "rgba(148, 163, 184, 0.12)";
    ctx.fillStyle = "#93a3bc";
    ctx.font = "11px Inter, sans-serif";
    ctx.lineWidth = 1;

    const gridRows = 4;
    for (let g = 0; g <= gridRows; g++) {
      const py = padT + (plotH * g) / gridRows;
      const pVal = maxP - ((maxP - minP) * g) / gridRows;
      ctx.beginPath();
      ctx.moveTo(padL, py);
      ctx.lineTo(width - padR, py);
      ctx.stroke();
      ctx.fillText(formatPrice(pVal), width - padR + 6, py + 4);
    }

    // Candles
    candles.forEach((c, i) => {
      const cx = xOf(i);
      const isUp = c.c >= c.o;
      const color = isUp ? "#10b981" : "#ef4444";

      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx, yOf(c.h));
      ctx.lineTo(cx, yOf(c.l));
      ctx.stroke();

      const top = yOf(Math.max(c.o, c.c));
      const bot = yOf(Math.min(c.o, c.c));
      const bodyH = Math.max(1.5, bot - top);
      ctx.fillStyle = color;
      ctx.fillRect(cx - candleW / 2, top, candleW, bodyH);
    });

    // EMAs
    const drawEmaLine = (key, color) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      candles.forEach((c, i) => {
        const x = xOf(i);
        const y = yOf(c[key]);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    };
    drawEmaLine("ema200", "#c084fc");
    drawEmaLine("ema50", "#f59e0b");
    drawEmaLine("ema20", "#38bdf8");

    // Structural A -> B guide overlay (no Fibonacci lines)
    const g = item.guide;
    if (g && g.point_a && g.point_b) {
      const idxA = Math.max(0, Math.min(candles.length - 1, g.point_a.index));
      const idxB = Math.max(0, Math.min(candles.length - 1, g.point_b.index));
      const xA = xOf(idxA);
      const yA = yOf(g.point_a.price);
      const xB = xOf(idxB);
      const yB = yOf(g.point_b.price);
      const bColor = g.direction === "UP" ? "#10b981" : "#ef4444";

      // Invalidation horizontal level at A
      ctx.save();
      ctx.strokeStyle = "rgba(245, 158, 11, 0.55)";
      ctx.lineWidth = 1;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(padL, yA);
      ctx.lineTo(width - padR, yA);
      ctx.stroke();
      ctx.fillStyle = "#fbbf24";
      ctx.font = "600 10.5px Inter, sans-serif";
      const invY = Math.max(padT + 11, Math.min(padT + plotH - 4, yA - 4));
      ctx.fillText("Invalidation (A)", padL + 4, invY);

      // Dotted line A -> B
      ctx.strokeStyle = "rgba(226, 232, 240, 0.78)";
      ctx.lineWidth = 1.6;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(xA, yA);
      ctx.lineTo(xB, yB);
      ctx.stroke();
      ctx.setLineDash([]);

      // Arrowhead at B
      const angle = Math.atan2(yB - yA, xB - xA);
      const headLen = 7;
      ctx.fillStyle = "rgba(226, 232, 240, 0.9)";
      ctx.beginPath();
      ctx.moveTo(xB, yB);
      ctx.lineTo(xB - headLen * Math.cos(angle - Math.PI / 6), yB - headLen * Math.sin(angle - Math.PI / 6));
      ctx.lineTo(xB - headLen * Math.cos(angle + Math.PI / 6), yB - headLen * Math.sin(angle + Math.PI / 6));
      ctx.closePath();
      ctx.fill();

      const drawBadge = (bx, by, letter, bgColor, offsetDir) => {
        const clampedY = Math.max(padT + 10, Math.min(padT + plotH - 10, by + offsetDir * 12));
        ctx.fillStyle = bgColor;
        ctx.beginPath();
        ctx.arc(bx, clampedY, 9, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = "#0b0f17";
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.fillStyle = "#0b0f17";
        ctx.font = "800 10.5px Inter, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(letter, bx, clampedY + 0.5);
      };

      drawBadge(xA, yA, "A", "#f59e0b", g.direction === "UP" ? 1 : -1);
      drawBadge(xB, yB, "B", bColor, g.direction === "UP" ? -1 : 1);

      if (g.valid && g.sl_price > 0 && g.tp1_price > 0) {
        const ySL = yOf(g.sl_price);
        const yTP1 = yOf(g.tp1_price);
        ctx.setLineDash([4, 4]);
        ctx.lineWidth = 1.1;

        ctx.strokeStyle = "rgba(239, 68, 68, 0.65)";
        ctx.beginPath();
        ctx.moveTo(padL, ySL);
        ctx.lineTo(width - padR, ySL);
        ctx.stroke();

        ctx.strokeStyle = "rgba(16, 185, 129, 0.65)";
        ctx.beginPath();
        ctx.moveTo(padL, yTP1);
        ctx.lineTo(width - padR, yTP1);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.font = "700 10.5px Inter, sans-serif";
        ctx.textAlign = "right";
        ctx.textBaseline = "bottom";
        ctx.fillStyle = "#f87171";
        ctx.fillText(`SL ${formatPrice(g.sl_price)}`, width - padR - 6, Math.max(padT + 12, Math.min(padT + plotH - 2, ySL - 2)));
        ctx.fillStyle = "#34d399";
        ctx.fillText(`TP1 ${formatPrice(g.tp1_price)}`, width - padR - 6, Math.max(padT + 12, Math.min(padT + plotH - 2, yTP1 - 2)));
      }
      ctx.restore();
    }

    if (hoverIdx >= 0 && hoverIdx < candles.length) {
      const hx = xOf(hoverIdx);
      const hc = candles[hoverIdx];
      const hy = yOf(hc.c);
      ctx.strokeStyle = "rgba(226, 232, 240, 0.45)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, padT + plotH);
      ctx.moveTo(padL, hy);
      ctx.lineTo(width - padR, hy);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  paint(-1);

  canvas.onmousemove = (evt) => {
    const r = canvas.getBoundingClientRect();
    const mx = evt.clientX - r.left;
    const idx = Math.max(0, Math.min(candles.length - 1, Math.floor((mx - padL) / stepX)));
    paint(idx);
    const c = candles[idx];
    const timeStr = new Date(c.t).toLocaleString("tr-TR", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
    if (tooltipEl) {
      tooltipEl.textContent = `${timeStr} | Açılış:${formatPrice(c.o)} Yüksek:${formatPrice(c.h)} Düşük:${formatPrice(c.l)} Kapanış:${formatPrice(c.c)} | EMA20:${formatPrice(c.ema20)} EMA50:${formatPrice(c.ema50)}`;
    }
  };

  canvas.onmouseleave = () => {
    paint(-1);
    if (tooltipEl) {
      tooltipEl.textContent = "Fiyat ve EMA değerlerini görmek için grafik üzerinde gezinin (Fibonacci çizimi içermez).";
    }
  };
}

/* Risk Calculator (Item 4) */
function loadCalcPrefs() {
  try {
    const saved = JSON.parse(localStorage.getItem("ktr_calc_prefs") || "{}");
    if (saved.bankroll) el("calcBankroll").value = saved.bankroll;
    if (saved.riskPct) el("calcRiskPct").value = saved.riskPct;
    if (saved.leverage) el("calcLeverage").value = saved.leverage;
    if (saved.fee) el("calcFee").value = saved.fee;
  } catch {
    // ignore storage errors
  }
  el("leverageValueLabel").textContent = `${el("calcLeverage").value}x`;
}

function saveCalcPrefs() {
  try {
    localStorage.setItem(
      "ktr_calc_prefs",
      JSON.stringify({
        bankroll: el("calcBankroll").value,
        riskPct: el("calcRiskPct").value,
        leverage: el("calcLeverage").value,
        fee: el("calcFee").value,
      })
    );
  } catch {
    // ignore
  }
}

function setCalcDirection(dir) {
  state.calcDirection = dir;
  el("dirLongBtn").classList.toggle("active-long", dir === "LONG");
  el("dirShortBtn").classList.toggle("active-short", dir === "SHORT");
  updateRiskCalculation();
}

function populateCalculatorFromItem(symbol) {
  const item = state.items.find((x) => x.symbol === symbol);
  if (!item) return;

  state.calcSymbol = item.symbol;
  const dir = item.direction === "UP" ? "LONG" : "SHORT";
  setCalcDirection(dir);

  const entry = item.price;
  const stopDist = Math.max(item.atr * 1.6, entry * 0.008);
  const stop = dir === "LONG" ? Math.max(entry * 0.0001, entry - stopDist) : entry + stopDist;
  const tp = dir === "LONG" ? entry + stopDist * 2.0 : Math.max(entry * 0.0001, entry - stopDist * 2.0);

  const decs = entry >= 100 ? 2 : entry >= 1 ? 4 : 6;
  el("calcEntry").value = entry.toFixed(decs);
  el("calcStop").value = stop.toFixed(decs);
  el("calcTp").value = tp.toFixed(decs);
  el("calcSymbolHint").textContent = `${item.symbol} (${dir}) yüklendi — Stop ve TP'yi kendi Fib planınıza göre düzenleyin`;

  el("workspaceGrid")?.classList.remove("calc-closed");
  document.querySelector(".workspace-grid").classList.remove("calc-closed");
  updateRiskCalculation();
}

function populateCalculatorFromGuide(symbol) {
  const item = state.items.find((x) => x.symbol === symbol);
  if (!item || !item.guide) return;

  const g = item.guide;
  const dir = g.direction === "UP" ? "LONG" : "SHORT";
  state.calcSymbol = item.symbol;
  setCalcDirection(dir);

  const entry = g.entry_ref || item.price;
  const stop = g.sl_price || g.invalidation_price;
  const tp = g.tp1_price || (dir === "LONG" ? entry + Math.abs(entry - stop) * 2.0 : Math.max(entry * 0.0001, entry - Math.abs(entry - stop) * 2.0));
  const decs = entry >= 100 ? 2 : entry >= 1 ? 4 : 6;

  el("calcEntry").value = entry.toFixed(decs);
  el("calcStop").value = stop.toFixed(decs);
  el("calcTp").value = tp.toFixed(decs);
  el("calcSymbolHint").textContent = `${item.symbol} (${dir}) — SL (${formatPrice(stop)}) & TP1 (${formatPrice(tp)}) yüklendi`;

  document.querySelector(".workspace-grid").classList.remove("calc-closed");
  updateRiskCalculation();
}

function updateRiskCalculation() {
  saveCalcPrefs();
  const bankroll = parseFloat(el("calcBankroll").value);
  const riskPct = parseFloat(el("calcRiskPct").value);
  const entry = parseFloat(el("calcEntry").value);
  const stop = parseFloat(el("calcStop").value);
  const tp = parseFloat(el("calcTp").value);
  const leverage = parseFloat(el("calcLeverage").value);
  const feeSidePct = parseFloat(el("calcFee").value) || 0;

  el("leverageValueLabel").textContent = `${leverage}x`;

  const alertsEl = el("calcAlerts");
  alertsEl.innerHTML = "";
  const alerts = [];

  if (riskPct > 3) {
    alerts.push({
      danger: riskPct > 5,
      text: `Risk %${riskPct.toFixed(1)} yüksek! Küçük kasada ardışık birkaç stop ciddi erimeye yol açar (%1–%2 önerilir).`,
    });
  }

  const resetResults = () => {
    ["resMaxLoss", "resPosition", "resQty", "resMargin", "resStopDist", "resFees", "resRR", "resProfit"].forEach(
      (id) => (el(id).textContent = "—")
    );
  };

  if (!(bankroll > 0) || !(riskPct > 0) || !(entry > 0) || !(stop > 0)) {
    resetResults();
    renderCalcAlerts(alerts);
    return;
  }

  if (state.calcDirection === "LONG" && stop >= entry) {
    alerts.push({ danger: true, text: "LONG işlemde Stop fiyatı Giriş fiyatından küçük olmalıdır." });
    resetResults();
    renderCalcAlerts(alerts);
    return;
  }
  if (state.calcDirection === "SHORT" && stop <= entry) {
    alerts.push({ danger: true, text: "SHORT işlemde Stop fiyatı Giriş fiyatından büyük olmalıdır." });
    resetResults();
    renderCalcAlerts(alerts);
    return;
  }

  const stopRatio = Math.abs(entry - stop) / entry;
  const roundTripFeeRatio = (2 * feeSidePct) / 100;
  const riskBudget = bankroll * (riskPct / 100);
  const effectiveLossRatio = stopRatio + roundTripFeeRatio;
  const positionUsdt = riskBudget / effectiveLossRatio;
  const qty = positionUsdt / entry;
  const marginUsdt = positionUsdt / leverage;
  const feesUsdt = positionUsdt * roundTripFeeRatio;
  const feesBankrollPct = (feesUsdt / bankroll) * 100;

  const estLiqPct = 100 / leverage;
  if (stopRatio * 100 >= estLiqPct * 0.8) {
    alerts.push({
      danger: true,
      text: `${leverage}x kaldıraçta likidasyon mesafesi (~%${estLiqPct.toFixed(1)}) stop mesafesine (%${(stopRatio * 100).toFixed(2)}) çok yakın! Kaldıracı düşürün.`,
    });
  }
  if (marginUsdt > bankroll) {
    alerts.push({
      danger: true,
      text: `Gerekli marjin ($${marginUsdt.toFixed(2)}) kasanızı ($${bankroll.toFixed(2)}) aşıyor. Stop mesafesini genişletiyorsanız risk/kaldıraç ayarını kontrol edin.`,
    });
  }
  if (feesBankrollPct > riskPct * 0.35) {
    alerts.push({
      danger: false,
      text: `Komisyon yükü ($${feesUsdt.toFixed(2)}) bu işlemin risk bütçesinin büyük kısmını tüketiyor (çok dar stop).`,
    });
  }

  el("resMaxLoss").textContent = `-$${riskBudget.toFixed(2)} (%${riskPct.toFixed(2)})`;
  el("resPosition").textContent = `$${positionUsdt.toFixed(2)}`;
  el("resQty").textContent = `${qty >= 10 ? qty.toFixed(2) : qty.toFixed(4)} adet`;
  el("resMargin").textContent = `$${marginUsdt.toFixed(2)} (${leverage}x)`;
  el("resStopDist").textContent = `%${(stopRatio * 100).toFixed(2)}`;
  el("resFees").textContent = `$${feesUsdt.toFixed(2)} (kasanın %${feesBankrollPct.toFixed(2)}'i)`;

  let rrText = "TP girilmedi";
  let profitText = "—";
  if (tp > 0) {
    const tpValid =
      (state.calcDirection === "LONG" && tp > entry) ||
      (state.calcDirection === "SHORT" && tp < entry);
    if (tpValid) {
      const tpRatio = Math.abs(tp - entry) / entry;
      const netProfit = positionUsdt * tpRatio - feesUsdt;
      const rr = netProfit / riskBudget;
      rrText = `1 : ${rr.toFixed(2)}`;
      profitText = `+$${netProfit.toFixed(2)} (+%${((netProfit / bankroll) * 100).toFixed(2)})`;
    } else {
      rrText = "TP yönle uyumsuz";
    }
  }
  el("resRR").textContent = rrText;
  el("resProfit").textContent = profitText;
  renderCalcAlerts(alerts);
}

function renderCalcAlerts(alerts) {
  const alertsEl = el("calcAlerts");
  alertsEl.innerHTML = alerts
    .map((a) => `<div class="calc-alert${a.danger ? " danger" : ""}">${a.text}</div>`)
    .join("");
}

function setupEvents() {
  el("tfSelector").addEventListener("click", (e) => {
    const btn = e.target.closest(".tf-btn");
    if (!btn) return;
    const newTf = btn.dataset.tf;
    if (!newTf || newTf === state.timeframe) return;
    state.timeframe = newTf;
    state.expandedSymbol = null;
    syncTimeframeUI();
    runScan(false);
  });

  el("scanNowBtn").addEventListener("click", () => runScan(true));
  el("exchangeSelect").addEventListener("change", () => runScan(false));
  el("minVolumeSelect").addEventListener("change", () => runScan(false));
  el("limitSelect").addEventListener("change", () => runScan(false));

  el("autoRefreshSelect").addEventListener("change", () => {
    if (state.autoRefreshTimer) {
      clearInterval(state.autoRefreshTimer);
      state.autoRefreshTimer = null;
    }
    const sec = parseInt(el("autoRefreshSelect").value, 10);
    if (sec > 0) {
      state.autoRefreshTimer = setInterval(() => runScan(true), sec * 1000);
    }
  });

  el("onlyClearToggle").addEventListener("change", () => {
    if (el("onlyClearToggle").checked && ["developing", "traps", "all"].includes(state.activeTab)) {
      state.activeTab = "clear";
      syncTabActiveUI();
    }
    renderCoinList();
  });

  el("hideTrapsToggle").addEventListener("change", renderCoinList);
  el("requireHtfToggle").addEventListener("change", renderCoinList);
  el("searchInput").addEventListener("input", (e) => {
    state.search = e.target.value;
    renderCoinList();
  });
  el("sortSelect").addEventListener("change", (e) => {
    state.sort = e.target.value;
    renderCoinList();
  });

  el("filterTabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".tab");
    if (!btn) return;
    state.activeTab = btn.dataset.tab;
    if (["developing", "traps", "all"].includes(state.activeTab)) {
      el("onlyClearToggle").checked = false;
    } else if (state.activeTab === "clear") {
      el("onlyClearToggle").checked = true;
    }
    syncTabActiveUI();
    renderCoinList();
  });

  el("coinList").addEventListener("click", (e) => {
    const guideStopBtn = e.target.closest(".guide-stop-btn");
    if (guideStopBtn) {
      e.stopPropagation();
      populateCalculatorFromGuide(guideStopBtn.dataset.symbol);
      return;
    }
    const calcBtn = e.target.closest(".calc-fill-btn");
    if (calcBtn) {
      e.stopPropagation();
      populateCalculatorFromItem(calcBtn.dataset.symbol);
      return;
    }
    const summary = e.target.closest(".coin-summary");
    if (summary) {
      const sym = summary.dataset.symbol;
      state.expandedSymbol = state.expandedSymbol === sym ? null : sym;
      renderCoinList();
    }
  });

  // Calculator toggle & inputs
  const grid = document.querySelector(".workspace-grid");
  el("toggleCalcBtn").addEventListener("click", () => {
    grid.classList.toggle("calc-closed");
  });
  el("closeCalcBtn").addEventListener("click", () => {
    grid.classList.add("calc-closed");
  });

  el("dirLongBtn").addEventListener("click", () => setCalcDirection("LONG"));
  el("dirShortBtn").addEventListener("click", () => setCalcDirection("SHORT"));

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      el("calcRiskPct").value = btn.dataset.risk;
      updateRiskCalculation();
    });
  });

  ["calcBankroll", "calcRiskPct", "calcEntry", "calcStop", "calcTp", "calcFee", "calcLeverage"].forEach(
    (id) => {
      el(id).addEventListener("input", updateRiskCalculation);
    }
  );
}

function syncTabActiveUI() {
  document.querySelectorAll("#filterTabs .tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === state.activeTab);
  });
}

function syncTimeframeUI() {
  const htfLbl = HTF_LABELS[state.timeframe] || "1H";
  document.querySelectorAll("#tfSelector .tf-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tf === state.timeframe);
  });
  el("brandTfBadge").textContent = state.timeframe;
  el("htfToggleText").textContent = `${htfLbl} Uyumu Şart`;
  el("htfColHeader").textContent = htfLbl;
}

document.addEventListener("DOMContentLoaded", () => {
  loadCalcPrefs();
  setupEvents();
  syncTimeframeUI();
  updateRiskCalculation();
  runScan(false);
});
