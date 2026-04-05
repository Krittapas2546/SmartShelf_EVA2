// /static/js/utils/state.js
export const KEYS = {
  ACTIVE_JOB: 'activeJob',
  GLOBAL_SHELF_STATE: 'globalShelfState',
  QUEUE: 'shelfQueue',
};

// อ่าน/เขียน localStorage แบบปลอดภัย
export function lsGet(key, def = null) {
  try { const raw = localStorage.getItem(key); return raw == null ? def : JSON.parse(raw); }
  catch { return def; }
}
export function lsSet(key, val) { localStorage.setItem(key, JSON.stringify(val)); }

// shelf state ทั้งหมด (array ของ cell)
export function getShelfState() {
  return lsGet(KEYS.GLOBAL_SHELF_STATE, []);
}

// คืน lots ใน cell ที่ระบุ (รองรับทั้งรูปแบบ array และ object แบบเดิม)
export function getLotsInCell(level, block) {
  const shelfState = getShelfState();
  const L = String(level), B = String(block);

  for (const cellData of shelfState) {
    if (Array.isArray(cellData)) {
      const [lv, bk, lots] = cellData;
      if (String(lv) === L && String(bk) === B) {
        return Array.isArray(lots) ? lots : [];
      }
    } else if (cellData && typeof cellData === 'object') {
      const { level: lv, block: bk, lots } = cellData;
      if (String(lv) === L && String(bk) === B) {
        return Array.isArray(lots) ? lots : [];
      }
    }
  }
  return [];
}

// ทำให้ของเดิมเรียกชื่อเดิมได้
if (!window.getLotsInCell) window.getLotsInCell = getLotsInCell;

// expose key map ให้แพตช์/โมดูลอื่นใช้ร่วมกัน
window.__store__ = { ...(window.__store__ || {}), KEYS };
