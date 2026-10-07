(() => {
  const LW = LightweightCharts;
  const UP = '#12af9f', DN = '#ec3333';
  const token = new URLSearchParams(location.search).get('token') || '';
  const $ = (id) => document.getElementById(id);

  let digits = 3, cfg = {}, tf = 900;
  let positions = [], history = [], trades = [], sim = [], simStats = {}, simSkipped = new Map(), signals = [], lastStatus = {};
  let toggles = {};
  const PO3_UP = '#00B0FF', PO3_DN = '#e61717';
  const SRC = { reversal_trap: 'RT', po3: 'PO3' };
  const priceLines = new Map();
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
  const line = (color, width, style, title) => chart.addSeries(LW.LineSeries, {
    color, lineWidth: width, lineStyle: style, title, priceLineVisible: false, lastValueVisible: false,
    crosshairMarkerVisible: false,
  });
  const upperS = line(DN + '80', 3, LW.LineStyle.Solid, '');
  const lowerS = line(UP + '80', 3, LW.LineStyle.Solid, '');
  const basisS = line('#787b8680', 1, LW.LineStyle.Dashed, '');
  const fill = new EnvelopeFill(index, UP, DN);
  const boxes = new PositionBoxes(index, UP, DN);
  candles.attachPrimitive(fill);
  candles.attachPrimitive(boxes);
  const po3Line = new Po3Line(index, PO3_UP, PO3_DN);
  candles.attachPrimitive(po3Line);
  let po3Data = [], po3Sim = [], po3Stats = {};
  const markers = LW.createSeriesMarkers(candles, []);

  const fmt = (v) => v == null ? '—' : Number(v).toFixed(digits);
  const money = (v) => v == null ? '—' : (v >= 0 ? '+' : '') + Number(v).toFixed(2);
  const ts = (t) => t ? new Date(t * 1000).toISOString().slice(5, 16).replace('T', ' ') : '—';
  const barTime = (t) => t - (t % tf);

  function applyPrecision() {
    const pf = { type: 'price', precision: digits, minMove: Math.pow(10, -digits) };
    [candles, upperS, lowerS, basisS].forEach(s => s.applyOptions({ priceFormat: pf }));
  }

  function linePoint(p, k) { return p[k] == null ? { time: p.time } : { time: p.time, value: p[k] }; }

  function setIndicator(points) {
    upperS.setData(points.map(p => linePoint(p, 'upper')));
    lowerS.setData(points.map(p => linePoint(p, 'lower')));
    basisS.setData(points.map(p => linePoint(p, 'basis')));
    fill.setPoints(points.slice());
  }

  function addIndicator(p) {
    upperS.update(linePoint(p, 'upper'));
    lowerS.update(linePoint(p, 'lower'));
    basisS.update(linePoint(p, 'basis'));
    fill.push(p);
  }

  const tag = (src) => `<span class="tag">${SRC[src] || 'RT'}</span>`;

  function applyToggles() {
    const rt = !!toggles.reversal_trap, po3 = !!toggles.po3;
    [upperS, lowerS, basisS].forEach(s => s.applyOptions({ visible: rt }));
    fill.setVisible(rt);
    po3Line.setVisible(po3);
    for (const btn of document.querySelectorAll('.toggle[data-name]')) {
      const on = !!toggles[btn.dataset.name];
      btn.classList.toggle('on', on);
      btn.title = on ? 'Đang BẬT: hiển thị + vào lệnh. Bấm để tắt.' : 'Đang TẮT. Bấm để bật.';
    }
    renderBoxes(); renderMarkers();
  }

  async function setToggle(name, enabled) {
    const label = name === 'po3' ? 'PO3' : 'Reversal Trap';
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
    for (const s of toggles.reversal_trap ? signals : []) {
      if (s.time < first) continue;
      const buy = s.direction === 'BUY';
      const skip = simSkipped.get(s.time);
      m.push({ time: s.time, position: buy ? 'belowBar' : 'aboveBar', shape: buy ? 'arrowUp' : 'arrowDown',
        color: skip ? '#6b7280' : buy ? UP : DN,
        text: `TRAP ${s.win_prob == null ? '…' : s.win_prob + '%'}${skip ? (skip === 'trend' ? ' · bỏ (xu hướng)' : ' · bỏ (SL gần)') : ''}` });
    }
    const entries = [...positions, ...trades];
    const seen = new Set();
    for (const e of entries) {
      const key = e.id ?? e.ticket;
      if (seen.has(key) || !e.open_time) continue;
      seen.add(key);
      const t = barTime(e.open_time);
      if (t < first) continue;
      const buy = e.direction === 'BUY';
      m.push({ time: t, position: 'atPriceMiddle', price: e.open_price, shape: buy ? 'arrowUp' : 'arrowDown',
        color: buy ? '#5ce1d3' : '#ff7a7a', text: `${SRC[e.source] || 'RT'} ${e.direction} ${e.volume}` });
    }
    m.sort((a, b) => a.time - b.time);
    markers.setMarkers(m);
  }

  function renderBoxes() {
    const b = [];
    for (const s of toggles.reversal_trap ? sim : []) {
      b.push({ start: s.open_time, end: s.close_time ?? null, entry: s.open_price, sl: s.sl, tp: s.tp,
        direction: s.direction, closed: true, faint: true,
        label: s.result ? `${s.result} ${s.pnl >= 0 ? '+' : ''}${s.pnl.toFixed(1)}` : '',
        labelColor: s.result === 'TP' ? UP : DN });
    }
    for (const s of toggles.po3 ? po3Sim : []) {
      b.push({ start: s.open_time, end: s.close_time ?? null, entry: s.open_price, sl: s.sl, tp: s.tp,
        direction: s.direction, closed: true, faint: true,
        label: s.result ? `${s.result} ${s.pnl >= 0 ? '+' : ''}${s.pnl.toFixed(1)}` : '',
        labelColor: s.pnl > 0 ? PO3_UP : DN });
    }
    for (const p of positions) {
      if (!p.sl) continue;
      b.push({ start: barTime(p.open_time), end: null, entry: p.open_price, sl: p.sl, tp: p.tp || null,
        direction: p.direction, label: `${SRC[p.source] || 'RT'} ${p.direction} ${money(p.profit)}`, labelColor: p.profit >= 0 ? UP : DN });
    }
    for (const h of trades) {
      if (!h.close_time || !h.sl) continue;
      b.push({ start: barTime(h.open_time), end: barTime(h.close_time), entry: h.open_price, sl: h.sl, tp: h.tp || null,
        direction: h.direction, closed: true, label: `${SRC[h.source] || 'RT'} ${h.result || ''} ${money(h.profit)}`,
        labelColor: (h.profit || 0) >= 0 ? UP : DN });
    }
    boxes.setBoxes(b);
  }

  function renderPriceLines() {
    const live = new Set();
    for (const p of positions) {
      const key = String(p.ticket ?? p.id);
      live.add(key);
      const want = [
        ['entry', p.open_price, '#d4d8e0', LW.LineStyle.Dotted, `${SRC[p.source] || 'RT'} ${p.direction} ${p.volume}`],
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

  function statText(st) {
    if (st == null || st.trades == null) return '—';
    const pct = st.trades ? Math.round(st.wins / st.trades * 100) : 0;
    return `${st.trades} lệnh · thắng ${st.wins} (${pct}%) · ${st.pnl >= 0 ? '+' : ''}${(st.pnl ?? 0).toFixed(1)} giá`;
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
      ['Ngừng vào lệnh', s.halted ? '<span class="neg">CÓ (max lỗ ngày)</span>' : 'không'],
      ['Spread', s.spread != null ? fmt(s.spread) : '—'],
      ['Tín hiệu RT trên chart', statText(simStats)],
      ['Tín hiệu PO3 trên chart', statText(po3Stats)],
      ['Giờ server', s.server_time ? new Date(s.server_time * 1000).toISOString().slice(0, 19).replace('T', ' ') : '—'],
    ];
    $('status').innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
    const err = $('error');
    err.classList.toggle('hidden', !s.last_error);
    err.textContent = s.last_error ? 'Lỗi gần nhất: ' + s.last_error : '';
  }

  function onSnapshot(m) {
    cfg = m.config || {};
    tf = cfg.tf_seconds || 900;
    if (cfg.digits != null) digits = cfg.digits;
    applyPrecision();
    candles.setData(m.candles.map(c => ({ time: c.time, open: c.open, high: c.high, low: c.low, close: c.close })));
    index.set(m.candles.map(c => c.time));
    setIndicator(m.indicator);
    po3Data = m.po3 || [];
    po3Line.setPoints(po3Data.slice());
    po3Sim = m.po3_sim || [];
    po3Stats = m.po3_stats || {};
    toggles = m.toggles || {};
    signals = m.signals || [];
    positions = m.positions || [];
    history = m.history || [];
    trades = m.trades || [];
    sim = m.sim || [];
    simStats = m.sim_stats || {};
    simSkipped = new Map(m.sim_skipped || []);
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
    if (m.candle) updateCandle(m.candle);
  }

  const handlers = {
    snapshot: onSnapshot,
    tick: onTick,
    bar: (m) => {
      updateCandle(m.candle);
      addIndicator(m.indicator);
      if (m.po3) { po3Data.push(m.po3); po3Line.push(m.po3); }
      if (m.po3_sim) { po3Sim = m.po3_sim; po3Stats = m.po3_stats || po3Stats; renderBoxes(); renderStatus(lastStatus); }
      if (m.sim) { sim = m.sim; simStats = m.sim_stats || simStats; simSkipped = new Map(m.sim_skipped || []); renderBoxes(); renderStatus(lastStatus); }
      if (m.signals && m.signals.length) signals.push(...m.signals);
      renderMarkers();
    },
    positions: (m) => { positions = m.positions; renderPositions(); },
    history: (m) => { history = m.history; trades = m.trades || trades; renderHistory(); },
    status: (m) => renderStatus(m.status),
    toggles: (m) => { toggles = m.toggles; applyToggles(); },
    order: (m) => console.log('order', m),
  };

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
