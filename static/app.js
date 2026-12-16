(() => {
  const LW = LightweightCharts;
  const UP = '#12af9f', DN = '#ec3333';
  const token = new URLSearchParams(location.search).get('token') || '';
  const $ = (id) => document.getElementById(id);

  let digits = 3, cfg = {}, tf = 900;
  let positions = [], history = [], trades = [], lastStatus = {}, toggles = {};
  const SRC = { reversal_trap: 'RT', trendlines: 'TL', po3: 'PO3', atr_channel: 'ATC' };
  const NAMES = { trendlines: 'Trendlines', po3: 'PO3', atr_channel: 'ATR Channel' };
  const TL_UP = '#089981', TL_DN = '#f23645', PO3_UP = '#00B0FF', PO3_DN = '#e61717', ATC_UP = '#0cbe89', ATC_DN = '#e93434';
  const priceLines = new Map();
  // Bar replay state (TradingView-style): data = long history from /api/replay, i = index of the last shown bar.
  const R = { on: false, data: null, i: -1, start: -1, playing: false, timer: null, speed: 1, selecting: false, vis: {} };
  const vis = () => R.on ? R.vis : toggles;
  const index = new BarIndex();

  const chart = LW.createChart($('chart'), {
    autoSize: true,
    layout: { background: { color: '#0f1115' }, textColor: '#9aa0aa', fontSize: 11, attributionLogo: false },
    grid: { vertLines: { color: '#1a1f27' }, horzLines: { color: '#1a1f27' } },
    rightPriceScale: { borderColor: '#252b36' },
    timeScale: { borderColor: '#252b36', timeVisible: true, secondsVisible: false, rightOffset: 10 },
    crosshair: { mode: LW.CrosshairMode.Normal },
  });
  const candles = chart.addSeries(LW.CandlestickSeries, {
    upColor: UP, downColor: DN, borderUpColor: UP, borderDownColor: DN, wickUpColor: UP, wickDownColor: DN,
  });
  const boxes = new PositionBoxes(index, UP, DN);
  candles.attachPrimitive(boxes);
  const markers = LW.createSeriesMarkers(candles, []);

  // Per-indicator chart state: points from the bot, simulated trades and stats, and its line primitives.
  const tlUp = (p) => ({ time: p.line_time, value: p.line_time == null ? null : p.upper, dir: 1 });
  const tlDn = (p) => ({ time: p.line_time, value: p.line_time == null ? null : p.lower, dir: -1 });
  const IND = {
    trendlines: { key: 'tl', color: TL_UP, lines: [[new Po3Line(index, TL_UP, TL_UP), tlUp], [new Po3Line(index, TL_DN, TL_DN), tlDn]] },
    po3: { key: 'po3', color: PO3_UP, lines: [[new Po3Line(index, PO3_UP, PO3_DN), (p) => p]] },
    atr_channel: { key: 'atc', color: ATC_UP, lines: [
      [new Po3Line(index, ATC_UP, ATC_UP), (c) => ({ time: c.time, value: c.upper, dir: 1 })],
      [new Po3Line(index, ATC_DN, ATC_DN), (c) => ({ time: c.time, value: c.lower, dir: -1 })]] },
  };
  for (const ind of Object.values(IND)) {
    ind.data = []; ind.sim = []; ind.stats = {};
    for (const [prim] of ind.lines) candles.attachPrimitive(prim);
  }

  const fmt = (v) => v == null ? '—' : Number(v).toFixed(digits);
  const money = (v) => v == null ? '—' : (v >= 0 ? '+' : '') + Number(v).toFixed(2);
  const ts = (t) => t ? new Date(t * 1000).toISOString().slice(5, 16).replace('T', ' ') : '—';
  const barTime = (t) => t - (t % tf);
  const tag = (src) => `<span class="tag">${SRC[src] || src}</span>`;

  function setIndicatorData(ind, data) {
    ind.data = data;
    for (const [prim, map] of ind.lines) prim.setPoints(data.map(map).filter(p => p.time != null));
  }

  function pushIndicatorPoint(ind, p) {
    ind.data.push(p);
    for (const [prim, map] of ind.lines) { const q = map(p); if (q.time != null) prim.push(q); }
  }

  function applyToggles() {
    const v = vis();
    for (const [name, ind] of Object.entries(IND)) for (const [prim] of ind.lines) prim.setVisible(!!v[name]);
    for (const btn of document.querySelectorAll('.toggle[data-name]')) {
      const on = !!v[btn.dataset.name];
      btn.classList.toggle('on', on);
      btn.title = R.on ? 'Replay: chỉ bật/tắt hiển thị, không ảnh hưởng vào lệnh.'
        : on ? 'Đang BẬT: hiển thị + vào lệnh. Bấm để tắt.' : 'Đang TẮT. Bấm để bật.';
    }
    renderBoxes(); renderMarkers(); renderBacktest();
  }

  async function setToggle(name, enabled) {
    if (R.on) { R.vis[name] = !R.vis[name]; applyToggles(); return; }
    const label = NAMES[name] || name;
    if (enabled && !lastStatus.dry_run &&
        !confirm(`Bật ${label}? Bot sẽ VÀO LỆNH THẬT theo indicator này.`)) return;
    const btn = $('tg-' + name);
    btn.disabled = true;
    try {
      const r = await fetch('/api/toggle', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': token },
        body: JSON.stringify({ name, enabled }),
      });
      if (!r.ok) throw new Error(r.status);
      toggles = await r.json();
      applyToggles();
    } catch (e) {
      alert('Không đổi được trạng thái: ' + e.message);
    } finally {
      btn.disabled = false;
    }
  }
  for (const btn of document.querySelectorAll('.toggle[data-name]')) {
    btn.addEventListener('click', () => setToggle(btn.dataset.name, !toggles[btn.dataset.name]));
  }

  function updateCandle(c) {
    if (!c) return;
    candles.update({ time: c.time, open: c.open, high: c.high, low: c.low, close: c.close });
    index.push(c.time);
  }

  function renderMarkers() {
    const first = index.times[0] || 0;
    const m = [];
    const bs = (name, up, dn, extra) => {
      for (const c of vis()[name] ? IND[name].data : []) {
        if (!c.event || c.time < first) continue;
        const isUp = c.event === 1, blocked = !!c.blocked;
        m.push({ time: c.time, position: isUp ? 'belowBar' : 'aboveBar', shape: isUp ? 'arrowUp' : 'arrowDown',
          color: blocked ? '#6b7280' : isUp ? up : dn, text: (isUp ? 'B' : 'S') + (blocked ? extra : '') });
      }
    };
    bs('trendlines', TL_UP, TL_DN, '');
    bs('atr_channel', ATC_UP, ATC_DN, ' · bỏ (EMA)');
    const seen = new Set();
    for (const e of R.on ? [] : [...positions, ...trades]) {
      const key = e.id ?? e.ticket;
      if (seen.has(key) || !e.open_time) continue;
      seen.add(key);
      const t = barTime(e.open_time);
      if (t < first) continue;
      const buy = e.direction === 'BUY';
      m.push({ time: t, position: 'atPriceMiddle', price: e.open_price, shape: buy ? 'arrowUp' : 'arrowDown',
        color: buy ? '#5ce1d3' : '#ff7a7a', text: `${SRC[e.source] || e.source} ${e.direction} ${e.volume}` });
    }
    m.sort((a, b) => a.time - b.time);
    markers.setMarkers(m);
  }

  function renderBoxes() {
    const b = [];
    for (const [name, ind] of Object.entries(IND)) {
      for (const s of vis()[name] ? ind.sim : []) {
        b.push({ start: s.open_time, end: s.close_time ?? null, entry: s.open_price, sl: s.sl, tp: s.tp,
          direction: s.direction, closed: true, faint: true,
          label: s.result ? `${s.result} ${s.pnl >= 0 ? '+' : ''}${s.pnl.toFixed(1)}` : '',
          labelColor: s.pnl > 0 ? ind.color : DN });
      }
    }
    for (const p of R.on ? [] : positions) {
      if (!p.sl && !p.tp) continue;
      b.push({ start: barTime(p.open_time), end: null, entry: p.open_price, sl: p.sl || null, tp: p.tp || null,
        direction: p.direction, label: `${SRC[p.source] || p.source} ${p.direction} ${money(p.profit)}`,
        labelColor: p.profit >= 0 ? UP : DN });
    }
    for (const h of R.on ? [] : trades) {
      if (!h.close_time || (!h.sl && !h.tp)) continue;
      b.push({ start: barTime(h.open_time), end: barTime(h.close_time), entry: h.open_price, sl: h.sl || null,
        tp: h.tp || null, direction: h.direction, closed: true,
        label: `${SRC[h.source] || h.source} ${h.result || ''} ${money(h.profit)}`, labelColor: (h.profit || 0) >= 0 ? UP : DN });
    }
    boxes.setBoxes(b);
  }

  function renderPriceLines() {
    const live = new Set();
    for (const p of R.on ? [] : positions) {
      const key = String(p.ticket ?? p.id);
      live.add(key);
      const want = [
        ['entry', p.open_price, '#d4d8e0', LW.LineStyle.Dotted, `${SRC[p.source] || p.source} ${p.direction} ${p.volume}`],
        ['sl', p.sl, DN, LW.LineStyle.Dashed, 'SL'],
        ['tp', p.tp, UP, LW.LineStyle.Dashed, 'TP'],
      ];
      let lines = priceLines.get(key);
      if (!lines) { lines = {}; priceLines.set(key, lines); }
      for (const [k, price, color, style, title] of want) {
        if (price == null || price === 0) continue;
        if (lines[k]) lines[k].applyOptions({ price });
        else lines[k] = candles.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title });
      }
    }
    for (const [key, lines] of priceLines) {
      if (live.has(key)) continue;
      Object.values(lines).forEach(l => candles.removePriceLine(l));
      priceLines.delete(key);
    }
  }

  function renderPositions() {
    $('pos-count').textContent = positions.length ? `(${positions.length})` : '';
    $('positions').tBodies[0].innerHTML = positions.map(p => `<tr>
      <td>${p.ticket ?? '#' + p.id}</td><td class="${p.direction === 'BUY' ? 'buy' : 'sell'}">${p.direction}${tag(p.source)}</td>
      <td>${p.volume}</td><td>${fmt(p.open_price)}</td><td>${fmt(p.sl)}</td><td>${fmt(p.tp)}</td>
      <td class="${p.profit >= 0 ? 'pos' : 'neg'}">${money(p.profit)}</td></tr>`).join('')
      || '<tr><td colspan="7" class="muted">Không có</td></tr>';
    renderPriceLines(); renderBoxes(); renderMarkers();
  }

  function renderHistory() {
    $('history').tBodies[0].innerHTML = history.map(h => `<tr>
      <td>${ts(h.open_time)}</td><td class="${h.direction === 'BUY' ? 'buy' : 'sell'}">${h.direction}${tag(h.source)}</td>
      <td>${fmt(h.open_price)}</td><td>${fmt(h.close_price)}</td><td>${h.status === 'open' ? 'mở' : (h.result || '')}</td>
      <td class="${(h.profit || 0) >= 0 ? 'pos' : 'neg'}">${h.profit == null ? '—' : money(h.profit)}</td></tr>`).join('')
      || '<tr><td colspan="6" class="muted">Chưa có</td></tr>';
    renderBoxes(); renderMarkers();
  }

  // Backtest table: closed simulated trades per period ending at the latest bar (or the replay bar).
  const PERIODS = [['1 tháng', 1], ['2 tháng', 2], ['3 tháng', 3], ['4 tháng', 4], ['5 tháng', 5], ['6 tháng', 6],
    ['1 năm', 12]];
  const btOpen = new Set();
  const signed = (v) => (v >= 0 ? '+' : '') + v.toFixed(1);

  function periodStats(list, from, to) {
    let n = 0, w = 0, p = 0;
    for (const s of list) {
      if (s.close_time == null || s.open_time < from || s.close_time > to) continue;
      n++; p += s.pnl; if (s.pnl > 0) w++;
    }
    return { n, w, p };
  }

  function renderBacktest() {
    const el = $('backtest');
    const v = vis();
    const names = Object.keys(IND).filter(n => v[n]);
    const now = R.on ? (R.i >= 0 ? R.data.candles[R.i].time : null) : index.times[index.times.length - 1];
    // replay counts only trades opened after the chosen start bar, so everything starts from 0
    const first = R.on ? (R.start >= 0 ? R.data.candles[R.start].time : null) : cfg.stats_from;
    if (!names.length) { el.innerHTML = '<div class="muted">Chưa bật indicator nào</div>'; return; }
    if (now == null) { el.innerHTML = `<div class="muted">${R.on ? 'Chọn nến để bắt đầu replay' : 'Đang tải…'}</div>`; return; }
    let short = false;
    const html = names.map((name) => {
      const list = IND[name].sim;
      const rows = [];
      if (R.on && R.start >= 0) rows.push(['Từ lúc replay', periodStats(list, R.data.candles[R.start].time, now), false]);
      for (const [label, m] of PERIODS) {
        const from = now - m * 30.44 * 86400;
        const partial = first != null && from < first;
        short ||= partial;
        rows.push([label + (partial ? '*' : ''), periodStats(list, partial ? first : from, now), partial]);
      }
      const [l0, s0] = rows[0];
      const body = rows.map(([label, st, partial]) => `<tr${partial ? ' class="partial"' : ''}><td>${label}</td><td>${st.n}</td>
        <td>${st.n ? (st.w / st.n * 100).toFixed(1) + '%' : '—'}</td>
        <td class="${st.p >= 0 ? 'pos' : 'neg'}">${st.n ? signed(st.p) : '—'}</td></tr>`).join('');
      return `<details data-name="${name}"${btOpen.has(name) ? ' open' : ''}><summary><b>${NAMES[name]}</b>
        <span class="muted">${l0.replace('*', '')}:</span> ${s0.n} lệnh ·
        <span class="${s0.p >= 0 ? 'pos' : 'neg'}">${s0.n ? signed(s0.p) : '—'}</span></summary>
        <table><thead><tr><th>Giai đoạn</th><th>Lệnh</th><th>Thắng</th><th>Tổng</th></tr></thead><tbody>${body}</tbody></table>
        </details>`;
    }).join('');
    const since = first ? new Date(first * 1000).toISOString().slice(0, 16).replace('T', ' ') : '';
    el.innerHTML = html + (short && first ? `<div class="muted bt-note">* ${R.on ? 'replay mới chạy từ' : 'dữ liệu chỉ có từ'}
      ${since} UTC, giai đoạn này chưa đủ</div>` : '');
    for (const d of el.querySelectorAll('details')) {
      d.addEventListener('toggle', () => d.open ? btOpen.add(d.dataset.name) : btOpen.delete(d.dataset.name));
    }
  }

  function renderStatus(s) {
    lastStatus = s;
    const tgl = $('telegram');
    if (s.telegram_url) { tgl.href = s.telegram_url; tgl.classList.remove('hidden'); }
    const mt5 = $('mt5');
    mt5.className = 'badge ' + (s.mt5_connected ? 'on' : 'off');
    mt5.textContent = 'MT5 ' + (s.mt5_connected ? 'OK' : 'OFF');
    const mode = $('mode');
    mode.className = 'badge ' + (s.dry_run ? 'dry' : 'live');
    mode.textContent = s.dry_run ? 'DRY RUN' : 'LIVE';
    $('sym').textContent = s.symbol || '—';
    $('tf').textContent = s.timeframe || '';
    if (s.spread != null) $('spread').textContent = fmt(s.spread);
    const a = s.account || {};
    const rows = [
      ['MT5', s.mt5_status || '—'],
      ['Tài khoản', a.login ? `${a.login} · ${a.server}` : '—'],
      ['Balance', a.balance != null ? `${a.balance.toFixed(2)} ${a.currency}` : '—'],
      ['Equity', a.equity != null ? `${a.equity.toFixed(2)} ${a.currency}` : '—'],
      ['P/L hôm nay', s.day_pnl != null ? money(s.day_pnl) : '—'],
      ['Spread', s.spread != null ? fmt(s.spread) : '—'],
      ...(R.on && R.i >= 0 ? [['Replay tới nến', `${ts(R.data.candles[R.i].time)} UTC`]] : []),
      ['Giờ server', s.server_time ? new Date(s.server_time * 1000).toISOString().slice(0, 19).replace('T', ' ') : '—'],
    ];
    $('status').innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
    const err = $('error');
    err.classList.toggle('hidden', !s.last_error);
    err.textContent = s.last_error ? 'Lỗi gần nhất: ' + s.last_error : '';
    renderBacktest();
  }

  function onSnapshot(m) {
    if (R.on) { renderStatus(m.status || {}); return; }  // live chart is reloaded when replay ends
    cfg = m.config || {};
    tf = cfg.tf_seconds || 900;
    if (cfg.digits != null) digits = cfg.digits;
    candles.applyOptions({ priceFormat: { type: 'price', precision: digits, minMove: Math.pow(10, -digits) } });
    candles.setData(m.candles.map(c => ({ time: c.time, open: c.open, high: c.high, low: c.low, close: c.close })));
    index.set(m.candles.map(c => c.time));
    for (const ind of Object.values(IND)) {
      setIndicatorData(ind, m[ind.key] || []);
      ind.sim = m[`${ind.key}_sim`] || [];
      ind.stats = m[`${ind.key}_stats`] || {};
    }
    toggles = m.toggles || {};
    positions = m.positions || [];
    history = m.history || [];
    trades = m.trades || [];
    renderStatus(m.status || {});
    renderPositions(); renderHistory(); applyToggles();
    if (m.tick) onTick({ tick: m.tick });
    const n = index.times.length;
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 400), to: n + 10 });
  }

  function onTick(m) {
    const t = m.tick;
    $('bid').textContent = fmt(t.bid);
    $('ask').textContent = fmt(t.ask);
    $('spread').textContent = fmt(t.spread);
    if (m.candle && !R.on) updateCandle(m.candle);
  }

  const handlers = {
    snapshot: onSnapshot,
    tick: onTick,
    bar: (m) => {
      if (R.on) return;
      updateCandle(m.candle);
      for (const ind of Object.values(IND)) {
        if (m[ind.key]) pushIndicatorPoint(ind, m[ind.key]);
        if (m[`${ind.key}_sim`]) { ind.sim = m[`${ind.key}_sim`]; ind.stats = m[`${ind.key}_stats`] || ind.stats; }
      }
      renderBoxes(); renderMarkers(); renderStatus(lastStatus);
    },
    positions: (m) => { positions = m.positions; renderPositions(); },
    history: (m) => { history = m.history; trades = m.trades || trades; renderHistory(); },
    status: (m) => renderStatus(m.status),
    toggles: (m) => { toggles = m.toggles; if (!R.on) applyToggles(); },
    order: (m) => console.log('order', m),
  };

  // ---------------- Bar replay ----------------
  const SPEEDS = [10, 7, 5, 3, 1, 0.5, 0.3, 0.1];
  const chartEl = $('chart');
  const cursor = document.createElement('div');
  cursor.className = 'replay-cursor hidden';
  chartEl.appendChild(cursor);

  // Simulated trades as they looked at time t: not yet opened are dropped, closed later are still open.
  function simAt(list, t) {
    const out = [];
    for (const s of list) {
      if (s.open_time > t) continue;
      if (s.close_time != null && s.close_time > t) {
        const { close_time, close_price, result, pnl, ...open } = s;
        out.push(open);
      } else out.push(s);
    }
    return out;
  }

  function replaySims() {
    const t = R.data.candles[R.i].time;
    for (const ind of Object.values(IND)) ind.sim = simAt(R.data[`${ind.key}_sim`] || [], t);
    renderBoxes(); renderMarkers(); renderStatus(lastStatus);
  }

  const ohlc = (c) => ({ time: c.time, open: c.open, high: c.high, low: c.low, close: c.close });

  // Show bars 0..n-1 of the replay history (full redraw, keeps the current zoom/scroll like TradingView).
  function showUpTo(n) {
    const range = chart.timeScale().getVisibleLogicalRange();
    const cs = R.data.candles.slice(0, n);
    candles.setData(cs.map(ohlc));
    index.set(cs.map(c => c.time));
    for (const ind of Object.values(IND)) setIndicatorData(ind, (R.data[ind.key] || []).slice(0, n));
    if (range) chart.timeScale().setVisibleLogicalRange(range);
  }

  function startAt(i) {
    i = Math.max(1, Math.min(i, R.data.candles.length - 1));
    stopSelecting();
    pause();
    R.i = R.start = i;
    showUpTo(i + 1);
    const range = chart.timeScale().getVisibleLogicalRange();
    if (range && (i < range.from || i > range.to)) {  // jumped off-screen (date / random): bring the bar into view
      const w = Math.max(50, range.to - range.from);
      chart.timeScale().setVisibleLogicalRange({ from: i - w * 0.7, to: i + w * 0.3 });
    }
    replaySims();
    updateReplayBar();
  }

  function step() {
    if (!R.on || R.i < 0) return false;
    if (R.i >= R.data.candles.length - 1) {
      pause();
      updateReplayBar('Hết dữ liệu: đã tới nến đóng gần nhất. Bấm "Về realtime" để xem chart live.');
      return false;
    }
    R.i++;
    const c = R.data.candles[R.i];
    candles.update(ohlc(c));
    index.push(c.time);
    for (const ind of Object.values(IND)) { const p = (R.data[ind.key] || [])[R.i]; if (p) pushIndicatorPoint(ind, p); }
    replaySims();
    updateReplayBar();
    return true;
  }

  function play() {
    if (R.i < 0 || R.playing) return;
    R.playing = true;
    const tick = () => { if (!R.playing) return; if (step()) R.timer = setTimeout(tick, 1000 / R.speed); };
    R.timer = setTimeout(tick, 1000 / R.speed);
    updateReplayBar();
  }

  function pause() {
    R.playing = false;
    clearTimeout(R.timer);
    updateReplayBar();
  }

  function setSpeed(v) {
    R.speed = v;
    if (R.playing) { pause(); play(); }
    updateReplayBar();
  }

  function startSelecting() {
    pause();
    R.selecting = true;
    chartEl.classList.add('selecting');
    updateReplayBar();
  }

  function stopSelecting() {
    R.selecting = false;
    chartEl.classList.remove('selecting');
    cursor.classList.add('hidden');
  }

  chart.subscribeCrosshairMove((param) => {
    if (!R.selecting || !param.point || param.logical == null) { cursor.classList.add('hidden'); return; }
    const x = chart.timeScale().logicalToCoordinate(Math.round(param.logical));
    if (x == null) return;
    cursor.style.left = `${x}px`;
    cursor.classList.remove('hidden');
  });

  chart.subscribeClick((param) => {
    if (!R.selecting || param.logical == null) return;
    const last = R.i >= 0 ? R.i : R.data.candles.length - 1;  // cannot jump into the replay's future
    startAt(Math.min(Math.round(param.logical), last));
  });

  async function toggleReplay() {
    if (R.on) return exitReplay();
    const btn = $('replay-btn');
    btn.disabled = true; btn.textContent = 'Đang tải…';
    try {
      const r = await fetch('/api/replay', { headers: { 'X-Token': token } });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
      R.data = await r.json();
      if (!R.data.candles.length) throw new Error('không có dữ liệu');
    } catch (e) {
      alert('Không tải được dữ liệu replay: ' + e.message);
      return;
    } finally {
      btn.disabled = false; btn.textContent = 'Replay';
    }
    R.on = true; R.i = R.start = -1; R.speed = R.speed || 1; R.vis = { ...toggles };
    $('replay-btn').classList.add('on');
    $('replay-bar').classList.remove('hidden');
    for (const ind of Object.values(IND)) { ind.sim = []; ind.stats = {}; }
    renderPriceLines();
    const n = R.data.candles.length;
    showUpTo(n);
    chart.timeScale().setVisibleLogicalRange({ from: n - 400, to: n + 10 });
    applyToggles(); renderStatus(lastStatus);
    startSelecting();
  }

  async function exitReplay() {
    pause(); stopSelecting();
    R.on = false; R.data = null; R.i = R.start = -1;
    $('replay-btn').classList.remove('on');
    $('replay-bar').classList.add('hidden');
    try {
      const r = await fetch('/api/snapshot', { headers: { 'X-Token': token } });
      onSnapshot(await r.json());
    } catch (e) {
      location.reload();
    }
  }

  function updateReplayBar(msg) {
    const play_ = $('rp-play');
    play_.innerHTML = R.playing ? '&#10073;&#10073;' : '&#9654;';
    play_.title = (R.playing ? 'Tạm dừng' : 'Chạy') + ' (Shift+↓)';
    play_.disabled = $('rp-fwd').disabled = R.i < 0;
    $('rp-select').classList.toggle('active', R.selecting);
    $('rp-speed').textContent = `${R.speed}x`;
    $('rp-info').textContent = msg || (R.selecting ? 'Bấm vào 1 nến trên chart để bắt đầu replay từ nến đó'
      : R.i >= 0 && R.data ? `${ts(R.data.candles[R.i].time)} UTC · đã chạy ${R.i - R.start} nến` : '');
  }

  function menu(anchor, items) {
    document.querySelectorAll('.rp-menu').forEach(m => m.remove());
    const m = document.createElement('div');
    m.className = 'rp-menu';
    for (const it of items) {
      const el = document.createElement(it.input ? 'label' : 'button');
      el.textContent = it.label;
      if (it.input) {
        const inp = document.createElement('input');
        inp.type = it.input;
        inp.addEventListener('change', () => { m.remove(); it.run(inp.value); });
        el.appendChild(inp);
      } else {
        if (it.active) el.classList.add('active');
        el.addEventListener('click', () => { m.remove(); it.run(); });
      }
      m.appendChild(el);
    }
    document.body.appendChild(m);
    const r = anchor.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8))}px`;
    m.style.top = `${r.top - m.offsetHeight - 6}px`;
    setTimeout(() => document.addEventListener('click', function close(e) {
      if (!m.contains(e.target)) { m.remove(); document.removeEventListener('click', close); }
    }), 0);
  }

  const indexAt = (t) => { const a = R.data.candles; const i = a.findIndex(c => c.time >= t); return i < 0 ? a.length - 1 : i; };
  $('replay-btn').addEventListener('click', toggleReplay);
  $('rp-select').addEventListener('click', () => R.selecting && R.i >= 0 ? (stopSelecting(), updateReplayBar()) : startSelecting());
  $('rp-select-menu').addEventListener('click', (e) => menu(e.currentTarget, [
    { label: 'Chọn nến', run: startSelecting },
    { label: 'Chọn ngày', input: 'date', run: (v) => v && startAt(indexAt(Date.parse(v + 'T00:00:00Z') / 1000)) },
    { label: 'Nến ngẫu nhiên', run: () => startAt(1000 + Math.floor(Math.random() * Math.max(1, R.data.candles.length - 1100))) },
    { label: 'Ngày đầu tiên có dữ liệu', run: () => startAt(1) },
  ]));
  $('rp-play').addEventListener('click', () => R.playing ? pause() : play());
  $('rp-fwd').addEventListener('click', () => { pause(); step(); });
  $('rp-speed').addEventListener('click', (e) => menu(e.currentTarget,
    SPEEDS.map(v => ({ label: `${v}x`, active: v === R.speed, run: () => setSpeed(v) }))));
  $('rp-exit').addEventListener('click', exitReplay);
  document.addEventListener('keydown', (e) => {
    if (!R.on || e.target.tagName === 'INPUT') return;
    if (e.key === 'Escape' && R.selecting && R.i >= 0) { stopSelecting(); updateReplayBar(); }
    else if (e.shiftKey && e.key === 'ArrowRight') { e.preventDefault(); pause(); step(); }
    else if (e.shiftKey && e.key === 'ArrowDown') { e.preventDefault(); R.playing ? pause() : play(); }
  });

  let delay = 1000;
  function connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);
    const badge = $('ws');
    ws.onopen = () => { delay = 1000; badge.className = 'badge on'; badge.textContent = 'WS OK'; };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      try { handlers[m.type] && handlers[m.type](m); } catch (err) { console.error(m.type, err); }
    };
    ws.onclose = () => {
      badge.className = 'badge off'; badge.textContent = 'WS OFF';
      setTimeout(connect, delay);
      delay = Math.min(delay * 2, 15000);
    };
    ws.onerror = () => ws.close();
  }
  connect();
})();
