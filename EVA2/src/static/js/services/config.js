// static/js/services/config.js
import { store, KEYS } from '../core/store.js';
import { apiClient } from './api.js';

// ---------- helpers ----------
async function fetchJSON(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(`${opts?.method || 'GET'} ${url} -> ${r.status}`);
  return r.json();
}

function buildLayoutFromConfig(cfg) {
  const out = {};
  const lv = Number(cfg?.levels || 0);
  const bp = Number(cfg?.blocks_per_level || 0);
  for (let i = 1; i <= lv; i++) out[i] = bp;
  return out;
}

// จาก payload (ที่อาจมีทั้ง config และ layout) → ให้เหลือ layout แบบต่อชั้นเสมอ
function normalizeFromPayload(payload) {
  const apiLayout = payload?.layout || {};
  const cfgLayout = (payload?.config?.levels && payload?.config?.blocks_per_level)
    ? buildLayoutFromConfig(payload.config)
    : {};

  let finalLayout = {};
  if (Object.keys(apiLayout).length) finalLayout = apiLayout;
  else if (Object.keys(cfgLayout).length) finalLayout = cfgLayout;
  else finalLayout = {};

  const total_levels = Object.keys(finalLayout).length;
  const max_blocks = Math.max(0, ...Object.values(finalLayout).map(Number));
  const total_positions = Object.values(finalLayout).reduce((a, b) => a + Number(b || 0), 0);

  return { layout: finalLayout, total_levels, max_blocks, total_positions };
}

// แปลงรูปแบบ layout ของ Gateway (slot list) → layout ต่อชั้น + capacities + inactive
function normalizeFromGatewayLayout(gatewayLayout) {
  const shelfConfig = {};
  const cellCapacities = {};
  const inactiveCells = {};

  for (const [, slot] of Object.entries(gatewayLayout || {})) {
    const level = Number(slot.level);
    const block = Number(slot.block);
    const capacity = Number(slot.capacity);
    const active = !!slot.active;

    if (!shelfConfig[level]) shelfConfig[level] = 0;
    shelfConfig[level] = Math.max(shelfConfig[level], block);

    cellCapacities[`${level}-${block}`] = capacity;
    if (!active) inactiveCells[`${level}-${block}`] = true;
  }

  const total_levels = Object.keys(shelfConfig).length;
  const max_blocks = Math.max(0, ...Object.values(shelfConfig).map(Number));

  return { shelfConfig, cellCapacities, inactiveCells, total_levels, max_blocks };
}

async function hydrateOccupiedFromApiState() {
  try {
    const r = await fetchJSON('/api/shelf/state', { cache: 'no-store' });
    const cells = Array.isArray(r?.shelf_state) ? r.shelf_state : [];

    const caps = window.CELL_CAPACITIES || {};
    const capOf = (L, B) => {
      const n = Number(caps[`${L}-${B}`]);
      return Number.isFinite(n) && n > 0 ? n : 24;
    };

    const occ = [];
    for (const c of cells) {
      const level = Number(c?.level);
      const block = Number(c?.block);
      const lots = Array.isArray(c?.lots) ? c.lots : [];
      if (!Number.isFinite(level) || !Number.isFinite(block) || lots.length === 0) continue;

      const used = lots.reduce((s, l) => s + (Number(l?.tray_count) || 0), 0);
      const capacity = capOf(level, block);
      const pct = capacity > 0 ? Math.round((used / capacity) * 1000) / 10 : 0;

      occ.push({ level, block, used, capacity, pct, lots });
    }

    window.__SHELF_OCCUPIED__ = occ;
    store.set(KEYS.OCCUPANCY, occ);
    return true;
  } catch (e) {
    console.warn('[Config] hydrateOccupiedFromApiState failed:', e);
    window.__SHELF_OCCUPIED__ = [];
    store.set(KEYS.OCCUPANCY, []);
    return false;
  }
}

// ---------- public: load from Gateway ----------
export async function loadLayoutFromGateway() {
  try {
    // Get shelf_id from legacy global or local storage if possible to be specific,
    // otherwise the backend will rely on its global config.
    const shelf_id =
      window.SHELF_ID ||
      localStorage.getItem('shelf_id') ||
      'UNKNOWN';

    // Must be POST with update_flg='0' (READ mode) as per system.py
    const resp = await apiClient.post('/api/shelf/layout', {
      shelf_id: shelf_id,
      update_flg: '0',
      slots: {} // Empty slots for read mode
    });

    if (!resp) throw new Error('Empty layout data');

    if (resp?.status === 'success' && resp?.layout) {
      const {
        shelfConfig, cellCapacities, inactiveCells, total_levels, max_blocks,
      } = normalizeFromGatewayLayout(resp.layout);

      const caps = resp.cell_capacities || cellCapacities;

      // Update Store
      store.patch({
        [KEYS.LAYOUT]: {
          config: shelfConfig,
          capacities: caps,
          inactive: inactiveCells,
          total_levels,
          max_blocks
        }
      });

      // global bridge
      window.SHELF_RESPONSE = resp;
      window.SHELF_CONFIG = shelfConfig;
      window.TOTAL_LEVELS = total_levels;
      window.MAX_BLOCKS = max_blocks;
      window.CELL_CAPACITIES = caps;
      window.INACTIVE_CELLS = inactiveCells;

      const sid = resp.shelf_id || resp.shelfId;
      const sname = resp.shelf_name || sid;

      const isGeneric = (n) => !n || ['SHELF', 'UNKNOWN', 'UNDEFINED', ''].includes(String(n).toUpperCase().trim());

      if (sid && !isGeneric(sid)) {
        window.SHELF_ID = String(sid);
        try { localStorage.setItem('shelf_id', window.SHELF_ID); } catch { }
      }
      if (sname && !isGeneric(sname)) {
        window.SHELF_NAME = String(sname);
        try { localStorage.setItem('shelf_name', window.SHELF_NAME); } catch { }
        store.set(KEYS.CONFIG, { ...store.get(KEYS.CONFIG), shelf_name: sname, shelf_id: sid });
      }

      await hydrateOccupiedFromApiState();
      return true;
    }

    console.warn('[Config] Gateway layout not success:', resp);
    return false;
  } catch (e) {
    console.warn('[Config] loadLayoutFromGateway failed:', e);
    return false;
  }
}

// ---------- public: load config (Gateway-first, then /api/shelf/config) ----------
export async function loadShelfConfig(options = {}) {
  const { preferGatewayFirst = true, shelfId } = options;

  // 1) Gateway first
  if (preferGatewayFirst) {
    const ok = await loadLayoutFromGateway();
    if (ok) {
      return {
        source: 'gateway',
        SHELF_CONFIG: window.SHELF_CONFIG,
        TOTAL_LEVELS: window.TOTAL_LEVELS,
        MAX_BLOCKS: window.MAX_BLOCKS,
        CELL_CAPACITIES: window.CELL_CAPACITIES,
        INACTIVE_CELLS: window.INACTIVE_CELLS,
      };
    }
  }

  // 2) Fallback → /api/shelf/config
  try {
    const data = await apiClient.get('/api/shelf/config');
    window.SHELF_RESPONSE = data;

    const norm = normalizeFromPayload(data);
    const caps = data.cell_capacities || window.CELL_CAPACITIES || {};

    // Update Store
    store.patch({
      [KEYS.LAYOUT]: {
        config: norm.layout,
        capacities: caps,
        inactive: window.INACTIVE_CELLS || {},
        total_levels: norm.total_levels,
        max_blocks: norm.max_blocks
      }
    });

    // Bridge globals
    window.SHELF_CONFIG = norm.layout;
    window.TOTAL_LEVELS = norm.total_levels;
    window.MAX_BLOCKS = norm.max_blocks;
    window.CELL_CAPACITIES = caps;

    await hydrateOccupiedFromApiState();

    return {
      source: 'local_api',
      SHELF_CONFIG: norm.layout,
      TOTAL_LEVELS: norm.total_levels,
      MAX_BLOCKS: norm.max_blocks,
      CELL_CAPACITIES: caps,
      INACTIVE_CELLS: window.INACTIVE_CELLS || {},
    };
  } catch (err) {
    console.warn('[Config] loadShelfConfig local fallback failed', err);
    return null;
  }
}

// ---------- bridge (ให้ legacy เรียกได้) ----------
if (!window.loadShelfConfig) window.loadShelfConfig = (...args) => loadShelfConfig(...args);
if (!window.loadLayoutFromGateway) window.loadLayoutFromGateway = (...args) => loadLayoutFromGateway(...args);

// default bundle export
export default { loadShelfConfig, loadLayoutFromGateway };
