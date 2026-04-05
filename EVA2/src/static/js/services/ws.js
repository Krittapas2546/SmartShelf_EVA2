// static/js/services/ws.js
import { store, KEYS } from '../core/store.js';

// บูต WebSocket ให้มีแค่ 1 การเชื่อมต่อ พร้อม backoff และกันเรียกซ้ำ
// - ปลอดภัยกับโค้ดเดิม: ถ้ามี window.setupWebSocket / window.__onWsMessage จะยังทำงานได้
// - เพิ่ม handler registry: window.__WS_HANDLERS สำหรับ route message แบบโมดูลาร์
// - ใส่ default handlers สำหรับ lot_* (activate/progress/completed)
// - ใส่ helper window.wsSend(obj) สำหรับไฟล์อื่นเรียกส่งข้อความ

const WS_STATE = (window.__WS_STATE ||= {
  socket: null,
  retry: 0,
  timer: null,
  started: false,
});

function wsURL() {
  const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  return `${proto}${location.host}/ws`;
}

function scheduleReconnect() {
  // ไม่รีคอนเนคตอนแท็บซ่อน เพื่อลด false reconnect
  if (document.visibilityState === 'hidden') {
    clearTimeout(WS_STATE.timer);
    WS_STATE.timer = setTimeout(scheduleReconnect, 1000);
    return;
  }
  const delay = Math.min(15000, 1000 * Math.pow(2, WS_STATE.retry++)); // 1s → 2s → 4s … cap 15s
  clearTimeout(WS_STATE.timer);
  WS_STATE.timer = setTimeout(() => {
    try { setupWebSocketSafe(); } catch { }
  }, delay);
}

function setActiveLotSessionSafe(lot) {
  try {
    if (typeof window.setActiveLotSession === 'function') window.setActiveLotSession(lot);
    else window.__ACTIVE_LOT__ = lot;

    // หากเคลียร์ session ให้ล้าง legacy activeJob ด้วย
    if (!lot && typeof window.clearActiveJob === 'function') {
      window.clearActiveJob();
    }
  } catch (e) {
    console.warn('[WS] setActiveLotSessionSafe error:', e);
    window.__ACTIVE_LOT__ = lot;
  }
}
function normalizeLotPayload(p) {
  if (!p || !p.lot_no) return null;

  const place_flg = (p.place_flg != null) ? String(p.place_flg).trim() : undefined;
  const modeNorm = String(p.mode ?? '').toLowerCase().trim();
  const trn = String(p.trn_status ?? '0').trim();

  const mode =
    (modeNorm === 'place' || modeNorm === 'pick') ? modeNorm :
      (place_flg === '1') ? 'place' :
        (place_flg === '0') ? 'pick' : 'pick';

  return {
    lot_no: p.lot_no,
    trn_status: trn,
    place_flg,
    mode,
    positions: Array.isArray(p.positions) ? p.positions : [],
    remaining: Array.isArray(p.remaining) ? p.remaining : []
  };
}

function deriveOccupancy(cells) {
  const caps = window.CELL_CAPACITIES || {};
  const capOf = (L, B) => {
    const n = Number(caps[`${L}-${B}`]);
    return Number.isFinite(n) && n > 0 ? n : 24;
  };

  const occ = [];
  for (const c of (cells || [])) {
    const level = Number(c?.level);
    const block = Number(c?.block);
    const lots = Array.isArray(c?.lots) ? c.lots : [];
    if (!Number.isFinite(level) || !Number.isFinite(block) || lots.length === 0) continue;

    const used = lots.reduce((s, l) => s + (Number(l?.tray_count) || 0), 0);
    const capacity = capOf(level, block);
    const pct = capacity > 0 ? Math.round((used / capacity) * 1000) / 10 : 0;

    occ.push({ level, block, used, capacity, pct, lots });
  }
  return occ;
}

function refreshUI() {
  if (typeof window.renderAll === 'function') {
    try { window.renderAll(); } catch (e) { console.warn('[WS] renderAll failed', e); }
  } else {
    try { window.renderShelfGrid?.(); } catch { }
    try { window.updateQueueNotificationButton?.(); } catch { }
  }
}

// ---------- handler registry ----------
const HANDLERS = (window.__WS_HANDLERS ||= {});

// backward compat (ถ้า BE ยังยิงชื่อเก่าอยู่บางจุด)
HANDLERS.button_press = (msg) => HANDLERS['button:press']?.({ payload: msg.payload });
HANDLERS.lot_activated = (msg) => HANDLERS['lot:activated']?.({ payload: msg.payload });
HANDLERS.lot_completed = (msg) => HANDLERS['lot:completed']?.({ payload: msg.payload });

// informational only
HANDLERS['button:press'] ||= ({ payload }) => {
  try {
    window.__LAST_BUTTON_HIT__ = payload; // debug
    const fn = window.buttonService?.handleButtonPress || window.handleButtonPress;
    if (typeof fn === 'function') fn(payload); // optional debug UI
  } catch (e) {
    console.error('[WS] button:press handler error:', e);
  }
};

HANDLERS['lot:required'] ||= ({ payload }) => {
  try { window.showNotification?.(payload?.message || 'Please select lot first', 'warning'); } catch { }
};

HANDLERS['hardware:health'] ||= ({ payload }) => {
  try {
    console.log('[WS] Hardware Health Update:', payload);
    store.set(KEYS.HARDWARE_HEALTH, payload);
  } catch (e) {
    console.warn('[WS] hardware:health handler error:', e);
  }
};

HANDLERS['state:snapshot'] ||= ({ payload }) => {
  console.log('[WS] Received state:snapshot', payload);
  if (!payload) return;

  // 1) Bulk update the store
  store.patch({
    [KEYS.GATEWAY_ONLINE]: !!payload.gateway_online,
    [KEYS.HARDWARE_HEALTH]: payload.hardware_health,
    [KEYS.ACTIVE_LOT]: payload.active ? normalizeLotPayload(payload.active) : null,
    [KEYS.QUEUE]: payload.jobs || [],
    [KEYS.SHELF_STATE]: payload.shelf_state || [],
    [KEYS.OCCUPANCY]: deriveOccupancy(payload.shelf_state),
  });

  // Bridge legacies
  if (payload.shelf_state) window.__SHELF_OCCUPIED__ = deriveOccupancy(payload.shelf_state);

  // 2) Handle Layout & Identity
  const linfo = payload.layout_info;
  if (linfo) {
    const caps = linfo.cell_capacities || window.CELL_CAPACITIES || {};
    const config = linfo.shelf_config || window.SHELF_CONFIG || {};

    const inactive = {};
    if (linfo.dynamic_layout) {
      for (const [k, v] of Object.entries(linfo.dynamic_layout)) {
        if (v.active === false) {
          const m = k.match(/L(\d+)B(\d+)/);
          if (m) inactive[`${m[1]}-${m[2]}`] = true;
        }
      }
    }

    store.set(KEYS.LAYOUT, {
      config,
      capacities: caps,
      inactive,
      total_levels: Object.keys(config).length,
      max_blocks: Math.max(0, ...Object.values(config).map(Number))
    });

    // Bridge
    window.CELL_CAPACITIES = caps;
    window.SHELF_CONFIG = config;
    window.INACTIVE_CELLS = inactive;
  }

  const pConfig = payload.config || {};
  if (pConfig.shelf_name || pConfig.shelf_id) {
    const name = pConfig.shelf_name || window.SHELF_NAME;
    const id = pConfig.shelf_id || window.SHELF_ID;
    store.set(KEYS.CONFIG, { ...store.get(KEYS.CONFIG), shelf_name: name, shelf_id: id });
    if (name) localStorage.setItem('shelf_name', name);
    if (id) localStorage.setItem('shelf_id', id);
  }

  // 3) UI Logic (Now handled by store subscribers)
};

// ====== Store Subscriptions ======
store.subscribe(KEYS.GATEWAY_ONLINE, (online) => {
  updateGatewayStatusUI(online);
});

function updateGatewayStatusUI(online) {
  const dot = document.getElementById('gateway-status-dot');
  const text = document.getElementById('gateway-status-text');

  if (online) {
    if (dot) {
      dot.style.backgroundColor = '#28a745'; // Success green
      dot.style.boxShadow = '0 0 8px rgba(40, 167, 69, 0.5)';
    }
    if (text) {
      text.textContent = 'Connected';
      text.style.color = '#155724';
    }
  } else {
    if (dot) {
      dot.style.backgroundColor = '#dc3545'; // Error red
      dot.style.boxShadow = '0 0 8px rgba(220, 53, 69, 0.5)';
    }
    if (text) {
      text.textContent = 'Disconnected';
      text.style.color = '#721c24';
    }
  }
}

HANDLERS['lot:activated'] ||= ({ payload }) => {
  const lot = normalizeLotPayload(payload);
  store.set(KEYS.ACTIVE_LOT, lot);
  try { window.startRefreshTimer?.(); } catch { }
};

HANDLERS['lot:progress'] ||= ({ payload }) => {
  const lot = normalizeLotPayload(payload);
  if (lot) store.set(KEYS.ACTIVE_LOT, lot);

  // 1. Update Error Pings in Store if wrong position (decoupled)
  if (payload && payload.ok === false && payload.reason === 'wrong_position') {
    const pressed = String(payload.position || '').toUpperCase();
    const m = pressed.match(/L(\d+)B(\d+)/);
    if (m) {
      const targetKey = `L${m[1]}B${m[2]}`;
      const pings = { ...store.get(KEYS.ERROR_PINGS) };
      pings[targetKey] = Date.now();
      store.set(KEYS.ERROR_PINGS, pings);
    }
    try { window.showNotification?.(`Wrong position: ${payload.position}`, 'error'); } catch { }
  }

  // Activity detected (at shelf)
  try { window.startRefreshTimer?.(); } catch { }
};

HANDLERS['lot:completed'] ||= ({ payload }) => {
  const lotNo = String(payload?.lot_no || '');
  console.log('[WS] Received lot:completed', lotNo);

  // 1. Optimistic removal from Store
  if (lotNo) {
    const current = store.get(KEYS.QUEUE) || [];
    const filtered = current.filter(j => String(j.lot_no) !== lotNo);
    store.set(KEYS.QUEUE, filtered);
  }

  // 2. Clear Active State
  store.set(KEYS.ACTIVE_LOT, null);
  store.set(KEYS.ACTIVE_JOB, null);

  // ✅ Clear any sticky Error Pings
  [window.__WRONG_BTN_TIMERS__, window.__WRONG_BTN_TIMERS_WS__].forEach(m => {
    if (m) { m.forEach(t => clearTimeout(t)); m.clear(); }
  });

  // 3. UI logic
  try {
    if (typeof window.showLotCompletionPopup === 'function') {
      window.showLotCompletionPopup(lotNo);
    } else {
      window.showNotification?.(`LOT ${lotNo} completed`, 'success');
    }
  } catch { }

  // 4. State update handles the rest
  try {
    if (typeof window.goToQueueSelection === 'function') {
      window.goToQueueSelection();
    }
  } catch { }

  try { window.startRefreshTimer?.(); } catch { }
};

HANDLERS['lot:cancelled'] ||= ({ payload }) => {
  const lotNo = payload?.lot_no;
  console.log('[WS] Lot cancelled:', lotNo);

  // 1. Clear session
  if (typeof setActiveLotSessionSafe === 'function') {
    setActiveLotSessionSafe(null);
  }
  if (typeof window.clearActiveJob === 'function') {
    window.clearActiveJob();
  }

  // ✅ Clear any sticky Error Pings in Store
  store.set(KEYS.ERROR_PINGS, {});

  // 2. Notification
  try { window.showNotification?.(`LOT ${lotNo || ''} cancelled`, 'info'); } catch { }

  // 3. State update (already handled by window call or previous handlers)
  try { window.startRefreshTimer?.(); } catch { }
};

HANDLERS['job:removed'] = ({ payload }) => {
  const lotNo = payload?.lot_no;
  console.log('[WS] Job removed:', lotNo);

  if (lotNo) {
    // 1. Remove from Queue store
    const currentQueue = store.get(KEYS.QUEUE) || [];
    const newQueue = currentQueue.filter(j => String(j.lot_no) !== String(lotNo));
    store.set(KEYS.QUEUE, newQueue);

    // 2. If this was the active lot, clear it
    const active = store.get(KEYS.ACTIVE_LOT);
    if (active && String(active.lot_no) === String(lotNo)) {
      store.set(KEYS.ACTIVE_LOT, null);
      if (typeof window.clearActiveJob === 'function') window.clearActiveJob();
    }

    // 3. Notify & Refresh
    try { window.showNotification?.(`Job ${lotNo} removed`, 'info'); } catch { }
    refreshUI();
  }
};

HANDLERS['layout_updated'] ||= async ({ payload }) => {
  console.log('[WS] Layout updated, refreshing config and grid...', payload);
  try {
    // 1. Reload the global config (SHELF_CONFIG, etc.)
    if (typeof window.loadShelfConfig === 'function') {
      await window.loadShelfConfig({ preferGatewayFirst: true });
    }

    // 2. Re-create the underlying grid structure (DOM levels/blocks)
    if (typeof window.createShelfGridStructure === 'function') {
      window.createShelfGridStructure();
    }

    // 3. Render contents & highlights
    refreshUI();

    try { window.showNotification?.('Layout synchronized from Gateway', 'success'); } catch { }
  } catch (e) {
    console.error('[WS] layout_updated handler failed:', e);
  }
};

HANDLERS['lot:complete:result'] ||= ({ payload }) => {
  // status: success/partial/fail/error (ขึ้นกับ lot_complete.py)
  const st = payload?.status || 'success';
  const msg = payload?.message || 'complete result';
  try { window.showNotification?.(`📡 Complete: ${st} • ${msg}`, st === 'success' ? 'success' : 'warning'); } catch { }
};
HANDLERS.initial_state = (msg) => {
  const p = msg.payload || {};
  // active
  const active = p.active || null;
  const lot = active ? normalizeLotPayload(active) : null;
  setActiveLotSessionSafe(lot);

  // LED state
  if (p.led_state) {
    window.__LED_STATE__ = p.led_state;
  }

  refreshUI();
};

HANDLERS['new_job'] = ({ payload }) => {
  console.log('[WS] New job received', payload);
  if (!payload) return;

  const current = store.get(KEYS.QUEUE) || [];
  // Basic deduplication
  const exists = current.find(j =>
    String(j.lot_no) === String(payload.lot_no) &&
    String(j.level) === String(payload.level) &&
    String(j.block) === String(payload.block)
  );

  if (!exists) {
    store.set(KEYS.QUEUE, [...current, payload]);

    // Notify user
    try { window.showNotification?.(`New Job: ${payload.lot_no}`, 'info'); } catch { }

    // Refresh Grid/Pager
    refreshUI();
  }
};

// ---------- helper ส่งข้อความ ----------
export function wsSend(obj) {
  try {
    const s = WS_STATE.socket;
    if (s && s.readyState === 1) {
      s.send(JSON.stringify(obj));
      return true;
    }
  } catch { }
  return false;
}
if (!window.wsSend) window.wsSend = wsSend;


// ---------- parse & dispatch ----------
function dispatchMessage(ev) {
  let msg;
  try {
    msg = JSON.parse(ev.data);
  } catch {
    // ปล่อยให้ legacy handler จัดการกรณีเป็น string/raw
  }

  // 1) legacy single handler (ของเก่า)
  try {
    if (typeof window.__onWsMessage === 'function') {
      window.__onWsMessage(ev);
    }
  } catch (err) {
    console.error('[WS] __onWsMessage error:', err);
  }

  if (!msg || !msg.type) return; // ไม่มี type → ไม่ route ต่อ

  // 2) registry-based dispatch
  const fn = HANDLERS[msg.type];
  if (typeof fn === 'function') {
    try { fn(msg); } catch (e) { console.error(`[WS] handler "${msg.type}" error:`, e); }
    return;
  }

  // 3) เผื่อมี switch-case เดิมที่ผูกไว้กับ ws.onmessage ที่อื่น — ปล่อยผ่าน
  // (เราใช้ addEventListener ไม่ทับของเดิม)
  // ถ้าอยาก debug:
  // console.debug('[WS] no handler for type:', msg.type, msg);
}

export function setupWebSocketSafe() {
  // ถ้ามี socket ที่กำลังเชื่อม (CONNECTING) หรือเชื่อมแล้ว (OPEN) → ไม่เปิดซ้ำ
  if (WS_STATE.socket && (WS_STATE.socket.readyState === 0 || WS_STATE.socket.readyState === 1)) {
    return WS_STATE.socket;
  }

  const url = wsURL();
  const ws = new WebSocket(url);
  WS_STATE.socket = ws;

  ws.addEventListener('open', () => {
    WS_STATE.retry = 0;
    console.log('[WS] WebSocket connected (safe)');
    store.set(KEYS.GATEWAY_ONLINE, true);

    // ขอ snapshot ทันที
    try { ws.send(JSON.stringify({ type: 'ui:request_snapshot', payload: {} })); } catch { }
  });


  ws.addEventListener('message', (ev) => {
    try { dispatchMessage(ev); }
    catch (err) { console.error('[WS] WS safe handler error:', err); }
  });

  ws.addEventListener('close', () => {
    console.warn('[WS] WebSocket disconnected. Reconnecting...');
    store.set(KEYS.GATEWAY_ONLINE, false);
    scheduleReconnect();
  });

  ws.addEventListener('error', (e) => {
    console.error('[WS ] WebSocket error:', e);
    try { ws.close(); } catch { }
  });

  return ws;
}

// ตัวช่วยให้ start ได้ครั้งเดียว โดย “reuse” setupWebSocket เดิมถ้ามี
export function startWebSocketOnce() {
  if (WS_STATE.started) return;
  WS_STATE.started = true;

  if (typeof window.setupWebSocket === 'function') {
    // 1) เรียกของเดิม
    const legacy = window.setupWebSocket();

    // 2) พยายาม "ยึด socket" จาก legacy
    // รองรับหลายชื่อที่มักใช้ในโค้ดเดิม
    const s =
      legacy?.socket ||
      legacy?.ws ||
      window.__WS_SOCKET__ ||
      window.ws ||
      window.__ws ||
      null;

    if (s && (s.readyState === 0 || s.readyState === 1)) {
      WS_STATE.socket = s;
      try { s.addEventListener('message', dispatchMessage); } catch { }
      try {
        if (s.readyState === 1) {
          s.send(JSON.stringify({ type: 'ui:request_snapshot', payload: {} }));
        } else {
          s.addEventListener('open', () => {
            try { s.send(JSON.stringify({ type: 'ui:request_snapshot', payload: {} })); } catch { }
          }, { once: true });
        }
      } catch { }
      console.info('[WS] started via legacy socket (exposed)');
    } else {
      console.warn('[WS] legacy setupWebSocket() did not expose socket; using safe bootstrap');
      const safe = setupWebSocketSafe();
      console.info('[WS] started via safe bootstrap', safe?.readyState);
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      const s = WS_STATE.socket;
      if (!s || s.readyState === 2 || s.readyState === 3) {
        scheduleReconnect();
      }
    }
  });
}

// ตัวช่วย: เริ่มหลัง app พร้อม (ถ้า app:ready ยิงแล้ว จะ start ทันที)
export function startWebSocketWhenReady() {
  const run = () => startWebSocketOnce();
  if (window.__APP_READY__) run();
  else window.addEventListener('app:ready', run, { once: true });
}
try { startWebSocketWhenReady(); } catch { }

// เมื่อ FE ตั้ง active lot session -> สั่ง BE start button + เปิด LED targets ผ่าน WS
if (!window.onLotActivated) {
  window.onLotActivated = (session) => {
    if (!session?.lot_no) return;
    window.wsSend?.({ type: 'lot:activate', payload: { lot_no: session.lot_no } });
  };
}
