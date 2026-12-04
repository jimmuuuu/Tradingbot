const COLORS = {ema9:"#f3b969", ema20:"#b18df9", sma50:"#57d7d0", sma200:"#85aefb"};
const RANGES = {"1M":22, "3M":63, "6M":126, "1Y":252, "All":520};
const mono = "Plex, monospace";
const axisDate = new Intl.DateTimeFormat("en-US", {month:"short",day:"numeric",timeZone:"UTC"});
const priceFormat = new Intl.NumberFormat("en-US", {minimumFractionDigits:2,maximumFractionDigits:2});
const volumeFormat = new Intl.NumberFormat("en-US", {notation:"compact",maximumFractionDigits:2});

function niceStep(range, ticks) {
  const raw = Math.max(range / ticks, .0001);
  const power = 10 ** Math.floor(Math.log10(raw));
  return power * ([1, 2, 2.5, 5, 10].find(value => value >= raw / power) ?? 10);
}

export class CandleChart {
  constructor(canvas, status, prices, options) {
    this.canvas = canvas;
    this.status = status;
    this.prices = prices;
    this.context = canvas.getContext("2d");
    this.options = options;
    this.size = {width:0, height:0};
    this.count = Math.min(prices.bars.length, RANGES[options.range]);
    this.end = prices.bars.length;
    this.hover = null;
    this.drag = null;
    this.controller = new AbortController();
    this.resize = new ResizeObserver(() => this.draw());
    this.resize.observe(canvas);
    this.events();
    this.draw();
  }

  dispose() {
    this.controller.abort();
    this.resize.disconnect();
  }

  events() {
    const signal = this.controller.signal;
    const el = this.canvas;
    el.addEventListener("pointermove", event => {
      const rect = el.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      if (this.drag && event.pointerId === this.drag.id) {
        if (Math.abs(x - this.drag.x) > 4) {
          el.classList.add("dragging");
          const shift = Math.round((x - this.drag.x) / this.geometry.step);
          this.end = this.clampEnd(this.drag.end - shift);
        }
      }
      this.hover = {x,y};
      this.draw();
    }, {signal});
    el.addEventListener("pointerleave", () => {
      if (this.drag === null) {
        this.hover = null;
        this.draw();
      }
    }, {signal});
    el.addEventListener("pointerdown", event => {
      if (event.pointerType === "touch" || !this.geometry) return;
      this.drag = {id:event.pointerId, x:event.clientX - el.getBoundingClientRect().left, end:this.end};
      el.setPointerCapture(event.pointerId);
    }, {signal});
    const release = () => {
      this.drag = null;
      el.classList.remove("dragging");
    };
    el.addEventListener("pointerup", release, {signal});
    el.addEventListener("pointercancel", release, {signal});
    el.addEventListener("lostpointercapture", release, {signal});
    el.addEventListener("wheel", event => {
      if (!event.ctrlKey || !this.geometry) return;
      event.preventDefault();
      this.zoom(event.deltaY < 0 ? .8 : 1.25);
    }, {signal, passive:false});
    el.addEventListener("keydown", event => {
      if (event.key === "+" || event.key === "=") this.zoom(.8);
      else if (event.key === "-") this.zoom(1.25);
      else if (event.key === "ArrowLeft") this.end = this.clampEnd(this.end - Math.max(1, Math.floor(this.count / 8)));
      else if (event.key === "ArrowRight") this.end = this.clampEnd(this.end + Math.max(1, Math.floor(this.count / 8)));
      else if (event.key === "Home") this.end = this.prices.bars.length;
      else return;
      event.preventDefault();
      this.draw();
    }, {signal});
  }

  zoom(factor) {
    const maximum = this.prices.bars.length;
    this.count = Math.min(maximum, Math.max(12, Math.round(this.count * factor)));
    this.end = this.clampEnd(this.end);
    this.draw();
  }

  clampEnd(end) {
    return Math.min(this.prices.bars.length, Math.max(this.count, end));
  }

  setRange(range) {
    this.options.range = range;
    this.count = Math.min(RANGES[range], this.prices.bars.length);
    this.end = this.prices.bars.length;
    this.hover = null;
    this.draw();
  }

  setOverlay(name, visible) {
    if (visible) this.options.overlays.add(name);
    else this.options.overlays.delete(name);
    this.draw();
  }

  viewport() {
    const start = Math.max(0, this.end - this.count);
    const bars = this.prices.bars.slice(start, this.end);
    const width = this.size.width, height = this.size.height;
    const left = 12, edge = width - 60;
    const top = 16, priceBottom = height * .735, bottom = height - 28;
    const step = (edge - left) / bars.length;
    const min = Math.min(...bars.map(row => row[3]));
    const max = Math.max(...bars.map(row => row[2]));
    const padding = Math.max((max - min) * .10, max * .004);
    const low = min - padding, high = max + padding;
    return {start, bars, width, height, left, edge, top, priceBottom, bottom, step, low, high,
      px:index => left + (index + .5) * step,
      py:price => top + (high - price) / (high - low) * (priceBottom - top)};
  }

  draw() {
    const {width,height} = this.canvas.getBoundingClientRect();
    if (width < 110 || height < 100 || !this.context || !this.prices.bars.length) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 3);
    const ctx = this.context;
    if (this.canvas.width !== Math.round(width * ratio) || this.canvas.height !== Math.round(height * ratio)) {
      this.canvas.width = Math.round(width * ratio);
      this.canvas.height = Math.round(height * ratio);
    }
    this.size = {width,height};
    ctx.setTransform(ratio,0,0,ratio,0,0);
    ctx.clearRect(0,0,width,height);
    const g = this.geometry = this.viewport();
    this.grid(ctx,g);
    this.series(ctx,g);
    this.cursor(ctx,g);
  }

  line(ctx,x1,y1,x2,y2,color,dash=[]) {
    ctx.beginPath();
    ctx.strokeStyle = color;
    ctx.setLineDash(dash);
    ctx.moveTo(x1,y1);
    ctx.lineTo(x2,y2);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  grid(ctx,g) {
    ctx.lineWidth = 1;
    ctx.font = `11px ${mono}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#8899af";
    const step = niceStep(g.high - g.low, 6);
    for (let value = Math.ceil(g.low / step) * step; value <= g.high; value += step) {
      const y = Math.round(g.py(value)) + .5;
      this.line(ctx,g.left,y,g.edge,y,"#233042");
      ctx.fillText(priceFormat.format(value), g.edge + 7, y);
    }
    const columns = g.width > 680 ? 7 : g.width > 390 ? 5 : 3;
    for (let i = 0; i < columns; i++) {
      const index = Math.round(i * (g.bars.length - 1) / (columns - 1));
      const x = g.px(index);
      this.line(ctx,x,g.top,x,g.bottom,"#1c293a");
      ctx.textAlign = i === 0 ? "left" : i === columns - 1 ? "right" : "center";
      ctx.fillText(axisDate.format(new Date(g.bars[index][0] + "T12:00:00Z")), x, g.height - 13);
    }
    this.line(ctx,g.left,g.bottom + .5,g.edge,g.bottom + .5,"#29384a");
    this.line(ctx,g.edge + .5,0,g.edge + .5,g.bottom,"#29384a");
    ctx.textAlign = "left";
    ctx.fillStyle = "#91a0b5";
    ctx.fillText("VOL",g.left,g.priceBottom + 12);
  }

  series(ctx,g) {
    const prices = g.bars;
    const maxVolume = Math.max(1,...prices.map(row => row[5]));
    const body = Math.min(13, Math.max(1.3, g.step * .62));
    ctx.save();
    ctx.beginPath();
    ctx.rect(g.left,3,g.edge-g.left,g.bottom-3);
    ctx.clip();
    prices.forEach((row,index) => {
      const [, open, hi, lo, close, volume] = row;
      const x = g.px(index);
      const up = close >= open;
      const color = up ? "#50d4a7" : "#ef748c";
      const height = (g.bottom - g.priceBottom - 18) * volume / maxVolume;
      ctx.fillStyle = up ? "#27644f" : "#693744";
      ctx.fillRect(x-body/2,g.bottom-height,body,height);
      this.line(ctx,x,g.py(hi),x,g.py(lo),color);
      ctx.fillStyle = color;
      ctx.fillRect(x-body/2,Math.min(g.py(open),g.py(close)),body,Math.max(1.1,Math.abs(g.py(open)-g.py(close))));
    });
    for (const name of this.options.overlays) {
      const values = this.prices.lines[name].slice(g.start,this.end);
      ctx.save();
      ctx.beginPath();
      ctx.rect(g.left,g.top,g.edge-g.left,g.priceBottom-g.top);
      ctx.clip();
      ctx.beginPath();
      ctx.lineWidth = 1.65;
      ctx.strokeStyle = COLORS[name];
      let started = false;
      values.forEach((value,index) => {
        if (value === null) { started = false; return; }
        if (started) ctx.lineTo(g.px(index),g.py(value));
        else ctx.moveTo(g.px(index),g.py(value));
        started = true;
      });
      ctx.stroke();
      ctx.restore();
    }
    const latest = prices[prices.length-1];
    this.line(ctx,g.left,g.py(latest[4]),g.edge,g.py(latest[4]),"#498978",[3,5]);
    ctx.restore();
    this.axisLabel(ctx,g,g.py(latest[4]),latest[4],"#235b4e","#dbfff0");
  }

  axisLabel(ctx,g,y,price,background,foreground) {
    ctx.fillStyle = background;
    ctx.fillRect(g.edge,Math.max(1,y-9),g.width-g.edge,18);
    ctx.fillStyle = foreground;
    ctx.font = `11px ${mono}`;
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    ctx.fillText(priceFormat.format(price),g.edge+(g.width-g.edge)/2,Math.max(10,y));
  }

  cursor(ctx,g) {
    const point = this.hover;
    const inside = point && point.x >= g.left && point.x <= g.edge && point.y >= 0 && point.y <= g.bottom;
    const index = inside ? Math.min(g.bars.length-1,Math.max(0,Math.floor((point.x-g.left)/g.step))) : g.bars.length-1;
    const row = g.bars[index];
    this.status.textContent = `O ${priceFormat.format(row[1])}  H ${priceFormat.format(row[2])}  L ${priceFormat.format(row[3])}  C ${priceFormat.format(row[4])}  V ${volumeFormat.format(row[5])}`;
    if (!inside) return;
    const x = g.px(index);
    this.line(ctx,x,g.top,x,g.bottom,"#899eb6",[3,4]);
    if (point.y >= g.top && point.y <= g.priceBottom) {
      const price = g.high - (point.y-g.top)/(g.priceBottom-g.top)*(g.high-g.low);
      this.line(ctx,g.left,point.y,g.edge,point.y,"#899eb6",[3,4]);
      this.axisLabel(ctx,g,point.y,price,"#40516a","#f1f5fb");
    }
    const label = axisDate.format(new Date(row[0] + "T12:00:00Z"));
    const center = Math.min(g.edge-28,Math.max(g.left+28,x));
    ctx.fillStyle = "#40516a";
    ctx.fillRect(center-27,g.bottom+4,54,19);
    ctx.fillStyle = "#f1f5fb";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `11px ${mono}`;
    ctx.fillText(label,center,g.bottom+14);
  }
}
