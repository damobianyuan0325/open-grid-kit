"use strict";

const $ = (id) => document.getElementById(id);
const en = new URLSearchParams(location.search).get("lang") === "en";
const t = (zh, english) => en ? english : zh;
const fmt = (value, places = 2) => Number(value).toFixed(places);
const sign = (n) => n > 0 ? "pos" : n < 0 ? "neg" : "";
const signed = (n) => (n > 0 ? "+" : "") + fmt(n);
const utc = (timestamp) => new Date(timestamp).toISOString().slice(11, 16);

if (en) {
  document.documentElement.lang = "en";
  document.querySelectorAll("[data-en]").forEach((e) => { e.textContent = e.dataset.en; });
  Object.assign($("language"), { href: "/", lang: "zh-CN", textContent: "中文" });
  $("flow").href = "/flow?lang=en";
  $("step").setAttribute("aria-label", "Replay progress");
  $("chart").setAttribute("aria-label", "Candlestick chart");
}
$("theme").onclick = () => {
  const light = document.documentElement.classList.toggle("light");
  $("theme").textContent = light ? t("暗色", "Dark") : t("亮色", "Light");
};

function tag(type, text, className) {
  const node = document.createElement(type);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function get(path) {
  const res = await fetch(path, { cache: "no-store" });
  if (!res.ok) throw Error("Unavailable");
  return res.json();
}

// Book and chart share a public snapshot. No ledger inputs depend on them.
let candles = [];
function draw() {
  const box = $("chart");
  box.replaceChildren();
  const width = box.clientWidth;
  const height = box.clientHeight;
  if (!candles.length || width < 100) return;
  const chart = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  chart.setAttribute("viewBox", [0, 0, width, height].join(" "));
  function add(kind, attrs, label = "") {
    const item = document.createElementNS(chart.namespaceURI, kind);
    Object.entries(attrs).forEach(([k, v]) => item.setAttribute(k, v));
    item.textContent = label;
    chart.append(item);
    return item;
  }
  const bottom = height - 24;
  const end = candles.at(-1)[0];
  const start = Math.max(candles[0][0], end - (width < 430 ? 35 : 71) * 300000);
  const shown = candles.filter((r) => r[0] >= start);
  const high = Math.max(...shown.map((r) => +r[2]));
  const low = Math.min(...shown.map((r) => +r[3]));
  const range = high - low || .01;
  const step = (width - 57) / ((end - start) / 300000 + 1);
  const y = (price) => 12 + (high - price) / range * (bottom - 12);
  for (let i = 0; i < 4; i++) {
    const price = high - i * range / 3;
    add("line", { x1: 0, y1: y(price), x2: width - 53, y2: y(price), stroke: "var(--line)" });
    add("text", { x: width, y: y(price) + 4, fill: "var(--dim)", "font-size": 11,
      "text-anchor": "end" }, fmt(price, 3));
    const stamp = start + Math.round((end - start) / 900000 * i) * 300000;
    if (i === 0 || end - start >= 900000) {
      add("text", { x: (width - 57) * i / 3, y: height - 2, fill: "var(--dim)",
        "font-size": 11, "text-anchor": ["start","middle","middle","end"][i] }, utc(stamp));
    }
  }
  shown.forEach(([at, open, high, low, close, vol]) => {
    const x = ((at - start) / 300000 + .5) * step;
    const color = +close >= +open ? "var(--up)" : "var(--down)";
    add("line", { x1:x, x2:x, y1:y(high), y2:y(low), stroke:color });
    const body = add("rect", { x:x - step * .32, y:Math.min(y(open), y(close)),
      width:step * .64, height:Math.max(1, Math.abs(y(open) - y(close))), fill:color });
    const title = document.createElementNS(chart.namespaceURI, "title");
    title.textContent = utc(at) + " UTC   O " + open + "   H " + high + "   L " + low +
      "   C " + close + "   V " + vol;
    body.append(title);
  });
  box.append(chart);
}
new ResizeObserver(draw).observe($("chart"));

let loading = false;
async function refresh() {
  if (loading || document.hidden) return;
  loading = true;
  try {
    const data = await get("/api/market");
    candles = data.candles;
    const real = data.source === "hyperliquid";
    $("source").textContent = real ? t("公开行情", "Public market") : t("虚构行情", "Synthetic");
    $("stamp").textContent = utc(data.time) + " UTC";
    const [, open, , , close] = candles.at(-1);
    $("last").textContent = fmt(close, 3);
    const delta = (close / open - 1) * 100;
    $("change").textContent = signed(delta) + "% · 5m";
    $("change").className = sign(delta);
    const maxSize = Math.max(...[...data.bids, ...data.asks].map((r) => +r[1]));
    for (const side of ["bids", "asks"]) {
      $(side).replaceChildren(...data[side].slice(0, 8).map(([price, size]) => {
        const row = tag("div", "", "line");
        row.style.setProperty("--width", 100 * size / maxSize + "%");
        row.append(tag("span", price, side === "bids" ? "pos" : "neg"), tag("span", size));
        return row;
      }));
    }
  } catch {
    candles = [];
    $("source").textContent = t("行情不可用，稍后重试", "Market unavailable · retrying");
    ["bids","asks","change","stamp","last"].forEach((id) => $(id).replaceChildren());
  } finally {
    loading = false;
    draw();
  }
}
refresh();
setInterval(refresh, 15000);
document.addEventListener("visibilitychange", refresh);

function table(id, items, fields) {
  const rows = items.map((item) => {
    const row = tag("tr", "");
    const buy = item.side === "buy";
    row.append(tag("td", buy ? t("买入", "Buy") : t("卖出", "Sell"), buy ? "pos" : "neg"));
    for (const field of fields) {
      const n = item[field];
      if (field === "pnl") row.append(tag("td", buy ? "—" : signed(n), sign(n)));
      else row.append(tag("td", field === "fee" ? fmt(n, 5) : n));
    }
    return row;
  });
  if (!rows.length) {
    const row = tag("tr", "");
    const cell = tag("td", t("本帧暂无记录", "No records yet"));
    cell.colSpan = fields.length + 1;
    row.append(cell);
    rows.push(row);
  }
  $(id).replaceChildren(...rows);
}

function replay({frames, source}) {
  if (source === "local") {
    document.querySelector(".title").textContent = t("本地验证账本", "Local validation ledger");
    document.querySelector(".note").textContent = t("本地数据回放 · 与上方行情独立", "Local replay · Independent of the chart");
    document.querySelector("footer").textContent = t("模拟金额以 USDC 计，已含已付费用。", "Simulated USDC amounts include paid fees.");
  }
  const slider = $("step");
  const last = frames.length - 1;
  let timer = null;
  const fills = [];
  let fees = 0;
  const totals = frames.map((f) => {
    for (const fill of f.fills) {
      fees += Number(fill.fee);
      fills.push(fill);
    }
    return { fees, count: fills.length };
  });
  function render(index) {
    slider.value = index;
    const frame = frames[index];
    $("frame").textContent = (index + 1) + " / " + frames.length;
    for (const key of ["equity", "cash", "price"]) $(key).textContent = fmt(frame[key]);
    $("position").textContent = frame.position;
    for (const key of ["net", "realized", "unrealized"]) {
      $(key).textContent = signed(frame[key]);
      $(key).className = sign(frame[key]);
    }
    const { fees, count } = totals[index];
    $("fees").textContent = fmt(fees, 5);
    $("orderCount").textContent = frame.orders.length;
    $("fillCount").textContent = count <= 100 ? count : count + t(" · 近 100 笔", " · latest 100");
    table("orders", frame.orders, ["price", "remaining"]);
    table("fills", fills.slice(Math.max(0, count - 100), count).reverse(), ["price", "size", "fee", "pnl"]);
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    $("play").textContent = +slider.value === last ? t("回放", "Replay") : t("播放", "Play");
  }
  slider.max = last;
  if (last === 0) {
    $("play").textContent = t("单帧", "One frame");
    render(0);
    return;
  }
  slider.disabled = $("play").disabled = false;
  slider.oninput = () => { stop(); render(+slider.value); };
  $("play").onclick = () => {
    if (timer) return stop();
    if (+slider.value === last) render(0);
    $("play").textContent = t("暂停", "Pause");
    timer = setInterval(() => {
      render(Math.min(+slider.value + 1, last));
      if (+slider.value === last) stop();
    }, 240);
  };
  render(last);
}
get("/api/demo").then(replay).catch(() => {
  $("error").textContent = t("示例账本加载失败，请刷新页面", "Replay unavailable. Reload the page.");
  $("error").hidden = false;
});
