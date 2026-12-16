// Series primitives for Lightweight Charts v5: envelope gradient fill and TP/SL position boxes.

class BarIndex {
  constructor() { this.times = []; }
  set(times) { this.times = times; }
  push(t) { if (!this.times.length || t > this.times[this.times.length - 1]) this.times.push(t); }
  // index of the bar containing time t (floor)
  of(t) {
    const a = this.times; let lo = 0, hi = a.length - 1, ans = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (a[m] <= t) { ans = m; lo = m + 1; } else hi = m - 1; }
    return ans;
  }
  get last() { return this.times.length - 1; }
}

class BasePrimitive {
  constructor(index) { this.index = index; this._chart = null; this._series = null; this._req = null; }
  attached({ chart, series, requestUpdate }) { this._chart = chart; this._series = series; this._req = requestUpdate; }
  detached() { this._chart = this._series = this._req = null; }
  update() { this._req && this._req(); }
  updateAllViews() {}
  x(i) { return this._chart.timeScale().logicalToCoordinate(i); }
  y(p) { return this._series.priceToCoordinate(p); }
}

class EnvelopeFill extends BasePrimitive {
  constructor(index, upColor, dnColor) {
    super(index); this.points = []; this.up = upColor; this.dn = dnColor; this.visible = true;
    const self = this;
    this._view = { zOrder: () => 'bottom', renderer: () => ({ draw: (t) => self.draw(t) }) };
  }
  setPoints(points) { this.points = points; this.update(); }
  setVisible(v) { this.visible = v; this.update(); }
  push(p) { this.points.push(p); this.update(); }
  paneViews() { return [this._view]; }
  draw(target) {
    if (!this._chart || !this.visible || this.points.length < 2) return;
    const range = this._chart.timeScale().getVisibleLogicalRange();
    if (!range) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      let prev = null;
      for (const p of this.points) {
        if (p.upper == null || p.basis == null) { prev = null; continue; }
        const i = this.index.of(p.time);
        if (i < range.from - 2 || i > range.to + 2) { prev = null; continue; }
        const cur = { x: this.x(i), u: this.y(p.upper), b: this.y(p.basis), l: this.y(p.lower) };
        if (prev && cur.x != null && prev.x != null && cur.u != null && cur.b != null && cur.l != null) {
          this.seg(ctx, hr, vr, prev, cur, 'u', 'b', this.dn);
          this.seg(ctx, hr, vr, prev, cur, 'l', 'b', this.up);
        }
        prev = cur;
      }
    });
  }
  seg(ctx, hr, vr, a, b, edge, mid, color) {
    const yEdge = (a[edge] + b[edge]) / 2 * vr, yMid = (a[mid] + b[mid]) / 2 * vr;
    const g = ctx.createLinearGradient(0, yEdge, 0, yMid);
    g.addColorStop(0, color + '1a'); g.addColorStop(1, color + '00');
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(a.x * hr, a[edge] * vr); ctx.lineTo(b.x * hr, b[edge] * vr);
    ctx.lineTo(b.x * hr, b[mid] * vr); ctx.lineTo(a.x * hr, a[mid] * vr);
    ctx.closePath(); ctx.fill();
  }
}

// boxes: [{start, end|null, entry, sl, tp, direction, label, closed}]
class PositionBoxes extends BasePrimitive {
  constructor(index, upColor, dnColor) {
    super(index); this.boxes = []; this.up = upColor; this.dn = dnColor; this.extend = 8; this.minWidth = 48;
    const self = this;
    this._view = { zOrder: () => 'bottom', renderer: () => ({ draw: (t) => self.draw(t) }) };
  }
  setBoxes(boxes) { this.boxes = boxes; this.update(); }
  paneViews() { return [this._view]; }
  draw(target) {
    if (!this._chart) return;
    const range = this._chart.timeScale().getVisibleLogicalRange();
    if (!range) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      for (const b of this.boxes) {
        const i1 = this.index.of(b.start);
        if (i1 < 0 || i1 > range.to + 1) continue;
        const i2 = b.end == null ? this.index.last + this.extend : Math.max(this.index.of(b.end), i1 + 1);
        if (i2 + 10 < range.from) continue;
        const x1 = this.x(i1), x2r = this.x(i2);
        const x2 = x2r == null ? null : Math.max(x2r, x1 + this.minWidth);
        const ye = this.y(b.entry), ys = b.sl ? this.y(b.sl) : null, yt = b.tp ? this.y(b.tp) : null;
        if ([x1, x2, ye].some(v => v == null) || (ys == null && yt == null)) continue;
        const a = b.faint ? '33' : b.closed ? '40' : '55';
        const L = Math.round(x1 * hr), W = Math.round((x2 - x1) * hr);
        if (yt != null) {
          ctx.fillStyle = this.up + a;
          ctx.fillRect(L, Math.min(ye, yt) * vr, W, Math.abs(yt - ye) * vr);
        }
        if (ys != null) {
          ctx.fillStyle = this.dn + a;
          ctx.fillRect(L, Math.min(ye, ys) * vr, W, Math.abs(ys - ye) * vr);
        }
        ctx.fillStyle = b.closed ? '#9aa0aa80' : '#d4d8e0';
        ctx.fillRect(L, Math.round(ye * vr) - Math.round(hr / 2), W, Math.max(1, Math.round(hr)));
        if (b.label) {
          ctx.font = `${11 * vr}px system-ui, sans-serif`;
          ctx.fillStyle = b.labelColor || '#d4d8e0';
          const above = b.direction === 'BUY' ? Math.min(ye, yt ?? ye) : Math.min(ye, ys ?? ye);
          ctx.fillText(b.label, L + 4 * hr, (above - 4) * vr);
        }
      }
    });
  }
}

// PO3 trailing stop: horizontal-step segments per direction, broken where Pine plots na.
class Po3Line extends BasePrimitive {
  constructor(index, upColor, dnColor) {
    super(index); this.points = []; this.up = upColor; this.dn = dnColor; this.visible = true;
    const self = this;
    this._view = { zOrder: () => 'normal', renderer: () => ({ draw: (t) => self.draw(t) }) };
  }
  setPoints(points) { this.points = points; this.update(); }
  push(p) {
    const last = this.points[this.points.length - 1];
    if (last && last.time === p.time) this.points[this.points.length - 1] = p; else this.points.push(p);
    this.update();
  }
  setVisible(v) { this.visible = v; this.update(); }
  paneViews() { return [this._view]; }
  draw(target) {
    if (!this._chart || !this.visible || this.points.length < 2) return;
    const range = this._chart.timeScale().getVisibleLogicalRange();
    if (!range) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      ctx.lineWidth = 3 * hr; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
      let prev = null;
      for (const p of this.points) {
        if (p.value == null) { prev = null; continue; }
        const i = this.index.of(p.time);
        if (i < range.from - 2 || i > range.to + 2) { prev = { ...p, i, x: null }; continue; }
        const x = this.x(i), y = this.y(p.value);
        if (x == null || y == null) { prev = null; continue; }
        if (prev && prev.x != null && prev.dir === p.dir) {
          ctx.strokeStyle = p.dir === 1 ? this.up : this.dn;
          ctx.beginPath(); ctx.moveTo(prev.x * hr, prev.y * vr); ctx.lineTo(x * hr, y * vr); ctx.stroke();
        }
        prev = { ...p, i, x, y };
      }
    });
  }
}
