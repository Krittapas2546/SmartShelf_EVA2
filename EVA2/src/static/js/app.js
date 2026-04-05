// /static/js/app.js
const V = window.__BUILD__ || 'dev23';

/* 0) Bootstrap flags & perf */
window.__USE_MODULES__ = (window.__USE_MODULES__ ?? true);
console.info('[LOAD] app.js v=' + V);
performance.mark('app:start');

if (!window.__USE_MODULES__) {
  console.info('[App] modules disabled; stop boot');
} else {
  const t0 = performance.now();

  // ---------- helpers ----------
  const delay = (ms) => new Promise(r => setTimeout(r, ms));
  function loadClassicScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  async function domReady() {
    if (document.readyState === 'loading') {
      await new Promise(res => document.addEventListener('DOMContentLoaded', res, { once: true }));
    }
  }
  async function tryImport(path, label) {
    try { return await import(path); }
    catch (e) { console.warn(`[App] import failed: ${label || path}`, e); return null; }
  }

  // ---------- 1) โหลดคอนฟิกหลัก (await) ----------
  const configMod = await import(`./services/config.js?v=${V}`);
  const loadShelfConfigFn =
    (configMod && typeof configMod.loadShelfConfig === 'function')
      ? configMod.loadShelfConfig
      : (typeof window.loadShelfConfig === 'function' ? window.loadShelfConfig : null);

  if (!loadShelfConfigFn) {
    console.error('[App] loadShelfConfig not found. module keys =', Object.keys(configMod || {}));
    throw new Error('loadShelfConfig not available');
  }
  await loadShelfConfigFn({ preferGatewayFirst: true });

  // ---------- 2) ยืนยัน/ระบุ shelf_id (bind to window & storage) ----------
  (function ensureShelfIdentity() {
    const sid = window.SHELF_ID || window.SHELF_RESPONSE?.shelf_id || localStorage.getItem('shelf_id');
    const sname = window.SHELF_NAME || window.SHELF_RESPONSE?.shelf_name || localStorage.getItem('shelf_name') || sid;
    if (sid) { window.SHELF_ID = String(sid); try { localStorage.setItem('shelf_id', window.SHELF_ID); } catch { } }
    if (sname) { window.SHELF_NAME = String(sname); try { localStorage.setItem('shelf_name', window.SHELF_NAME); } catch { } }
  })();

  // ---------- 3) เตรียม store & services (มาก่อน UI) ----------
  const storeMod = await tryImport(`./core/store.js?v=${V}`, 'core/store');

  // ---------- 4) เปิด WebSocket “ก่อน mount UI” และรอ hydrate (WS-first, fallback REST) ----------
  async function hydrateStateWSFirst(timeoutMs = 1500) {
    const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';

    let done = false;
    return await new Promise(async (resolve) => {
      let timer = setTimeout(async () => {
        if (done) return;
        console.warn('[App] WS state:snapshot timeout; fallback REST');
        done = true;
        try {
          // fallback: ดึงผ่าน services/shelfState (ถ้ามี)
          const shelfStateSvc = await tryImport(`./services/shelfState.js?v=${V}`, 'services/shelfState');
          const rs = await shelfStateSvc?.restoreShelfState?.();
          // เขียนผ่าน store ถ้ามี
          if (storeMod && storeMod.store) {
            storeMod.store.patch({
              [storeMod.KEYS.SHELF_STATE]: rs?.shelf_state || [],
              [storeMod.KEYS.QUEUE]: rs?.jobs || []
            });
          }
          resolve({ via: 'rest', ok: !!rs?.success, detail: rs });
        } catch (e) {
          resolve({ via: 'rest', ok: false, error: e.message });
        }
      }, timeoutMs);

      try {
        const ws = new WebSocket(url);
        window.__WS_SOCKET__ = ws;
        window.ws = ws; // optional เผื่อโค้ดเก่าอ้าง window.ws
        ws.addEventListener('open', () => console.log('[App] WS opened (pre-mount)'));
        ws.addEventListener('message', async (ev) => {
          try {
            const data = JSON.parse(ev.data);
            if (data?.type === 'state:snapshot' && !done) {
              done = true;
              clearTimeout(timer);

              const lots = Array.isArray(data.payload?.lots) ? data.payload.lots : [];
              const active = data.payload?.active || null;

              // 1) Bulk update the store
              if (storeMod && storeMod.store) {
                const updates = {
                  [storeMod.KEYS.ACTIVE_LOT]: active ? {
                    lot_no: active.lot_no,
                    trn_status: String(active.trn_status ?? '0'),
                    place_flg: String(active.place_flg ?? '').trim(),
                    mode: (String(active.place_flg ?? '').trim() === '1') ? 'place' : 'pick',
                    positions: Array.isArray(active.positions) ? active.positions : [],
                    remaining: Array.isArray(active.remaining) ? active.remaining : [],
                  } : null,
                  [storeMod.KEYS.QUEUE]: Array.isArray(data.payload?.jobs) ? data.payload.jobs : [],
                  [storeMod.KEYS.SHELF_STATE]: Array.isArray(data.payload?.shelf_state) ? data.payload.shelf_state : []
                };

                // Add layout info if present
                const linfo = data.payload?.layout_info;
                if (linfo) {
                  const config = linfo.shelf_config || window.SHELF_CONFIG || {};
                  updates[storeMod.KEYS.LAYOUT] = {
                    config,
                    capacities: linfo.cell_capacities || window.CELL_CAPACITIES || {},
                    inactive: {}, // Will be updated by ws.js or config.js logic later
                    total_levels: Object.keys(config).length,
                    max_blocks: Math.max(0, ...Object.values(config).map(Number))
                  };
                }

                storeMod.store.patch(updates);
              }

              try { ws.close(); } catch { }
              resolve({ via: 'ws', ok: true, counts: { lots: lots.length, active: !!data.payload?.active_lot } });
            }
          } catch { }
        });
        ws.addEventListener('close', () => !done && console.log('[App] WS closed before initial_state'));
        ws.addEventListener('error', () => !done && console.log('[App] WS error before initial_state'));
      } catch (e) {
        clearTimeout(timer);
        try {
          const shelfStateSvc = await tryImport(`./services/shelfState.js?v=${V}`, 'services/shelfState');
          const rs = await shelfStateSvc?.restoreShelfState?.();
          if (storeMod && storeMod.store) {
            storeMod.store.patch({
              [storeMod.KEYS.SHELF_STATE]: rs?.shelf_state || [],
              [storeMod.KEYS.QUEUE]: rs?.jobs || []
            });
          }
          resolve({ via: 'rest', ok: !!rs?.success, detail: rs });
        } catch (err) {
          resolve({ via: 'rest', ok: false, detail: { message: 'no snapshot; rest fallback disabled in lot-only' } });
        }
      }
    });
  }

  const hydrateResult = await hydrateStateWSFirst(1500);
  console.info('[App] hydrate result:', hydrateResult);

  // ---------- 5) Preload UI modules (ESM) แบบ non-blocking ----------
  const gridModP = tryImport(`./ui/shelfGrid.js?v=${V}`, 'ui/shelfGrid');
  const prevModP = tryImport(`./ui/cellPreview.js?v=${V}`, 'ui/cellPreview');
  const queueModP = tryImport(`./ui/queue.js?v=${V}`, 'ui/queue');
  const notifModP = tryImport(`./ui/notifications.js?v=${V}`, 'ui/notifications');
  const barcodeMod = tryImport(`./ui/barcodeScanner.js?v=${V}`, 'ui/barcodeScanner');
  const pagerMod = tryImport(`./ui/queuePager.js?v=${V}`, 'ui/queuePager');

  // utilities/services ที่เหลือ
  try { await import(`./services/api.js?v=${V}`); } catch { }
  try { await import(`./services/capacity.js?v=${V}`); } catch { }
  try { await import(`./services/autoRefresh.js?v=${V}`); } catch { }
  try { await import(`./lib/barcode.js?v=${V}`); } catch { }
  try { await import(`./lib/storage.js?v=${V}`); } catch { }

  // ---------- 6) DOM ready → Mount “skeleton” ----------
  await domReady();
  try {
    const gridModForName = await gridModP;
    if (gridModForName?.initializeShelfName) {
      await gridModForName.initializeShelfName();
    }
  } catch { }

  // ---------- 7) โหลด adapter / wiring ที่จำเป็น ----------

  try {
    const [gridMod, prevMod, queueMod] = await Promise.all([gridModP, prevModP, queueModP]);
    await notifModP;
    const bMod = await barcodeMod;
    if (bMod?.setupBarcodeScanner) {
      bMod.setupBarcodeScanner();
    }
    await pagerMod;

    if (gridMod) {
      window.createShelfGridStructure = gridMod.createShelfGridStructure;
      window.renderShelfGrid = gridMod.renderShelfGrid;
      if (gridMod.initializeShelfName) window.initializeShelfName = gridMod.initializeShelfName;
    }
    if (prevMod) window.renderCellPreview = prevMod.renderCellPreview;

    if (storeMod) {
      window.setQueue = storeMod.setQueue || window.setQueue;
      window.setShelfState = storeMod.setShelfState || window.setShelfState;
      window.clearActiveJob = storeMod.clearActiveJob || window.clearActiveJob;
    }

    // Queue bridges (ให้ legacy HTML ยังเรียกได้)
    if (queueMod) {
      window.renderQueueSelectionView = queueMod.renderQueueSelectionView || window.renderQueueSelectionView;
      window.updateQueueNotificationButton = queueMod.updateQueueNotificationButton || window.updateQueueNotificationButton;
      if (!window.getQueue) window.getQueue = queueMod.getQueue;
      if (!window.setQueue) window.setQueue = queueMod.setQueue;
      window.activateLotFromQueue = (idx) => window.activateJobFromQueue?.(idx);
      window.toggleQueueView = queueMod.toggleQueueView || window.toggleQueueView;
    }

    // guard ของเก่าที่ยังไม่ย้าย
    if (typeof window.loadPendingJobsFromGateway !== 'function') {
      window.loadPendingJobsFromGateway = async () => ({ success: true, added: 0, skipped: 0, total: 0 });
    }
  } catch (e) {
    console.warn('[App] UI module wire failed:', e);
  }

  // (ถอดทิ้ง) ไม่โหลด ui_logic อีกต่อไป

  // 👉 โหลด navigation module (ทับ renderAll เดิม)
  try {
    await import(`./ui/navigation.js?v=${V}`);
  } catch (e) {
    console.warn('[App] navigation module failed:', e);
  }



  // ---------- 8) Hydrate → Render ครั้งเดียว ----------
  try {
    if (typeof window.renderAll === 'function') {
      window.renderAll();
    } else {
      window.createShelfGridStructure?.();
      window.renderShelfGrid?.();
    }
  } catch (e) {
    console.warn('[App] initial render failed:', e);
  }

  // ---------- 9) dispatch app:ready (barrier signal) ----------
  window.__APP_READY__ = true;
  window.dispatchEvent(new Event('app:ready'));
  console.info('[App] dispatched app:ready');

  // ---------- 10) เปิด WS ตัวจริง ----------
  try {
    const ws = await tryImport(`./services/ws.js?v=${V}`, 'services/ws');
    // ห้ามตั้ง window.setupWebSocket ให้เรียก startWebSocketOnce (มันวน)
    // ให้เริ่มผ่าน safe bootstrap ตรง ๆ
    ws?.setupWebSocketSafe?.();       // สร้าง WS และผูก dispatchMessage
    ws?.startWebSocketWhenReady?.();  // กันกรณี future
  } catch (e) {
    console.warn('[App] ws bootstrap failed:', e);
  }

  // ---------- 11) งานตามหลัง (non-critical) ----------
  // หมายเหตุ: ถ้า queue_sync_patch.js พึ่งพา ui_logic ให้ถอดออกด้วย
  await loadClassicScript(`/static/js/legacy/queue_sync_patch.js?v=${V}`).catch(() => { });
  setTimeout(() => {
    try {
      window.updateQueueNotificationButton?.();
      window.createShelfGridStructure?.();
      window.renderShelfGrid?.();
    } catch { }
  }, 60);

  // ---------- 11.2) Start Auto-Refresh Service ----------
  try {
    if (typeof window.initAutoRefresh === 'function') {
      window.initAutoRefresh();
    }
  } catch (e) {
    console.warn('[App] AutoRefresh init failed:', e);
  }

  // perf end
  performance.mark('app:done');
  const bootTime = performance.now() - t0;
  console.info('[App] boot done in', bootTime.toFixed(1), 'ms');

  // Telemetry: Report UI Boot Time to backend
  try {
    const { apiClient } = await import(`./services/api.js?v=${V}`);
    apiClient.post('/api/system/report_boot', { boot_time_ms: Math.round(bootTime) }).catch(() => { });
  } catch { }

  // ---------- 11.1) (optional) Debug Position Code Loader ----------
  // เปิดเฉพาะตอนที่ตั้ง flag จากภายนอก เช่น DevTools:
  window.ENABLE_SHELF_DEBUG_KEYS = false // ตั้ง true เพื่อเปิดใช้
  if (window.ENABLE_SHELF_DEBUG_KEYS) {
    try {
      const dbg = await tryImport(`./services/debugKeyboard.js?v=${V}`, 'services/debugKeyboard');
      dbg?.enableDebugKeyboard?.();
      console.info('[App] Debug key-capture enabled');
    } catch (e) {
      console.warn('[App] debugKeyboard load failed:', e);
    }
  }

}
