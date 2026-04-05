// static/js/services/capacity.js

/**
 * Capacity service
 * - ดึง/คำนวณความจุและการใช้งานของช่อง (cell)
 * - รีเฟรชความจุทั้งหมดจาก Backend (ผ่าน config)
 * - จัดการ flag ที่เกี่ยวกับ pending jobs (เพื่อความเข้ากันได้กับของเดิม)
 */

import { getLotsInCell } from '../core/store.js';
import { loadShelfConfig } from './config.js';

/* ---------------------------------------------
 * helpers
 * ------------------------------------------- */

/** อ่านค่าความจุของ cell จาก window.CELL_CAPACITIES (fallback = 24) */
function getCellCapacity(level, block) {
  const caps = (window.CELL_CAPACITIES || {});
  const n = Number(caps[`${level}-${block}`]);
  return Number.isFinite(n) && n > 0 ? n : 24;
}

/** safe percent (0..100) */
function toPercent(n) {
  if (!Number.isFinite(n)) return 0;
  return Math.max(0, Math.min(100, Math.round(n)));
}

/* ---------------------------------------------
 * public APIs
 * ------------------------------------------- */

/**
 * ดึงข้อมูลความจุและสถานะการใช้งานของช่องเฉพาะ
 * - พยายามเรียก /api/shelf/capacity/:level/:block ก่อน
 * - ถ้าล้มเหลว ใช้ข้อมูลในโลคัลคำนวณ (CELL_CAPACITIES + lots ใน cell)
 */
export async function getCellCapacityInfo(level, block) {
  try {
    const res = await fetch(`/api/shelf/capacity/${level}/${block}`);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}: ${res.statusText}`);
    }
    const result = await res.json();
    console.log(`[Cap] Cell L${level}B${block} capacity info:`, result);
    return result;
  } catch (error) {
    console.error(`[Cap] Failed to get capacity info for L${level}B${block}:`, error);

    // Fallback → คำนวณจากข้อมูลในเครื่อง
    const capacity = getCellCapacity(level, block);
    const lots = getLotsInCell(level, block) || [];
    const currentTray = lots.reduce((sum, lot) => sum + (Number(lot.tray_count) || 1), 0);

    const usage = capacity > 0 ? (currentTray / capacity) * 100 : 0;
    return {
      level: Number(level),
      block: Number(block),
      max_capacity: capacity,
      current_tray: currentTray,
      available_space: Math.max(0, capacity - currentTray),
      usage_percentage: toPercent(usage),
      is_full: currentTray >= capacity,
      error: error.message
    };
  }
}

/**
 * รีเฟรชความจุทุกช่องจาก Backend โดยเรียกโหลดคอนฟิกใหม่
 * @param {Object} options
 * @param {boolean} [options.reRender=true] เรียก renderAll หลังรีเฟรชสำเร็จ
 */
export async function refreshCellCapacities(options = {}) {
  const { reRender = true } = options;
  try {
    console.log('[Cap] Refreshing cell capacities from Backend...');
    // ให้ config ตัดสินใจเองว่าจะดึงจาก Gateway/REST อะไรก่อน (ผ่านออปชันที่มี)
    await loadShelfConfig({ preferGatewayFirst: true });
    console.log('[Cap] Cell capacities refreshed successfully');

    if (reRender && typeof window.renderAll === 'function') {
      window.renderAll();
    }
    return { success: true };
  } catch (error) {
    console.error('[Cap] Failed to refresh cell capacities:', error);
    return { success: false, error: error.message };
  }
}

/**
 * รีเซ็ต flag การโหลดงานที่ค้างอยู่ (เพื่อความเข้ากันได้กับโค้ดเดิม)
 * - ย้ายมาอยู่ service แต่จะอัปเดต window.pendingJobsLoaded ด้วย
 */
export function resetPendingJobsFlag() {
  try {
    // เก็บสำรองไว้ที่ service ด้วย (เผื่ออนาคตอยากอ่านค่า)
    resetPendingJobsFlag._value = false;
    if (typeof window !== 'undefined') {
      window.pendingJobsLoaded = false;
    }
    console.log('[Cap] Reset pending jobs flag');
  } catch {
    // ไม่ต้องทำอะไร
  }
}

/* ---------------------------------------------
 * legacy bridge (optional)
 * ------------------------------------------- */
if (!window.getCellCapacityInfo)   window.getCellCapacityInfo   = getCellCapacityInfo;
if (!window.refreshCellCapacities) window.refreshCellCapacities = refreshCellCapacities;
if (!window.resetPendingJobsFlag)  window.resetPendingJobsFlag  = resetPendingJobsFlag;
