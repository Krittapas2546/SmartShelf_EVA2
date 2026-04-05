// /static/js/services/buttonService.js
// จัดการฮาร์ดแวร์ปุ่ม + mapping + ตรวจสอบตำแหน่งปุ่ม
// โหมดปัจจุบัน: LOT-first เท่านั้น (backend คิด confirm/complete ผ่าน WS)

import {
  // lot-first session helpers (ถ้าไม่มีในบาง build จะ fallback ไป window)
  getActiveLotSession as _getActiveLotSession,
  setActiveLotSession as _setActiveLotSession,
  reportJobError,
} from './jobService.js';

/* =========================================================
   0) LOT session bridges (safe fallback)
========================================================= */
function getActiveLotSession() {
  try {
    return (_getActiveLotSession?.() ?? window.__ACTIVE_LOT__ ?? null);
  } catch {
    return window.__ACTIVE_LOT__ ?? null;
  }
}
function setActiveLotSession(val) {
  // เก็บ remaining เป็น Array เพื่อ serialize ง่าย (แม้ตอนนี้ FE จะไม่แก้ remaining แล้ว)
  const norm =
    val && typeof val === 'object'
      ? { ...val, remaining: Array.isArray(val.remaining) ? val.remaining : Array.from(val.remaining || []) }
      : val;
  try {
    if (typeof _setActiveLotSession === 'function') return _setActiveLotSession(norm);
  } catch { }
  window.__ACTIVE_LOT__ = norm;
  return norm;
}

/* =========================================================
   config helpers
========================================================= */
function getShelfConfig() {
  // โครงสร้างคาดหวัง: { 1: blocks, 2: blocks, ... } (ถูกตั้งใน app.js)
  return window.SHELF_CONFIG || {};
}
function getTotalLevels() {
  const cfg = getShelfConfig();
  const levels = Object.keys(cfg).map(Number).filter(n => !Number.isNaN(n));
  return levels.length ? Math.max(...levels) : 0;
}

/* =========================================================
   1) Mapping: button index -> {level, block}
========================================================= */
/**
 * คืนตำแหน่งชั้นวางจากปุ่ม (ตาม mapping เหมือนไฟ LED) จำกัดสูงสุด 3 ปุ่ม: index 0..2
 */
export function getButtonPosition(buttonIndex) {
  const SHELF_CONFIG = getShelfConfig();
  const TOTAL_LEVELS = getTotalLevels();

  // สร้าง mapping on-the-fly (เสถียรตามลำดับ L1..Ln, B1..B3)
  const buttonMap = {};
  let index = 0;

  for (let level = 1; level <= TOTAL_LEVELS; level++) {
    const maxBlocks = SHELF_CONFIG[level] || 0;
    for (let block = 1; block <= Math.min(maxBlocks, 3); block++) {
      if (index < 3) {
        buttonMap[index] = { level, block };
        index++;
      }
    }
  }
  return buttonMap[buttonIndex] || null;
}

/* =========================================================
   1.1) Target resolver (LOT-only)
========================================================= */
function resolveActiveLotTarget() {
  const lot = getActiveLotSession();
  if (lot && lot.lot_no && Array.isArray(lot.positions) && lot.positions.length) {
    const remaining = lot?.remaining instanceof Set
      ? lot.remaining
      : new Set(Array.isArray(lot?.remaining) ? lot.remaining : []);
    return { lot_no: lot.lot_no, positions: lot.positions, remaining };
  }
  return null;
}

/* =========================================================
   1.2) Backend via WebSocket (LOT-FIRST)
   - FE ไม่เรียก /lot/position/confirm หรือ /command/complete อีกแล้ว
   - ส่ง WS: { type: "position_hit", payload: { level, block, source: "fe" } }
========================================================= */
function sendPositionHit(level, block) {
  try {
    // ให้โค้ด ws ส่วนกลางผูกไว้ที่ window.wsSend (หรือใช้ window.__WS__.send(JSON.stringify(...)))
    const sender = window.wsSend || ((msg) => window.__WS__?.send?.(JSON.stringify(msg)));
    sender({
      type: 'position_hit',
      payload: { level: Number(level), block: Number(block), source: 'fe' }
    });
  } catch (e) {
    console.warn('[buttonService] wsSend failed:', e);
    window.showNotification?.('Cannot send to backend (WS)', 'error');
  }
}

/* =========================================================
   2) Handle press event (จาก HW/Simulator/Debug)
========================================================= */
/**
 * จัดการเมื่อฮาร์ดแวร์ปุ่มถูกกด
 * @param {{button_index:number, position:string, timestamp?:number, source?:string}} buttonData
 */
export async function handleButtonPress(buttonData) {
  const { button_index, position } = buttonData || {};
  const m = String(position || '').match(/L(\d+)B(\d+)/i);
  if (!m) {
    console.warn(`[buttonService] Invalid position format: ${position}`);
    return;
  }
  const actualLevel = Number(m[1]);
  const actualBlock = Number(m[2]);

  console.log(`[buttonService] Button press: #${button_index} -> ${position} (L${actualLevel}B${actualBlock})`);

  // ===== LOT-only =====
  const lotTarget = resolveActiveLotTarget();
  if (!lotTarget) {
    console.log('[buttonService] No active LOT session - button press ignored');
    window.showNotification?.(`Button ${button_index} pressed (${position}) - No active LOT`, 'info');
    return;
  }

  const { lot_no, positions } = lotTarget;
  const isOneOfLotPositions = positions.some(p => Number(p.level) === actualLevel && Number(p.block) === actualBlock);

  // ไม่อยู่ในชุดลอต → แจ้งผิดจุด + ไฟแดง (FE คุมไฟ)
  if (!isOneOfLotPositions) {
    // แดงทั้ง LED + UI 1 วิ แล้วดับ (เพราะไม่ใช่ target)
    const target = `L${actualLevel}B${actualBlock}`;

    // UI (grid cell ถ้ามี)
    const cell = document.getElementById(`cell-${actualLevel}-${actualBlock}`);
    if (cell) cell.classList.add('wrong-location');

    // LED via WS (ถ้ามี)
    try {
      window.wsSend?.({ type: 'led:set', payload: { target, color: 'red' } });
    } catch { }

    setTimeout(() => {
      if (cell) cell.classList.remove('wrong-location');
      try {
        window.wsSend?.({ type: 'led:off', payload: { target } });
      } catch { }
    }, 1000);

    window.showNotification?.(
      `Wrong location for LOT ${lot_no}. Got L${actualLevel}B${actualBlock}`,
      'error'
    );
    try { reportJobError('WRONG_LOCATION', `L${actualLevel}B${actualBlock}`); } catch { }
    return;
  }


  // ===== ส่งให้ BE ตัดสิน (confirm / next / done) =====
  try { window.showJobActive?.(actualLevel, actualBlock); } catch { } // เอฟเฟกต์ชั่วคราว (optional)
  sendPositionHit(actualLevel, actualBlock);

  // หมายเหตุ:
  // - ไม่แก้ remaining ที่นี่ ปล่อยให้รอ WS: "job:progress" / "lot_completed"
  // - เมื่อ WS:job:progress(ok:true,next) → ฝั่ง listener ควรจุดไฟ target ใหม่ + อัปเดต session
  // - เมื่อ WS:job:progress(ok:false, expected, pressed) → จุดไฟแดงตำแหน่งผิด + highlight expected
  // - เมื่อ WS:lot_completed → เคลียร์ session/LED/UI
}

/* =========================================================
   3) Query system status (คงไว้ใช้ debug)
========================================================= */
export async function getButtonSystemStatus() {
  try {
    const res = await fetch('/api/button/status');
    if (!res.ok) {
      console.warn('[buttonService] Button system not available:', res.status);
      return null;
    }
    const data = await res.json();
    console.log('[buttonService] Button system status:', data);
    return data;
  } catch (e) {
    console.error('[buttonService] Error getting button system status:', e);
    return null;
  }
}

/* =========================================================
   4) Debug mapping
========================================================= */
export function debugButtonMapping() {
  console.log('[buttonService] Current Button Mapping:');
  for (let i = 0; i < 3; i++) {
    const pos = getButtonPosition(i);
    console.log(`[buttonService] Button ${i} -> ${pos ? `L${pos.level}B${pos.block}` : 'Not mapped'}`);
  }
}

/* =========================================================
   expose สำหรับ legacy/debug
========================================================= */
if (!window.buttonService) window.buttonService = {};
Object.assign(window.buttonService, {
  getButtonPosition,
  handleButtonPress,
  getButtonSystemStatus,
  debugButtonMapping,
  // เผื่อจุดอื่นต้องอ่าน/เขียน session
  getActiveLotSession,
  setActiveLotSession,
});
