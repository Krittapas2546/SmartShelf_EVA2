// static/js/ui/cellPreview.js

// ------- helpers ------- //
function qid(id) { return document.getElementById(id); }
function $(sel, root = document) { return root.querySelector(sel); }
function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); }

// อ่าน lots ใน cell จาก localStorage (รองรับทั้ง array และ object)
function getLotsInCell(level, block) {
  const key = (window.KEYS?.GLOBAL_SHELF_STATE) || 'globalShelfState';
  let shelfState = [];
  try { shelfState = JSON.parse(localStorage.getItem(key) || '[]'); } catch { shelfState = []; }

  for (const cellData of shelfState) {
    // รูปแบบ [level, block, lots]
    if (Array.isArray(cellData)) {
      if (Number(cellData[0]) === Number(level) && Number(cellData[1]) === Number(block)) {
        return Array.isArray(cellData[2]) ? cellData[2] : [];
      }
    }
    // รูปแบบ { level, block, lots }
    else if (cellData && typeof cellData === 'object') {
      if (Number(cellData.level) === Number(level) && Number(cellData.block) === Number(block)) {
        return Array.isArray(cellData.lots) ? cellData.lots : [];
      }
    }
  }
  return [];
}

// === Queue helpers (เพิ่มใหม่) =========================================
// ดึงคิวจากหลายแหล่งที่เป็นไปได้ (ฟังก์ชัน store, __store__, localStorage)
function getQueueFromSources() {
  try {
    if (typeof window.getQueue === 'function') {
      const q = window.getQueue();
      if (Array.isArray(q)) return q;
    }
  } catch { }
  try {
    if (window.__store__ && typeof window.__store__.get === 'function') {
      const q = window.__store__.get('queue', []);
      if (Array.isArray(q)) return q;
    }
  } catch { }
  const keys = ['job_queue', 'jobQueue', 'queue', 'jobsQueue'];
  for (const k of keys) {
    try {
      const raw = localStorage.getItem(k);
      if (!raw) continue;
      const q = JSON.parse(raw);
      if (Array.isArray(q)) return q;
    } catch { }
  }
  return [];
}

// คืนค่าจำนวนถาดจาก object งาน (รองรับหลายชื่อคีย์)
function extractTrayCount(job) {
  if (!job || typeof job !== 'object') return 0;
  const candidates = [
    job.tray_count, job.trays, job.qty, job.quantity, job.count, job.amount, job.pieces
  ];
  for (const v of candidates) {
    const n = Number(v);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return 0;
}

// หา job ที่ตรงกับ lot/ตำแหน่ง/ประเภท เพื่อใช้ tray_count
function getTrayCountFromQueue({ lotNo, level, block, isPlace }) {
  // 1) ลองจาก active job ก่อน
  try {
    const aj = typeof window.getActiveJob === 'function' ? window.getActiveJob() : null;
    if (aj && String(aj.lot_no) === String(lotNo)) {
      // ถ้าระบุ level/block ในงาน ให้เทียบด้วย
      const jl = Number(aj.level ?? aj.target_level ?? aj.to_level ?? aj.dest_level);
      const jb = Number(aj.block ?? aj.target_block ?? aj.to_block ?? aj.dest_block);
      if ((!jl || jl === Number(level)) && (!jb || jb === Number(block))) {
        const t = extractTrayCount(aj);
        if (t) return t;
      }
    }
  } catch { }

  // 2) หาในคิว
  const q = getQueueFromSources();
  // เกณฑ์เทียบประเภทงาน
  function isPlaceType(j) {
    const t = String(j?.job_type ?? j?.type ?? j?.action ?? j?.mode ?? '').toLowerCase();
    const f = String(j?.place_flg ?? j?.is_place ?? j?.place ?? j?.isPlace ?? '').trim();
    return t === 'place' || f === '1' || f === 'true';
  }

  // คะแนนความตรง: lot_no (+ตำแหน่งถ้ามี) และประเภท
  let best = null, bestScore = -1;
  for (const j of q) {
    if (!j || String(j.lot_no) !== String(lotNo)) continue;
    let score = 1; // ตรง lot_no
    const jl = Number(j.level ?? j.target_level ?? j.to_level ?? j.dest_level);
    const jb = Number(j.block ?? j.target_block ?? j.to_block ?? j.dest_block);
    if (jl === Number(level)) score += 1;
    if (jb === Number(block)) score += 1;
    if (isPlaceType(j) === !!isPlace) score += 1;
    if (score > bestScore) { best = j; bestScore = score; }
  }
  if (best) {
    const t = extractTrayCount(best);
    if (t) return t;
  }
  return 0;
}
// =======================================================================

// ความจุต่อช่อง (fallback = 24)
function getCellCapacity(level, block) {
  const caps = window.CELL_CAPACITIES || {};
  const n = Number(caps[`${Number(level)}-${Number(block)}`]);
  return Number.isFinite(n) && n > 0 ? n : 24;
}

// ปรับขนาด Block Preview ให้สูงเท่า shelf-frame (กว้างเท่าเดิม)
function sizePreviewToShelf(frameEl) {
  const shelfFrame = document.querySelector('.shelf-frame');
  const h = shelfFrame ? shelfFrame.clientHeight : null;
  if (!h) return;
  frameEl.style.setProperty('height', `${h}px`, 'important'); // คุมแน่ ๆ
}

// สร้างกล่อง lot ความสูงตาม trays/cap (กินพื้นที่ตามสัดส่วนจริง)
function makeLotCard({
  lotNo, trays, cap,
  classes = [], showName = true, order = 0, showMetric = true,
  frameHeight = 560
}) {
  const card = document.createElement('div');
  card.className = 'lot-item';
  classes.filter(Boolean).forEach(c => card.classList.add(c));

  const t = Math.max(0, Number(trays) || 0);
  const c = Math.max(1, Number(cap) || 1);
  const ratio = Math.max(0, Math.min(1, t / c));

  // พื้นที่ใช้สอย = ความสูงเฟรม - header/padding โดยประมาณ
  const usable = Math.max(120, frameHeight - 150);
  const lotH = Math.max(40, Math.round(usable * ratio));
  card.style.setProperty('--lot-h', `${lotH}px`);

  if (showName && lotNo) {
    const name = document.createElement('div');
    name.className = 'lot-name lot-name-large';
    name.textContent = String(lotNo);
    card.appendChild(name);
  }

  if (showMetric) {
    const metrics = document.createElement('div');
    metrics.className = 'lot-metrics';
    metrics.textContent = `${t}/${c} trays`;
    card.appendChild(metrics);
  }

  // card.style.order = String(order || 0); // Remove order
  return card;
}

// ===== Preview panel =====
export function renderCellPreview({ level, block, lots, targetLotNo, isPlaceJob = false, newLotTrayCount = 0 } = {}) {
  const container = qid('cellPreviewContainer');
  const mainWrapper = document.querySelector('.main-container');
  if (!container) return;

  // ให้ CSS จับคลาสนี้
  container.classList.add('cell-preview-container');
  container.classList.remove('pick', 'place');
  container.classList.add(isPlaceJob ? 'place' : 'pick');

  container.style.display = 'flex';
  if (mainWrapper) mainWrapper.classList.remove('full-shelf-mode');

  // lots จาก store ถ้าไม่ได้ส่งมา
  if (!Array.isArray(lots)) lots = getLotsInCell(level, block);

  // --- เตรียม DOM ---
  clear(container);

  const frame = document.createElement('div');
  frame.className = 'block-preview';

  const header = document.createElement('div');
  header.className = 'cell-preview-header';
  const h3 = document.createElement('h3');
  h3.textContent = `Level ${Number(level)} Block ${Number(block)}`;
  header.appendChild(h3);

  // ปุ่มปิด (ให้คลาสตรงกับ CSS → มุมขวาบน)
  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'cell-preview-close';
  closeBtn.textContent = '×';
  closeBtn.addEventListener('click', () => { hideCellPreview(); });
  header.appendChild(closeBtn);

  frame.appendChild(header);
  container.appendChild(frame);      // ใส่ลง DOM ก่อนเพื่อวัดความสูงจริง
  try { sizePreviewToShelf(frame); } catch { }
  const frameH = frame.clientHeight || 560;

  // ===== โซน stack ของกล่อง =====
  const stack = document.createElement('div');
  stack.className = 'lot-stack';

  const cap = getCellCapacity(level, block);
  const hasTarget = !!targetLotNo;
  const list = Array.isArray(lots) ? [...lots] : [];
  // baseOrder is no longer needed with column-reverse

  if (!hasTarget) {
    // ---------- โหมดปกติ: แสดงทุก lot แยกกล่อง ----------
    for (let i = 0; i < list.length; i++) {
      const l = list[i];
      const trays = Math.max(0, Number(l?.tray_count) || 0);
      const card = makeLotCard({
        lotNo: l?.lot_no || '',
        trays, cap,
        classes: [],
        showName: true,
        showMetric: true,
        frameHeight: frameH
      });
      stack.appendChild(card);
    }
  } else {
    // ---------- โหมด target: target-lot + รวมอื่นๆ เป็น other-lot (บน/ล่าง) ----------
    const tIdx = list.findIndex(x => String(x?.lot_no) === String(targetLotNo));

    // จำนวนถาด target:
    // - place → ดึงจาก "คิวงาน" (หรือ newLotTrayCount) ไม่ใช่ของบน shelf
    // - pick  → ถ้าในกองมี ให้ใช้ของในกอง, ไม่งั้นลองเช็คคิวเผื่อระบบส่งมาจากงาน
    let traysTarget = 0;
    if (isPlaceJob) {
      traysTarget = Number(
        newLotTrayCount ||
        getTrayCountFromQueue({ lotNo: targetLotNo, level, block, isPlace: true }) ||
        0
      ) || 0;
    } else {
      traysTarget = (tIdx >= 0)
        ? (Number(list[tIdx]?.tray_count) || 0)
        : Number(getTrayCountFromQueue({ lotNo: targetLotNo, level, block, isPlace: false }) || 0);
    }

    // รวม other ที่ "มาก่อน" (ล่าง) และ "มาหลัง" (บน)
    let sumBefore = 0, sumAfter = 0;
    if (tIdx >= 0) {
      for (let i = 0; i < tIdx; i++) sumBefore += Math.max(0, Number(list[i]?.tray_count) || 0);
      for (let i = tIdx + 1; i < list.length; i++) sumAfter += Math.max(0, Number(list[i]?.tray_count) || 0);
    } else {
      // target ใหม่ → ทั้งหมดถือว่าอยู่ "ก่อน" (ล่าง)
      for (let i = 0; i < list.length; i++) sumBefore += Math.max(0, Number(list[i]?.tray_count) || 0);
      sumAfter = 0;
    }

    // 1) other-lot (ล่าง)
    if (sumBefore > 0) {
      const bottomOthers = makeLotCard({
        lotNo: '', trays: sumBefore, cap,
        classes: ['other-lot'],
        showName: false,
        showMetric: true,
        frameHeight: frameH
      });
      stack.appendChild(bottomOthers);
    }

    // 2) target lot
    const targetCard = makeLotCard({
      lotNo: targetLotNo, trays: traysTarget, cap,
      classes: ['target-lot'].concat(isPlaceJob ? ['new-lot'] : []),
      showName: true,
      showMetric: true,
      frameHeight: frameH
    });
    if (isPlaceJob) {
      const badge = document.createElement('span');
      badge.className = 'new-badge';
      badge.textContent = 'NEW';
      targetCard.appendChild(badge);
    }
    stack.appendChild(targetCard);

    // 3) other-lot (บน)
    if (sumAfter > 0) {
      const topOthers = makeLotCard({
        lotNo: '', trays: sumAfter, cap,
        classes: ['other-lot'],
        showName: false,
        showMetric: true,
        frameHeight: frameH
      });
      stack.appendChild(topOthers);
    }
  }

  frame.appendChild(stack);
  enableDragToScroll(stack);

  // Auto-scroll to bottom to see the base of the stack
  setTimeout(() => {
    if (stack) {
      stack.scrollTop = stack.scrollHeight;
      // บางครั้งเบราว์เซอร์ต้องการการย้ำสำหรับ flex-direction: column-reverse
      setTimeout(() => { stack.scrollTop = stack.scrollHeight; }, 50);
    }
  }, 100);
}

// Enable drag-to-scroll for a container element
function enableDragToScroll(el) {
  if (!el) return;
  let isDown = false, startY, scrollTop;

  const onStart = (e) => {
    isDown = true;
    el.classList.add('active');
    const y = e.pageY || (e.touches ? e.touches[0].pageY : 0);
    startY = y - el.offsetTop;
    scrollTop = el.scrollTop;
  };

  const onEnd = () => {
    isDown = false;
    el.classList.remove('active');
  };

  const onMove = (e) => {
    if (!isDown) return;
    e.preventDefault();
    const y = e.pageY || (e.touches ? e.touches[0].pageY : 0);
    const walk = (y - el.offsetTop - startY) * 1.5; // Scroll speed
    el.scrollTop = scrollTop - walk;
  };

  el.addEventListener('mousedown', onStart);
  el.addEventListener('touchstart', onStart, { passive: false });
  window.addEventListener('mouseup', onEnd);
  window.addEventListener('touchend', onEnd);
  el.addEventListener('mousemove', onMove);
  el.addEventListener('touchmove', onMove, { passive: false });
}

// ซ่อน panel preview + รีเซ็ตข้อความเริ่มต้น
export function hideCellPreview() {
  const container = qid('cellPreviewContainer');
  const mainWrapper = document.querySelector('.main-container');
  if (container) {
    container.style.display = 'none';
    clear(container);
  }
  if (mainWrapper) mainWrapper.classList.add('full-shelf-mode');
}

// ------- bridge สำหรับ legacy / ส่วนอื่น ๆ ------- //
if (!window.renderCellPreview) window.renderCellPreview = renderCellPreview;
if (!window.hideCellPreview) window.hideCellPreview = hideCellPreview;
if (!window.getLotsInCell) window.getLotsInCell = getLotsInCell;
