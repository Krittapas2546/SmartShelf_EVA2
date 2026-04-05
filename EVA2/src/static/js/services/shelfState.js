// static/js/services/shelfState.js
import { KEYS } from '../core/constants.js';
import { apiClient } from './api.js';

const SHELF_CONFIG = window.SHELF_CONFIG || {};
const TOTAL_LEVELS = Object.keys(SHELF_CONFIG).length || 0;

function lsGet(k, def = null) { try { const v = localStorage.getItem(k); return v == null ? def : JSON.parse(v); } catch { return def; } }
function lsSet(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { } }

// ---------- resolve shelf id/name ----------
export async function resolveShelfId() {
  // 1) memory / storage
  let sid = window.SHELF_ID || window.SHELF_RESPONSE?.shelf_id || localStorage.getItem(KEYS.SHELF_ID);
  if (sid) return setShelfIdentity({ shelf_id: sid, shelf_name: window.SHELF_NAME || localStorage.getItem(KEYS.SHELF_NAME) });

  // 2) /ShelfName
  try {
    const j = await apiClient.get('/ShelfName');
    if (j?.shelf_id && j.shelf_id !== 'ERROR') {
      return setShelfIdentity({ shelf_id: j.shelf_id, shelf_name: j.shelf_name });
    }
  } catch { }

  // 3) /api/shelf/config (Fallback)
  try {
    const j = await apiClient.get('/api/shelf/config');
    if (j?.shelf_id) {
      return setShelfIdentity({ shelf_id: j.shelf_id, shelf_name: j.shelf_name || j.shelf_id });
    }
  } catch { }

  // 4) Legacy fallback (optional)
  try {
    const j = await apiClient.get('/IoTManagement/shelf/requestID');
    if (j?.shelf_id) {
      return setShelfIdentity({ shelf_id: j.shelf_id, shelf_name: j.shelf_name || j.shelf_id });
    }
  } catch { }

  return null;
}

function setShelfIdentity({ shelf_id, shelf_name }) {
  const sid = String(shelf_id);
  window.SHELF_ID = sid;
  try { localStorage.setItem(KEYS.SHELF_ID, sid); } catch { }

  if (shelf_name) {
    const sname = String(shelf_name);
    window.SHELF_NAME = sname;
    try { localStorage.setItem(KEYS.SHELF_NAME, sname); } catch { }
  }
  return sid;
}

// ---------- state helpers ----------
export function getShelfState() { return lsGet(KEYS.GLOBAL_SHELF_STATE, []); }
export function setShelfState(arr) { lsSet(KEYS.GLOBAL_SHELF_STATE, Array.isArray(arr) ? arr : []); }

// ---------- RESTORE ----------
export async function restoreShelfState() {
  console.log('[svc] Restoring shelf state...');
  const shelf_id = await resolveShelfId();
  if (!shelf_id) {
    console.warn('[svc] No shelf_id yet; skip restore.');
    return { success: false, error: 'No shelf_id available' };
  }

  try {
    const data = await apiClient.post('/api/shelf/shelfItem', {
      shelf_id, update_flg: '0', shelf_state: []
    });

    // apiClient throws if error, returns response data if success
    const raw = data?.shelf_state || data?.data || data?.payload;
    if (!(data?.status === 'success' && raw)) {
      return { success: false, error: 'Invalid response format' };
    }

    let final = [];
    if (Array.isArray(raw)) {
      final = raw.map(p => ({ level: Number(p.level), block: Number(p.block), lots: p.lots || [] }));
    } else if (raw && typeof raw === 'object') {
      for (const [, pos] of Object.entries(raw)) {
        if (pos && pos.level != null && pos.block != null) {
          final.push({ level: Number(pos.level), block: Number(pos.block), lots: pos.lots || [] });
        }
      }
    }

    setShelfState(final);
    console.log(`[svc] Shelf state restored: ${final.length} positions`);
    return { success: true, positions_count: final.length, shelf_state: final };

  } catch (e) {
    console.warn('[svc] restore failed:', e);
    return { success: false, error: e.message };
  }
}

// ---------- SYNC ----------
export async function syncShelfState() {
  console.log('[svc] Sync shelf state...');
  const shelf_id = await resolveShelfId();
  if (!shelf_id) return { success: false, error: 'No shelf_id available' };

  const current = getShelfState();
  if (!Array.isArray(current) || current.length === 0) {
    return { success: false, error: 'No shelf state data' };
  }

  const payload = current.filter(p => Array.isArray(p.lots) && p.lots.length > 0);

  try {
    const data = await apiClient.post('/api/shelf/shelfItem', {
      shelf_id, update_flg: '1', shelf_state: payload
    });

    // apiClient returns JSON body on 200/201, or throws.
    const ok = data && (data.status === 'success' || data.success);
    console.log(`[svc] sync result: ${ok ? '[OK]' : '[FAIL]'}`);
    return ok ? { success: true, gateway_sync: !!data.gateway_sync } : { success: false, error: data?.message || 'Sync failed' };

  } catch (e) {
    return { success: false, error: e.message };
  }
}

// ---------- AUTO SYNC ----------
export async function autoSyncAfterJobComplete(meta = null) {
  try {
    if (meta) console.log('[svc] autoSync after job:', meta);
    await new Promise(r => setTimeout(r, 800));
    return await syncShelfState();
  } catch (e) {
    return { success: false, error: e.message };
  }
}

// === NEW: สร้างสถานะเริ่มต้นแบบว่างตาม SHELF_CONFIG ===
export function initializeShelfState() {
  if (!localStorage.getItem(KEYS.GLOBAL_SHELF_STATE)) {
    const defaultState = [];
    for (let level = 1; level <= TOTAL_LEVELS; level++) {
      const blocks = SHELF_CONFIG[level] || 0;
      for (let block = 1; block <= blocks; block++) {
        // โครงสร้างแบบอ็อบเจ็กต์ให้สอดคล้องกับ restore()
        defaultState.push({ level, block, lots: [] });
      }
    }
    setShelfState(defaultState);
  }
}

// === NEW: รีเฟรชกริด (software-only) ===
export function refreshShelfGrid() {
  console.log('[svc] Force refreshing shelf grid');
  try { localStorage.removeItem(KEYS.GLOBAL_SHELF_STATE); } catch { }
  initializeShelfState();

  // เรียก renderer เดิม (ไม่แตะ LED/ฮาร์ดแวร์)
  window.createShelfGridStructure?.();
  window.renderShelfGrid?.();
  console.log('[svc] Shelf grid refreshed');
}

// ---------- bridge (สำหรับ legacy โดยไม่แก้ไฟล์เดิม) ----------
export function mountLegacyShelfStateBridge() {
  // ทำให้ ui_logic.js เรียกใช้ชื่อเดิม แล้ววิ่งเข้าของเราแทน
  if (!window.restoreShelfStateFromServer) window.restoreShelfStateFromServer = restoreShelfState;
  if (!window.syncShelfStateToServer) window.syncShelfStateToServer = syncShelfState;
  if (!window.autoSyncAfterJobComplete) window.autoSyncAfterJobComplete = autoSyncAfterJobComplete;
  if (!window.initializeShelfState) window.initializeShelfState = initializeShelfState;
  if (!window.refreshShelfGrid) window.refreshShelfGrid = refreshShelfGrid;
}
