import { store, KEYS, getShelfState, getLotsInCell, getActiveJob } from '../core/store.js';
import { apiClient } from '../services/api.js';

// ====== utils ======
function qid(id) { return document.getElementById(id); }
function qs(sel) { return document.querySelector(sel); }
function capOf(level, block) {
  const layout = store.get(KEYS.LAYOUT) || {};
  const caps = layout.capacities || window.CELL_CAPACITIES || {};
  const n = Number(caps[`${level}-${block}`]);
  return Number.isFinite(n) && n > 0 ? n : 24;
}
function isGenericName(name) {
  if (!name) return true;
  const n = String(name).toUpperCase().trim();
  return n === 'SHELF' || n === 'UNKNOWN' || n === 'UNDEFINED' || n === '';
}

function setShelfTitle(name) {
  const newName = String(name || '').trim();

  // 1. Check if we already have a "locked" (specific) name in the UI
  const currentText = qid('shelfTitle')?.textContent?.trim();

  // ✅ LOCKING LOGIC: If we have a specific name (not generic), and the new one is generic -> ignore
  if (!isGenericName(currentText) && isGenericName(newName)) {
    console.debug('[Grid] Blocking shelf title reversion:', currentText, '->', newName);
    return;
  }

  // 2. If we have a specific name and the new one is DIFFERENT but also specific, we update (allows renaming)
  // OR if current is generic and new is specific, we update.

  const text = newName || currentText || 'Shelf';

  [qid('shelfTitle'), qid('queueShelfTitle')].forEach(el => {
    if (el) el.textContent = text;
  });
  document.querySelectorAll('.shelf-title').forEach(el => el.textContent = text);
}
function getActiveLotForGrid() {
  try { return store.get(KEYS.ACTIVE_LOT) || window.getActiveLotSession?.() || window.__ACTIVE_LOT__ || null; }
  catch { return null; }
}

function parsePos(p) {
  if (!p) return null;
  if (typeof p === 'object') {
    const L = Number(p.level), B = Number(p.block);
    return (Number.isFinite(L) && Number.isFinite(B)) ? { level: L, block: B } : null;
  }
  const s = String(p).toUpperCase().trim();
  let m = s.match(/L(\d+)\s*B(\d+)/);
  if (m) return { level: Number(m[1]), block: Number(m[2]) };
  const parts = s.split('-');
  if (parts.length === 2) {
    const L = Number(parts[0]), B = Number(parts[1]);
    return (Number.isFinite(L) && Number.isFinite(B)) ? { level: L, block: B } : null;
  }
  return null;
}
function keyOf(L, B) { return `${L}-${B}`; }

// ===== Safe Preview Dispatcher (lock preview to active job or active lot) =====
function openCellPreviewSafely({ level, block, lots }) {
  const job = getActiveJob();
  const activeLot = getActiveLotForGrid();

  if (!job && !activeLot) {
    // ไม่มีงาน → เปิดตาม cell ที่คลิกปกติ
    window.renderCellPreview?.({ level, block, lots });
    return;
  }

  // --- Case 1: Active Job (AUTHORITATIVE) ---
  if (job) {
    const jobLevel = Number(job.level ?? job.target_level ?? job.to_level ?? job.dest_level ?? job.lvl);
    const jobBlock = Number(job.block ?? job.target_block ?? job.to_block ?? job.dest_block ?? job.blk);
    const jobType = String(job.job_type ?? job.type ?? job.action ?? job.mode ?? '').toLowerCase();
    const isPlace = String(job.place_flg ?? job.is_place ?? job.place ?? job.isPlace ?? '').trim() === '1' || jobType === 'place';

    // ถ้าคลิกไม่ใช่ target cell → บังคับแสดง target cell แทน
    if (level !== jobLevel || block !== jobBlock) {
      const targetLots = (typeof getLotsInCell === 'function') ? getLotsInCell(jobLevel, jobBlock) : [];
      window.renderCellPreview?.({
        level: jobLevel,
        block: jobBlock,
        lots: targetLots,
        targetLotNo: job.lot_no,
        isPlaceJob: isPlace
      });
      return;
    }

    // คลิกโดน target จริง → เปิดตามปกติแต่ส่ง targetLotNo ให้ด้วย
    window.renderCellPreview?.({
      level, block, lots,
      targetLotNo: job.lot_no,
      isPlaceJob: isPlace
    });
    return;
  }

  // --- Case 2: Active Lot (Session based) ---
  if (activeLot) {
    const rem = activeLot.remaining || [];
    const remArray = (rem instanceof Set ? Array.from(rem) : rem).map(parsePos).filter(Boolean);
    const remKeys = new Set(remArray.map(p => keyOf(p.level, p.block)));

    const isPlace = String(activeLot.mode ?? '').toLowerCase() === 'place';
    const isTarget = remKeys.has(keyOf(level, block));

    if (isTarget) {
      // คลิกโดน target หนึ่งใน lot → เปิด preview ของอันนั้น
      window.renderCellPreview?.({
        level, block, lots,
        targetLotNo: activeLot.lot_no,
        isPlaceJob: isPlace
      });
    } else {
      // คลิกอย่างอื่น → บังคับแสดง target แรกที่ยังเหลืออยู่ (เพื่อไม่ให้ preview กระโดดหนี lot session)
      const sortedRem = [...remArray].sort((a, b) => (a.block - b.block) || (a.level - b.level));
      const first = sortedRem[0];
      if (first) {
        const targetLots = (typeof getLotsInCell === 'function') ? getLotsInCell(first.level, first.block) : [];
        window.renderCellPreview?.({
          level: first.level,
          block: first.block,
          lots: targetLots,
          targetLotNo: activeLot.lot_no,
          isPlaceJob: isPlace
        });
      } else {
        // ไม่มีเหลือแล้ว (อาจจะเคลียร์แล้วแต่ UI ยังไม่รีเฟรช) → เปิดตามปกติ
        window.renderCellPreview?.({ level, block, lots });
      }
    }
  }
}

// ====== Dynamic sizing helpers (เฟรมคงที่ → คิดเฉพาะความสูงเซลล์จากพื้นที่ภายในเฟรม) ======
function computeCellHeight(levels) {
  const grid = document.getElementById('shelfGrid');
  // ใช้ความสูงจริงของกริด (หลังจากถูกยืดเป็น 100% ของเฟรมแล้ว)
  const gridH = grid?.clientHeight || (() => {
    const frame = document.querySelector('.shelf-frame');
    return frame ? parseFloat(getComputedStyle(frame).height) : 560;
  })();

  const PAD = 20;   // padding ภายใน #shelfGrid (ดูสไตล์ set ใน createShelfGridStructure)
  const GAPY = 14;   // ช่องว่างระหว่างแถว (ต้องเท่ากับ grid.style.gap)
  const cellH = Math.max(64, Math.floor(
    (gridH - PAD * 2 - GAPY * Math.max(levels - 1, 0)) / Math.max(levels, 1)
  ));
  return cellH;
}

// สูงภายในที่ใช้วาดแท่ง (ลบ padding/ขอบเล็กน้อย)
function cellInnerMaxBarHeight(cellEl) {
  // ใช้ค่า dynamic ที่ระบบคำนวณไว้เป็นหลัก
  const byVar = Number(window.__CELL_HEIGHT__);
  const h = Number.isFinite(byVar) && byVar > 0 ? byVar : (cellEl?.clientHeight || 90);
  // กันชนเผื่อ padding ฯลฯ
  return Math.max(24, Math.floor(h - 8));
}

// ใช้ "สไตล์เดิม" ของ target cell: .selected-task.pick / .selected-task.place
export function applyActiveLotHighlights() {
  const activeLot = getActiveLotForGrid();
  // เคลียร์คลาส target เดิมทั้งหมด (คง inactive/has-item ไว้)
  document.querySelectorAll('.shelf-cell').forEach(el => {
    el.classList.remove(
      'selected-task', 'pick', 'place',
      'wrong-location', 'highlight-error', 'error-ping'
    );
  });

  if (!activeLot) {
    // Also apply hardware offline highlights if no active lot
    applyHardwareHealthHighlights();
    return;
  }

  const { positions, remaining, mode, trn_status } = activeLot;
  // console.log(activeLot);
  const modeNorm = String(activeLot.mode ?? activeLot.job_type ?? activeLot.type ?? activeLot.action ?? '').toLowerCase().trim();
  const flagNorm = String(activeLot.place_flg ?? activeLot.is_place ?? activeLot.place ?? '').trim();
  const isPlace = flagNorm === '1' || modeNorm === 'place';
  const remSet = new Set(
    (remaining instanceof Set ? Array.from(remaining) : (remaining || []))
      .map(parsePos)
      .filter(Boolean)
      .map(p => keyOf(p.level, p.block))
  );
  (positions || []).map(parsePos).filter(Boolean).forEach(p => {
    const cell = document.querySelector(`.shelf-cell[data-level="${p.level}"][data-block="${p.block}"]`);
    if (!cell || cell.classList.contains('inactive-cell')) return;

    const key = keyOf(p.level, p.block);
    if (remSet.has(key)) {
      // Still needs to be done -> Show target highlight
      cell.classList.add('selected-task');
      cell.classList.add(isPlace ? 'place' : 'pick');
    }
  });

  // Restore active manual error pings
  const timerMaps = [window.__WRONG_BTN_TIMERS__, window.__WRONG_BTN_TIMERS_WS__];
  timerMaps.forEach(map => {
    if (map && map.size > 0) {
      map.forEach((val, key) => {
        const parts = key.match(/L(\d+)B(\d+)/);
        if (parts) {
          const errorCell = document.querySelector(`.shelf-cell[data-level="${parts[1]}"][data-block="${parts[2]}"]`);
          if (errorCell) {
            if (map === window.__WRONG_BTN_TIMERS_WS__) errorCell.classList.add('error-ping');
            else errorCell.classList.add('wrong-location');
          }
        }
      });
    }
  });

  // Apply hardware offline highlights
  applyHardwareHealthHighlights();
}
if (!window.applyActiveLotHighlights) window.applyActiveLotHighlights = applyActiveLotHighlights;

export function applyHardwareHealthHighlights() {
  const health = store.get(KEYS.HARDWARE_HEALTH) || window.__HARDWARE_HEALTH__;
  if (!health || !health.boards) return;

  const offlineAddrs = new Set(
    health.boards
      .filter(b => b.status !== 'online')
      .map(b => parseInt(b.address, 16))
  );

  if (offlineAddrs.size === 0) return;

  // Assuming we know which addr/pin map to which cell
  // The mapping is in pushbutton_reader.py: addr, pins (0-5)
  // We need to know the mapping on the frontend.
  // jobs.py/pushbutton_reader.py sends position_mapping.

  // A simpler way: The backend can send 'offline_positions' 
  // or we can infer it if we have the button mapping.
  // For now, let's assume the backend included 'offline_positions' in health
  if (health.offline_positions) {
    health.offline_positions.forEach(pos => {
      const p = parsePos(pos);
      if (p) {
        const cell = document.querySelector(`.shelf-cell[data-level="${p.level}"][data-block="${p.block}"]`);
        if (cell) {
          cell.classList.add('hardware-offline');
          // Add a small label if needed
          if (!cell.querySelector('.offline-badge')) {
            const badge = document.createElement('div');
            badge.className = 'offline-badge';
            badge.textContent = 'OFFLINE';
            badge.style.cssText = `
              position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
              background: rgba(220, 53, 69, 0.8); color: white; padding: 2px 6px;
              border-radius: 4px; font-size: 10px; font-weight: bold; pointer-events: none;
            `;
            cell.appendChild(badge);
          }
        }
      }
    });
  }
}

// ====== add: updateCellSizes ======
export function updateCellSizes() {
  const cellHeight = Number(window.__CELL_HEIGHT__) || 90;

  document.querySelectorAll('.shelf-level').forEach(container => {
    container.style.height = `${cellHeight}px`;
  });

  document.querySelectorAll('.shelf-cell').forEach(cell => {
    const hasItem = cell.classList.contains('has-item');
    const isSelectedTask = cell.classList.contains('selected-task');
    const isWrongLocation = cell.classList.contains('wrong-location');
    const hasHighlightError = cell.classList.contains('highlight-error');

    // เพิ่ม
    const isPlace = cell.classList.contains('place');
    const isPick = cell.classList.contains('pick');

    if (hasItem) cell.classList.add('has-item');
    if (isSelectedTask) cell.classList.add('selected-task');
    if (isWrongLocation) cell.classList.add('wrong-location');
    if (hasHighlightError) cell.classList.add('highlight-error');

    // ✅ เพิ่ม
    if (isPlace) cell.classList.add('place');
    if (isPick) cell.classList.add('pick');
  });
}

if (!window.updateCellSizes) window.updateCellSizes = updateCellSizes;

export async function initializeShelfName() {
  // 1. Start with the "best remembered" name from localStorage
  let rememberedName = localStorage.getItem('shelf_name');
  let name = (rememberedName && !isGenericName(rememberedName))
    ? rememberedName
    : (window.SHELF_NAME || window.SHELF_ID || 'Shelf');

  // Immediately set UI to what we remember (best guess)
  setShelfTitle(name);

  // 2. Try authoritative identity from Gateway (via backend proxy)
  try {
    const data = await apiClient.get('/ShelfName');
    if (data && data.success) {
      if (data.shelf_name && !isGenericName(data.shelf_name)) {
        name = data.shelf_name;
        window.SHELF_NAME = name;
        localStorage.setItem('shelf_name', name);
      }
      if (data.shelf_id && !isGenericName(data.shelf_id)) {
        window.SHELF_ID = data.shelf_id;
        localStorage.setItem('shelf_id', data.shelf_id);
      }
      setShelfTitle(name);
      return name;
    }
  } catch (e) {
    console.warn('[Grid] /ShelfName check failed:', e);
  }

  // 3. Fallback to local config (only if we still don't have a specific name)
  if (isGenericName(name)) {
    try {
      const cfg = await apiClient.get('/api/shelf/config');
      if (cfg) {
        if (cfg.shelf_id && !isGenericName(cfg.shelf_id)) {
          window.SHELF_ID = cfg.shelf_id;
          localStorage.setItem('shelf_id', cfg.shelf_id);
          if (isGenericName(name)) name = cfg.shelf_id;
        }
        if (cfg.shelf_name && !isGenericName(cfg.shelf_name)) {
          window.SHELF_NAME = cfg.shelf_name;
          localStorage.setItem('shelf_name', cfg.shelf_name);
          name = cfg.shelf_name;
        }
      }
    } catch (e) {
      console.warn('[Grid] config fetch failed:', e);
    }
  }

  setShelfTitle(name);
  return name;
}

// ====== Grid structure ======
export function createShelfGridStructure() {
  const grid = qid('shelfGrid');
  if (!grid) return;
  grid.innerHTML = '';

  const layout = store.get(KEYS.LAYOUT) || {};
  const SHELF_CONFIG = layout.config || window.SHELF_CONFIG || {};
  const TOTAL_LEVELS = Number(layout.total_levels || Object.keys(SHELF_CONFIG).length || 0);
  const INACTIVE_CELLS = layout.inactive || window.INACTIVE_CELLS || {};

  // สไตล์กริด (คงของเดิม)
  Object.assign(grid.style, {
    display: 'flex',
    flexDirection: 'column',
    gap: '14px',
    padding: '10px',
    background: '#f8f9fa',
    border: '1px solid #dee2e6',
    width: '100%',
    height: '100%',
    boxSizing: 'border-box',
  });

  // 🔹 คิดความสูงเซลล์จาก "พื้นที่ในเฟรมคงที่"
  const cellHeight = computeCellHeight(TOTAL_LEVELS);
  window.__CELL_HEIGHT__ = cellHeight; // ให้ updateCellSizes ใช้ต่อ
  const gapSize = 4;

  for (let level = TOTAL_LEVELS; level >= 1; level--) {
    const blocks = Number(SHELF_CONFIG[level] || 0);

    const levelRow = document.createElement('div');
    levelRow.className = 'shelf-level';
    levelRow.dataset.level = level;
    Object.assign(levelRow.style, {
      display: 'flex',
      gap: `${gapSize}px`,
      height: `${cellHeight}px`,
      width: '100%',
      justifyContent: 'stretch',
    });

    for (let block = 1; block <= blocks; block++) {
      const cellKey = `${level}-${block}`;
      const isInactive = !!INACTIVE_CELLS[cellKey];

      const cell = document.createElement('div');
      cell.id = `cell-${level}-${block}`;
      cell.dataset.level = level;
      cell.dataset.block = block;
      cell.className = 'shelf-cell';
      Object.assign(cell.style, {
        flex: '1',
        height: '100%',
        borderRadius: '4px',
        boxShadow: '0 1px 2px rgba(0,0,0,0.1)',
        background: '#fff',
        border: '1px solid #e0e0e0',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'flex-end',
        overflow: 'hidden',
      });

      if (isInactive) {
        cell.classList.add('inactive-cell');
        Object.assign(cell.style, {
          backgroundColor: '#e0e0e0',
          border: '2px dashed #bbb',
          cursor: 'not-allowed',
          opacity: '0.7',
        });
      } else {
        cell.style.cursor = 'pointer';
        cell.addEventListener('click', () => {
          const o = (window.__SHELF_OCCUPIED__ || []).find(x => Number(x.level) === Number(level) && Number(x.block) === Number(block));
          const lots = Array.isArray(o?.lots) ? o.lots : getLotsInCell(level, block);
          openCellPreviewSafely({ level, block, lots });
        });
      }

      levelRow.appendChild(cell);
    }
    grid.appendChild(levelRow);
  }

  try { updateCellSizes(); } catch { }
  console.log(`[Grid] Created fixed-frame shelf grid: ${TOTAL_LEVELS} levels`, SHELF_CONFIG);
}

// ====== Paint lots/status ======
export function renderShelfGrid() {
  const grid = qid('shelfGrid');
  if (!grid) return;

  // 1. Gather all state
  const layout = store.get(KEYS.LAYOUT) || {};
  const INACTIVE = layout.inactive || window.INACTIVE_CELLS || {};
  const occ = store.get(KEYS.OCCUPANCY) || window.__SHELF_OCCUPIED__ || [];
  const occMap = new Map(occ.map(o => [`${Number(o.level)}-${Number(o.block)}`, o]));

  const activeJob = getActiveJob();
  const activeLot = getActiveLotForGrid(); // Helper to resolve store vs legacy

  // Prepare Active Job Matchers
  let jobL = null, jobB = null, isJobPlace = false;
  if (activeJob) {
    jobL = Number(activeJob.level ?? activeJob.target_level ?? activeJob.to_level ?? activeJob.dest_level ?? activeJob.lvl);
    jobB = Number(activeJob.block ?? activeJob.target_block ?? activeJob.to_block ?? activeJob.dest_block ?? activeJob.blk);
    const jType = String(activeJob.job_type ?? activeJob.type ?? activeJob.action ?? activeJob.mode ?? '').toLowerCase();
    isJobPlace = String(activeJob.place_flg ?? activeJob.is_place ?? activeJob.place ?? activeJob.isPlace ?? '').trim() === '1' || jType === 'place';
  }

  // Prepare Active Lot Matchers
  let lotRemSet = new Set();
  let isLotPlace = false;
  let hasActiveLot = false;
  if (!activeJob && activeLot) {
    hasActiveLot = true;
    isLotPlace = String(activeLot.mode ?? '').toLowerCase() === 'place';
    const rem = activeLot.remaining || [];
    const positions = (rem instanceof Set ? Array.from(rem) : rem).map(parsePos).filter(Boolean);
    positions.forEach(p => lotRemSet.add(keyOf(p.level, p.block)));
  }

  // 2. Single Pass Loop
  const allCells = grid.querySelectorAll('.shelf-cell');
  allCells.forEach(cell => {
    const L = Number(cell.dataset.level);
    const B = Number(cell.dataset.block);
    const key = `${L}-${B}`;

    // A. Reset Classes (Soft reset)
    cell.classList.remove(
      'has-item', 'occupied', 'selected-task',
      'place', 'pick', 'wrong-location', 'highlight-error', 'error-ping',
      'hardware-offline' // Will re-add if needed
    );

    // B. Inactive Check
    if (INACTIVE[key]) {
      cell.classList.add('inactive-cell');
      cell.innerHTML = ''; // Keep empty
      return; // Skip rest
    } else {
      cell.classList.remove('inactive-cell');
    }

    // C. Occupancy (Bars)
    const o = occMap.get(key);
    const used = o ? Math.max(0, Number(o.used) || 0) : 0;

    // Update data attributes
    if (used > 0) {
      const cap = Math.max(1, Number(o.capacity) || capOf(L, B));
      const ratio = Math.max(0, Math.min(1, used / cap));
      cell.classList.add('has-item', 'occupied');
      cell.dataset.used = String(used);
      cell.dataset.capacity = String(cap);
      cell.dataset.pct = String(o.pct ?? Math.round(ratio * 1000) / 10);

      // Update Bar (reuse existing or create new)
      let bar = cell.querySelector('.stacked-lot');
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'stacked-lot';
        cell.appendChild(bar);
      }
      const maxBarH = cellInnerMaxBarHeight(cell);
      const h = Math.max(2, Math.round(maxBarH * ratio));
      bar.style.height = `${h}px`;
      bar.title = `${used}/${cap} trays`;
    } else {
      // Clear if empty
      const bar = cell.querySelector('.stacked-lot');
      if (bar) bar.remove();
      cell.removeAttribute('data-used');
      cell.removeAttribute('data-capacity');
      cell.removeAttribute('data-pct');
    }

    // D. Active Job Highlight
    if (jobL === L && jobB === B) {
      cell.classList.add('selected-task', isJobPlace ? 'place' : 'pick');
    }

    // E. Active Lot Highlight (Only if no active job)
    if (hasActiveLot && lotRemSet.has(key)) {
      cell.classList.add('selected-task', isLotPlace ? 'place' : 'pick');
    }

    // F. Hardware Health & Error Pings
    // (Re-implemented inline or call logic? Calling logic is safer for complex maps)
  });

  // 3. Post-Loop: Apply Complex Overlays (Error Pings & Hardware Offline)
  // These rely on global maps or separate store keys that are sparse
  applyLegacyErrorPings();
  applyHardwareHealthHighlights();

  // 4. Ensure Preview (if active job exists)
  if (activeJob) {
    ensureActiveJobPreview(activeJob);
  } else if (hasActiveLot) {
    // 5. Auto Preview for Active Lot (if no job)
    // Find the first target cell (lowest block, then lowest level)
    const remArr = Array.from(lotRemSet).map(k => {
      const parts = k.split('-');
      return { level: Number(parts[0]), block: Number(parts[1]) };
    });

    // Sort: Block ASC, Level ASC (Left-to-Right, Bottom-to-Top)
    remArr.sort((a, b) => (a.block - b.block) || (a.level - b.level));
    const first = remArr[0];

    if (first) {
      // Ensure preview is open for this cell
      ensureActiveLotPreview(first.level, first.block, activeLot);
    }
  }
}

function ensureActiveLotPreview(level, block, lotSession) {
  const panel = document.getElementById('cellPreviewContainer');
  // Only auto-open if closed or empty
  if (!panel || (panel.style.display !== 'none' && panel.childElementCount > 0)) return;

  const lots = (typeof getLotsInCell === 'function') ? getLotsInCell(level, block) : [];
  window.renderCellPreview?.({
    level, block, lots,
    targetLotNo: lotSession.lot_no,
    isPlaceJob: String(lotSession.mode ?? '').toLowerCase() === 'place',
    newLotTrayCount: 0
  });
}

// Helper: Legacy Error Pings restoration
function applyLegacyErrorPings() {
  const timerMaps = [window.__WRONG_BTN_TIMERS__, window.__WRONG_BTN_TIMERS_WS__];
  timerMaps.forEach(map => {
    if (map && map.size > 0) {
      map.forEach((val, key) => {
        const parts = key.match(/L(\d+)B(\d+)/);
        if (parts) {
          const cell = document.querySelector(`.shelf-cell[data-level="${parts[1]}"][data-block="${parts[2]}"]`);
          if (cell) {
            if (map === window.__WRONG_BTN_TIMERS_WS__) cell.classList.add('error-ping');
            else cell.classList.add('wrong-location');
          }
        }
      });
    }
  });
}

function ensureActiveJobPreview(job) {
  const panel = document.getElementById('cellPreviewContainer');
  if (!panel || panel.style.display === 'none') {
    // Trigger reopen logic (simplified implementation of original)
    const jl = Number(job.level ?? job.lvl), jb = Number(job.block ?? job.blk);
    const lots = (typeof getLotsInCell === 'function') ? getLotsInCell(jl, jb) : [];
    window.renderCellPreview?.({
      level: jl, block: jb, lots,
      targetLotNo: job.lot_no,
      isPlaceJob: String(job.place_flg) === '1'
    });
  }
}

// ====== Store Subscriptions ======
store.subscribe(KEYS.SHELF_STATE, () => renderShelfGrid());
store.subscribe(KEYS.ACTIVE_LOT, () => renderShelfGrid());
store.subscribe(KEYS.HARDWARE_HEALTH, () => renderShelfGrid());
store.subscribe(KEYS.ACTIVE_JOB, () => renderShelfGrid());
store.subscribe(KEYS.LAYOUT, () => {
  createShelfGridStructure();
  renderShelfGrid();
});
store.subscribe(KEYS.OCCUPANCY, () => renderShelfGrid());
store.subscribe(KEYS.ERROR_PINGS, (pings) => {
  Object.keys(pings).forEach(cellKey => {
    // cellKey format: "L1B1"
    const [l, b] = cellKey.replace('L', '').split('B');
    const cellId = `cell-${l}-${b}`;
    const cell = document.getElementById(cellId);
    if (cell) {
      cell.classList.remove('error-ping');
      void cell.offsetWidth;
      cell.classList.add('error-ping');
      setTimeout(() => cell.classList.remove('error-ping'), 60000);
    }
  });
});

store.subscribe(KEYS.CONFIG, (cfg) => {
  if (cfg?.shelf_name) {
    setShelfTitle(cfg.shelf_name);
    window.SHELF_NAME = cfg.shelf_name;
  }
  if (cfg?.shelf_id) {
    window.SHELF_ID = cfg.shelf_id;
  }
});

// Bridge ให้ legacy ใช้ได้
if (!window.createShelfGridStructure) window.createShelfGridStructure = createShelfGridStructure;
if (!window.renderShelfGrid) window.renderShelfGrid = renderShelfGrid;
if (!window.initializeShelfName) window.initializeShelfName = initializeShelfName;
