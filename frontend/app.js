const $ = (selector) => document.querySelector(selector);

const els = {
  statusDot: $("#statusDot"),
  statusText: $("#statusText"),
  pauseBtn: $("#pauseBtn"),
  resetBtn: $("#resetBtn"),
  quantityInput: $("#quantityInput"),
  marketBuyBtn: $("#marketBuyBtn"),
  marketSellBtn: $("#marketSellBtn"),
  limitSideInput: $("#limitSideInput"),
  limitPriceInput: $("#limitPriceInput"),
  limitSubmitBtn: $("#limitSubmitBtn"),
  midMetric: $("#midMetric"),
  spreadMetric: $("#spreadMetric"),
  microMetric: $("#microMetric"),
  imbalanceMetric: $("#imbalanceMetric"),
  vwapMetric: $("#vwapMetric"),
  openOrders: $("#openOrders"),
  asks: $("#asks"),
  bids: $("#bids"),
  bestAsk: $("#bestAsk"),
  bestBid: $("#bestBid"),
  insideSpread: $("#insideSpread"),
  priceCanvas: $("#priceCanvas"),
  tickLabel: $("#tickLabel"),
  buyImpact: $("#buyImpact"),
  sellImpact: $("#sellImpact"),
  tradeTape: $("#tradeTape"),
  events: $("#events"),
  lastTrade: $("#lastTrade"),
};

let socket = null;
let latest = null;
let reconnectTimer = null;

const money = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});
const integer = new Intl.NumberFormat("en-US");

function connect() {
  clearTimeout(reconnectTimer);
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  socket = new WebSocket(`${protocol}//${location.host}/ws/book`);
  setStatus("Connecting", "pending");

  socket.addEventListener("open", () => setStatus("Live", "live"));
  socket.addEventListener("message", (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "snapshot") {
      latest = payload;
      render(payload);
    }
  });
  socket.addEventListener("close", () => {
    setStatus("Reconnecting", "offline");
    reconnectTimer = setTimeout(connect, 900);
  });
  socket.addEventListener("error", () => setStatus("Connection issue", "offline"));
}

function setStatus(text, state) {
  els.statusText.textContent = text;
  els.statusDot.className = "dot";
  if (state === "live") els.statusDot.classList.add("live");
  if (state === "offline") els.statusDot.classList.add("offline");
}

function send(action) {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  socket.send(JSON.stringify(action));
}

function quantity() {
  return Math.max(10, Number.parseInt(els.quantityInput.value || "100", 10));
}

function render(snapshot) {
  const { metrics, book, impact } = snapshot;
  els.pauseBtn.textContent = snapshot.running ? "Pause" : "Resume";
  els.tickLabel.textContent = `Tick ${snapshot.tick}`;
  els.openOrders.textContent = `${integer.format(snapshot.open_orders)} open orders`;

  els.midMetric.textContent = formatMoney(metrics.mid);
  els.spreadMetric.textContent = formatMoney(metrics.spread);
  els.microMetric.textContent = formatMoney(metrics.microprice);
  els.imbalanceMetric.textContent = formatPercent(metrics.imbalance);
  els.vwapMetric.textContent = formatMoney(metrics.vwap_recent);
  els.bestAsk.textContent = metrics.best_ask ? `Ask ${formatMoney(metrics.best_ask)}` : "--";
  els.bestBid.textContent = metrics.best_bid ? `Bid ${formatMoney(metrics.best_bid)}` : "--";
  els.insideSpread.textContent = metrics.spread ? `${formatMoney(metrics.spread)} spread` : "No market";

  if (metrics.best_bid && metrics.best_ask) {
    const passiveBuy = Math.max(0.01, metrics.best_bid - 0.01);
    const passiveSell = metrics.best_ask + 0.01;
    els.limitPriceInput.value = money.format(
      els.limitSideInput.value === "buy" ? passiveBuy : passiveSell,
    );
  }

  renderBook(els.asks, book.asks.slice().reverse(), "ask");
  renderBook(els.bids, book.bids, "bid");
  renderChart(snapshot.history);
  renderImpact(impact);
  renderTrades(snapshot.trades);
  renderEvents(snapshot.events);
}

function renderBook(container, levels, side) {
  const maxQty = Math.max(1, ...levels.map((level) => level.quantity));
  container.innerHTML = levels
    .map((level) => {
      const width = Math.max(4, (level.quantity / maxQty) * 100);
      const priceClass = side === "ask" ? "priceAsk" : "priceBid";
      return `
        <div class="level ${side}" style="--bar-width: ${width}%">
          <span class="${priceClass}">${formatMoney(level.price)}</span>
          <span>${integer.format(level.quantity)}</span>
          <span>${integer.format(level.orders)}</span>
        </div>
      `;
    })
    .join("");
}

function renderChart(history) {
  const canvas = els.priceCanvas;
  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * dpr);
  canvas.height = Math.floor(rect.height * dpr);
  ctx.scale(dpr, dpr);

  const width = rect.width;
  const height = rect.height;
  ctx.clearRect(0, 0, width, height);

  ctx.fillStyle = "#111318";
  ctx.fillRect(0, 0, width, height);
  drawGrid(ctx, width, height);

  if (!history || history.length < 2) return;
  const mids = history.map((point) => point.mid);
  const min = Math.min(...mids);
  const max = Math.max(...mids);
  const pad = Math.max(0.01, (max - min) * 0.18);
  const yMin = min - pad;
  const yMax = max + pad;

  const x = (index) => 18 + (index / Math.max(1, history.length - 1)) * (width - 36);
  const y = (value) => height - 22 - ((value - yMin) / (yMax - yMin || 1)) * (height - 46);

  ctx.lineWidth = 2;
  ctx.strokeStyle = "#55c7d9";
  ctx.beginPath();
  history.forEach((point, index) => {
    const px = x(index);
    const py = y(point.mid);
    if (index === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  });
  ctx.stroke();

  ctx.fillStyle = "#f0b84a";
  const last = history[history.length - 1];
  ctx.beginPath();
  ctx.arc(x(history.length - 1), y(last.mid), 4, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = "#9ca3ad";
  ctx.font = "12px Inter, system-ui, sans-serif";
  ctx.fillText(`${formatMoney(yMax)}`, 18, 18);
  ctx.fillText(`${formatMoney(yMin)}`, 18, height - 8);
}

function drawGrid(ctx, width, height) {
  ctx.strokeStyle = "#242832";
  ctx.lineWidth = 1;
  for (let i = 1; i < 5; i += 1) {
    const y = (height / 5) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }
}

function renderImpact(impact) {
  els.buyImpact.textContent = impact?.buy?.slippage_bps == null
    ? "--"
    : `${impact.buy.slippage_bps.toFixed(2)} bps`;
  els.sellImpact.textContent = impact?.sell?.slippage_bps == null
    ? "--"
    : `${impact.sell.slippage_bps.toFixed(2)} bps`;
}

function renderTrades(trades) {
  els.lastTrade.textContent = trades?.[0]
    ? `${formatMoney(trades[0].price)} x ${integer.format(trades[0].quantity)}`
    : "--";
  els.tradeTape.innerHTML = (trades || [])
    .slice(0, 18)
    .map((trade) => {
      const sideClass = trade.aggressor_side === "buy" ? "sideBuy" : "sideSell";
      return `
        <div class="trade">
          <span class="${sideClass}">${trade.aggressor_side.toUpperCase()}</span>
          <strong>${formatMoney(trade.price)}</strong>
          <span>${integer.format(trade.quantity)}</span>
        </div>
      `;
    })
    .join("");
}

function renderEvents(events) {
  els.events.innerHTML = (events || [])
    .slice(0, 14)
    .map((event) => {
      const label = event.type === "trade" ? "fill" : event.type;
      const detail =
        event.type === "trade"
          ? `${formatMoney(event.price)} x ${integer.format(event.quantity)}`
          : `${event.status || ""} ${event.order_id || ""}`;
      return `
        <div class="event">
          <span>${label}</span>
          <strong>${detail}</strong>
          <span>t${event.tick}</span>
        </div>
      `;
    })
    .join("");
}

function formatMoney(value) {
  if (value == null || Number.isNaN(value)) return "--";
  return money.format(value);
}

function formatPercent(value) {
  if (value == null || Number.isNaN(value)) return "--";
  return `${(value * 100).toFixed(1)}%`;
}

els.pauseBtn.addEventListener("click", () => {
  send({ action: latest?.running ? "pause" : "resume" });
});
els.resetBtn.addEventListener("click", () => send({ action: "reset", seed: Date.now() % 100000 }));
els.marketBuyBtn.addEventListener("click", () => {
  send({ action: "market", side: "buy", quantity: quantity() });
});
els.marketSellBtn.addEventListener("click", () => {
  send({ action: "market", side: "sell", quantity: quantity() });
});
els.limitSubmitBtn.addEventListener("click", () => {
  send({
    action: "limit",
    side: els.limitSideInput.value,
    quantity: quantity(),
    price: Number.parseFloat(els.limitPriceInput.value),
    tif: "gtc",
  });
});
els.limitSideInput.addEventListener("change", () => {
  if (latest) render(latest);
});
window.addEventListener("resize", () => {
  if (latest) renderChart(latest.history);
});

connect();

