// static/js/ui/navigation.js
// คุม state การสลับหน้า + auto-return + ปุ่ม queue ทั้งหมด
import { store, KEYS, getQueue, getActiveJob } from '../core/store.js';
import { wsSend } from '../services/ws.js';

(function () {
  // console.log('[NAV] navigation.js loaded');

  // ----- internal state -----
  const navState = {
    showMainWithQueue: false,     // true = อยู่หน้า main พร้อมปุ่ม queue
    autoReturnTimer: null,
    activityDetectionActive: false,
  };

  // ----- helpers (เรียกจาก store.js โดยตรง) -----
  function getQueueSafe() {
    try { return getQueue(); } catch { return []; }
  }
  function getActiveJobSafe() {
    try { return getActiveJob(); } catch { return null; }
  }
  function getActiveLotSafe() {
    try { return store.get(KEYS.ACTIVE_LOT) || null; }
    catch { return null; }
  }

  function getOccLots(level, block) {
    try {
      const occ = store.get(KEYS.OCCUPANCY) || window.__SHELF_OCCUPIED__ || [];
      const o = occ.find(x => Number(x.level) === Number(level) && Number(x.block) === Number(block));
      return Array.isArray(o?.lots) ? o.lots : [];
    } catch { return []; }
  }

  // LOT-only instruction panel renderer (แทน activeJob.js เดิม)
  function renderActiveLotPanel() {
    const view = document.getElementById('activeJobView');      // panel header (ถ้ามี)
    const preview = document.getElementById('cellPreviewContainer');
    const previewContent = document.getElementById('cellPreviewContent');
    const mainContainer = document.querySelector('.main-container');

    const lot = getActiveLotSafe();
    if (!lot) {
      if (view) view.style.display = 'none';
      if (preview) {
        preview.style.display = 'none';
        previewContent.innerHTML = '';
      }
      if (mainContainer) mainContainer.classList.add('full-shelf-mode');
      return;
    }

    const lotNo = lot.lot_no;
    const isPlace = String(lot.mode ?? '').toLowerCase() === 'place';

    // เปิด panel + ออกจาก full-shelf-mode
    if (preview) preview.style.display = 'flex';
    if (mainContainer) mainContainer.classList.remove('full-shelf-mode');

    // header + back button
    if (view) {
      view.style.display = 'flex';
      view.innerHTML = `
      <div class="job-info">
        <h3 class="job-title">${isPlace ? 'Place' : 'Pick'} — Lot ${lotNo || ''}</h3>
        <div class="job-detail">
          <div><b>Positions:</b> ${(lot.positions || []).length} cells</div>
          <div><b>Remaining:</b> ${(lot.remaining || []).length} cells</div>
        </div>
        <div class="job-buttons">
          <button id="lotCancelBtn" class="btn btn-secondary">Back to queue</button>
        </div>
      </div>
    `;

      document.getElementById('lotCancelBtn')?.addEventListener('click', () => {
        // กลับ queue แบบเดิมของคุณ
        try { wsSend?.({ type: 'lot:cancel', payload: { lot_no: lotNo } }); } catch { }
        store.set(KEYS.ACTIVE_LOT, null);

        // ปิด preview ด้วย (คุณเพิ่งเจอ bug นี้)
        try { window.hideCellPreview?.(); } catch { }
        try { goBackToQueue(); } catch { }
      });
    }

    // pills list + click เพื่อเปิด cellPreview
    if (preview) {
      let previewContent = document.getElementById('cellPreviewContent');
      if (!previewContent) {
        // หาก cellPreview.js:clear(container) ลบออกไป ให้เพิ่มใหม่
        previewContent = document.createElement('div');
        previewContent.id = 'cellPreviewContent';
        previewContent.className = 'cell-preview-content';
        preview.appendChild(previewContent);
      }

      previewContent.innerHTML = '';
      const wrap = document.createElement('div');
      wrap.className = 'lot-positions-wrap';

      const remSet = new Set((lot.remaining || []).map(x => String(x)));
      (lot.positions || []).forEach(p => {
        // รองรับ p เป็น object {level,block} หรือ "L1B2"
        const level = Number(p.level ?? (String(p).match(/L(\d+)/i)?.[1]));
        const block = Number(p.block ?? (String(p).match(/B(\d+)/i)?.[1]));
        if (!Number.isFinite(level) || !Number.isFinite(block)) return;

        const key = `${level}-${block}`;
        const done = !remSet.has(key) && !remSet.has(`L${level}B${block}`);

        const btn = document.createElement('button');
        btn.className = `cell-pill ${done ? 'done' : 'pending'}`;
        btn.textContent = `L${level}B${block}`;

        btn.addEventListener('click', () => {
          const lots = getOccLots(level, block);
          window.renderCellPreview?.({
            level,
            block,
            lots,
            targetLotNo: lotNo,
            isPlaceJob: isPlace,
            newLotTrayCount: 0,
          });
        });

        wrap.appendChild(btn);
      });

      previewContent.appendChild(wrap);
    }

    // auto preview first remaining
    try {
      const rem = (lot.remaining || []).map(x => String(x));
      const firstKey = rem[0] || null;
      if (firstKey) {
        const m = firstKey.toUpperCase().match(/L(\d+)\s*B(\d+)/) || firstKey.match(/^(\d+)-(\d+)$/);
        const level = m ? Number(m[1]) : NaN;
        const block = m ? Number(m[2]) : NaN;
        if (Number.isFinite(level) && Number.isFinite(block)) {
          const lots = getOccLots(level, block);
          window.renderCellPreview?.({
            level,
            block,
            lots,
            targetLotNo: lotNo,
            isPlaceJob: isPlace,
            newLotTrayCount: 0,
          });
        }
      }
    } catch { }
  }

  // expose ให้เรียกจากที่อื่นได้
  window.renderActiveJob = renderActiveLotPanel;


  // แก้ปัญหา q-item ซ้ำ: แกะ .pager รอบ <ul> ออกให้เป็นลิสต์ปกติก่อน re-render
  function ensurePlainListById(id) {
    let ul = document.getElementById(id);
    if (!ul) return null;
    const pager = ul.closest?.('.pager');
    if (pager) {
      const fresh = document.createElement('ul');
      fresh.className = ul.className;
      fresh.id = id;
      pager.replaceWith(fresh);         // แทนทั้ง pager ด้วย <ul> ใหม่สะอาด
      ul = fresh;
    }
    return ul;
  }

  // ปุ่ม Back เดียว – เลือก action ตามสถานะปัจจุบัน
  function syncBackButton() {
    // 1) หา “ปุ่มเดิม” ถ้ามีบนหน้า แล้วรี-ยูสให้เป็นปุ่มกลางตัวเดียว
    let btn =
      document.getElementById('backButton') ||
      document.querySelector('.back-to-main-btn, .back-to-queue-btn, .back-to-queue-fixed-btn');

    // ถ้ามีหลายปุ่ม ให้ซ่อนตัวที่ไม่ใช้
    document.querySelectorAll('.back-to-main-btn, .back-to-queue-btn, .back-to-queue-fixed-btn')
      .forEach(el => {
        if (el !== btn) el.style.display = 'none';
      });

    // 2) ถ้ายังไม่มีปุ่มจริง ๆ สร้างแบบสั้น ๆ ตรงนี้ (ไม่แยกฟังก์ชัน)
    if (!btn) {
      btn = document.createElement('button');
      document.body.appendChild(btn);
    }

    // 3) ตั้งค่าให้เป็น “ปุ่ม Back กลาง” ตัวเดียว
    btn.id = 'backButton';
    btn.type = 'button';
    btn.textContent = 'Back';
    btn.classList.add('back-button');
    btn.style.display = '';
    btn.style.position = 'fixed';
    btn.style.top = '20px';
    btn.style.left = '16px';
    btn.style.zIndex = '4000';

    // 4) ตัดสินใจว่าจะโชว์/ซ่อน และ bind action อะไร
    const queue = getQueueSafe();
    const activeJob = getActiveJobSafe();
    const activeLot = getActiveLotSafe();
    const hasActive = !!(activeJob || activeLot);

    // หน้าเลือกคิว (มีคิว แต่ยังไม่มี active) → Back = กลับ Main
    const inQueueSelection = (queue.length > 0 && !hasActive && !navState.showMainWithQueue);
    // หน้า instruction (มี active) → Back = กลับ Queue
    const inInstruction = (hasActive && !navState.showMainWithQueue);

    if (inQueueSelection) {
      btn.onclick = () => { try { goBackToMain(); } catch { } };
      btn.style.display = '';
      return;
    }
    if (inInstruction) {
      btn.onclick = () => { try { goBackToQueue(); } catch { } };
      btn.style.display = '';
      return;
    }

    // default: หน้า main หรือไม่มีอะไรต้อง back → ซ่อน
    btn.onclick = null;
    btn.style.display = 'none';
  }
  window.syncBackButton = syncBackButton;

  function groupQueueByLot(queue) {
    const groups = new Map();
    for (const job of queue) {
      const lot = job.lot_no;
      const mode = String(job.place_flg) === '1' ? 'place' : 'pick';
      if (!groups.has(lot)) groups.set(lot, { lot_no: lot, mode, positions: [] });
      groups.get(lot).positions.push({
        level: Number(job.level),
        block: Number(job.block),
        jobId: job.jobId || job.job_id
      });
    }
    const result = Array.from(groups.values());
    // Sort positions within each group (Level asc, Block asc)
    result.forEach(g => {
      g.positions.sort((a, b) => (a.level - b.level) || (a.block - b.block));
    });
    return result;
  }

  // ---- นับจำนวน "ลอต" ไม่ซ้ำ (ใช้แสดง badge) ----
  function countLots(queue) {
    const s = new Set();
    for (const j of queue) if (j?.lot_no) s.add(j.lot_no);
    return s.size;
  }

  // ----- modern queue renderer (layout place/pick) -----
  function renderQueueSelectionViewModern() {
    const view = document.getElementById('queueSelectionView');
    const mainView = document.getElementById('mainView');

    // แกะ pager แล้วคืน <ul> เปล่า ๆ มาใช้
    const placeList = ensurePlainListById('placeQueueContainer');
    const pickList = ensurePlainListById('pickQueueContainer');

    const legacyList = document.getElementById('queueListContainer');
    const queueBtn = document.getElementById('queueNotificationBtn');

    if (!view || !placeList || !pickList) return;

    const queue = getQueueSafe?.() ?? [];

    view.style.display = 'block';
    if (mainView) mainView.style.display = 'none';
    if (legacyList) legacyList.style.display = 'none';
    if (queueBtn) queueBtn.style.display = 'none';

    // ล้างของเก่าหลัง “แกะ pager” แล้ว (กันรายการค้างในหน้าถัดไป)
    placeList.innerHTML = '';
    pickList.innerHTML = '';

    if (queue.length === 0) {
      placeList.innerHTML = `<li class="queue-empty">No jobs in queue</li>`;
      return;
    }

    const groups = groupQueueByLot(queue);

    groups.forEach((g) => {
      const container = g.mode === 'place' ? placeList : pickList;

      const li = document.createElement('li');
      li.className = 'q-item';

      li.innerHTML = `
        <div class="q-main" data-lot="${g.lot_no}">
          <div class="q-left">
            <div class="q-lot-row">
                <i class="arrow ${g.mode === 'place' ? 'down' : 'up'}" aria-hidden="true"></i>
                <span class="q-lot big" title="${g.lot_no}">${g.lot_no}</span>
            </div>
          </div>
          <div class="q-right">
            <div class="q-action-group">
                <button class="q-start" data-lot="${g.lot_no}" data-mode="${g.mode}">Select</button>
                <div class="q-badge-list">
                    ${g.positions.map(p => `<span class="q-pos-badge">${p.level}-${p.block}</span>`).join('')}
                </div>
            </div>
          </div>
        </div>
      `;
      container.appendChild(li);
    });

    // Start ทั้ง lot → activate lot (LOT-only)
    document.querySelectorAll('.q-item .q-start').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();

        const lot = btn.dataset.lot || btn.getAttribute('data-lot');
        if (!lot) return;

        // Use the shared function for consistent behavior
        activateLotAndNavigate(lot);
      });
    });

    // ค่อยประกอบ pager ใหม่หลังสร้างลิสต์สะอาด
    if (window.initQueuePagers) window.initQueuePagers();
  }

  // ----- core render (override renderAll เดิม) -----
  function renderAllOverride() {
    const queue = getQueueSafe();
    const activeJob = getActiveJobSafe();
    const activeLot = getActiveLotSafe();     // 
    const hasActive = !!(activeJob || activeLot);
    console.log(`[NAV] renderAll: queue=${queue.length}, activeJob=${!!activeJob}, activeLot=${!!activeLot}`);

    // 🔄 NEW: Clear side panels if no active task
    if (!hasActive) {
      try {
        window.hideCellPreview?.();
      } catch { }
    }

    const queueSelectionView = document.getElementById('queueSelectionView');
    const mainView = document.getElementById('mainView');

    // update ปุ่ม notification (แบบใหม่)
    try {
      updateQueueNotificationButton();
    } catch (e) {
      console.warn('[NAV] updateQueueNotificationButton error', e);
    }

    // case 1: โหมด main + มี queue
    if (navState.showMainWithQueue && queue.length > 0) {
      console.log('[NAV] Rendering Main view with queue notification');
      if (queueSelectionView) queueSelectionView.style.display = 'none';
      if (mainView) mainView.style.display = 'block';

      try {
        startActivityDetection();
        startAutoReturnTimer();
      } catch { }

      try { window.renderActiveJob?.(); } catch { }
      try { window.renderShelfGrid?.(); } catch { }
      try { window.setupBarcodeScanner?.(); } catch { }
      return;
    }

    // case 2: ไม่มี active (ทั้ง job และ lot) + มี queue → หน้าเลือกงาน
    if (hasActive) {
      console.log(`[NAV] Case 2a: Active task persists. View=${navState.view}`);
      navState.view = 'instruction';
      renderActiveLotPanel();
      // Fall through to show mainView (which contains the instruction panel)
    } else if (queue.length > 0) {
      console.log(`[NAV] Case 2b: Returning to Queue Selection. Items=${queue.length}`);
      navState.view = 'queueSelection';
      renderQueueSelectionViewModern();
      return; // Stop here, we are in queue selection
    } else {
      console.log('[NAV] Case 2c: Empty state, showing main grid');
      navState.view = 'main';

      if (queueSelectionView) queueSelectionView.style.display = 'none';
      if (mainView) mainView.style.display = 'block';

      try {
        window.renderShelfGrid?.();
        window.setupBarcodeScanner?.();
      } catch (e) { console.error('[NAV] Case 2c failed', e); }
      return;
    }

    // case 3: default → หน้า main (ไม่มี queue หรือ "มี active" อยู่)
    console.log('[NAV] Rendering Main view (no queue or has active job/lot)'); // 

    if (queueSelectionView) queueSelectionView.style.display = 'none';
    if (mainView) mainView.style.display = 'block';

    // 🔄 NEW: Fallback safety - if we reached here but have a queue and no active lot, 
    // it means Case 2 was bypassed. Force-show the queue button for user escape.
    if (queue.length > 0 && !hasActive) {
      navState.showMainWithQueue = true;
      updateQueueNotificationButton();
    }

    try { renderActiveLotPanel(); } catch { }
    try { window.renderActiveJob?.(); } catch { }
    try { window.renderShelfGrid?.(); } catch { }
    try { window.setupBarcodeScanner?.(); } catch { }
  }

  // ----- timers -----
  function startAutoReturnTimer() {
    if (navState.autoReturnTimer) clearTimeout(navState.autoReturnTimer);

    console.log('[NAV] start auto-return timer');

    navState.autoReturnTimer = setTimeout(() => {
      const queue = getQueueSafe();
      const activeJob = getActiveJobSafe();
      const activeLot = getActiveLotSafe();
      const hasActive = !!(activeJob || activeLot);

      if (queue.length > 0 && !hasActive) {
        console.log('[NAV] auto-return to queue due to inactivity');
        navState.showMainWithQueue = false;
        renderAllOverride();
        try { window.showNotification?.('Returned to queue due to inactivity', 'info'); } catch { }
      }
    }, 7000);
  }

  function stopAutoReturnTimer() {
    if (navState.autoReturnTimer) {
      clearTimeout(navState.autoReturnTimer);
      navState.autoReturnTimer = null;
      console.log('[NAV] stop auto-return timer');
    }
  }

  function resetAutoReturnTimer() {
    if (navState.showMainWithQueue) {
      console.log('[NAV] User activity detected, resetting 7s timer');
      startAutoReturnTimer();
    }
  }

  // ----- activity detection -----
  const ACTIVITY_EVENTS = ['mousedown', 'mousemove', 'keydown', 'scroll', 'touchstart'];

  function startActivityDetection() {
    if (navState.activityDetectionActive) return;
    navState.activityDetectionActive = true;

    ACTIVITY_EVENTS.forEach(ev => {
      window.addEventListener(ev, resetAutoReturnTimer, { passive: true });
    });
    console.log('[NAV] Global activity monitoring initiated');
  }

  function stopActivityDetection() {
    if (!navState.activityDetectionActive) return;
    navState.activityDetectionActive = false;

    ACTIVITY_EVENTS.forEach(ev => {
      window.removeEventListener(ev, resetAutoReturnTimer);
    });
    console.log('[NAV] Global activity monitoring stopped');
  }

  // ----- public navigation -----
  function goBackToMain() {
    console.log('[NAV] goBackToMain');

    // 1) บังคับสลับ DOM ให้ชัดเจนทันที
    try { window.hideCellPreview?.(); } catch { }
    const queueSelectionView = document.getElementById('queueSelectionView');
    const mainView = document.getElementById('mainView');
    if (queueSelectionView) queueSelectionView.style.display = 'none';
    if (mainView) mainView.style.display = 'block';

    // 2) ตั้ง state ให้เข้ากับ “Main + มีปุ่ม Queue”
    navState.showMainWithQueue = true;

    // 3) รีสตาร์ทตัวจับ activity/auto-return สำหรับ main
    stopAutoReturnTimer();
    startActivityDetection();
    startAutoReturnTimer();

    // 4) เรนเดอร์ซ้ำทุกส่วน + อัปเดตปุ่มแจ้งเตือนคิว + ปุ่ม Back
    try { window.renderActiveJob?.(); } catch { }
    try { window.renderShelfGrid?.(); } catch { }
    try { window.setupBarcodeScanner?.(); } catch { }
    try { updateQueueNotificationButton(); } catch { }
    try { syncBackButton(); } catch { }
  }

  function goToQueueSelection() {
    console.log('[NAV] goToQueueSelection');
    navState.showMainWithQueue = false;
    stopAutoReturnTimer();
    stopActivityDetection();
    renderQueueSelectionViewModern();
    updateQueueNotificationButton();
  }

  // 🔽 FIX goBackToQueue: เรียกผ่าน service (ไม่แตะ localStorage เอง) 🔽
  function goBackToQueue() {
    // cancel lot authoritative
    try { window.wsSend?.({ type: 'lot:cancel', payload: {} }); } catch { }
    // clear local UI session immediately (optimistic)
    store.set(KEYS.ACTIVE_LOT, null);

    navState.showMainWithQueue = false;
    stopAutoReturnTimer();
    stopActivityDetection();

    renderQueueSelectionViewModern();
    try { updateQueueNotificationButton(); } catch { }
    try { syncBackButton(); } catch { }
  }

  function activateLotAndNavigate(lotNo) {
    console.log(`[NAV] activateLotAndNavigate called for: "${lotNo}"`);
    const queue = getQueueSafe();
    if (!queue || queue.length === 0) {
      console.warn('[NAV] activateLotAndNavigate failed: Queue is empty');
      return false;
    }

    // หา job แรกที่ตรงกับ lotNo เพื่อดู mode
    const job = queue.find(j => j.lot_no === lotNo);
    if (!job) {
      console.warn(`[NAV] activateLotAndNavigate failed: Lot "${lotNo}" not found in queue of ${queue.length} items`);
      return false;
    }

    const mode = String(job.place_flg) === '1' ? 'place' : 'pick';
    console.log(`[NAV] found lot in queue. Mode: ${mode}`);

    // Collect all positions for this lot from the queue
    const lotsInQueue = queue.filter(j => j.lot_no === lotNo);
    const positions = lotsInQueue.map(j => ({
      level: Number(j.level),
      block: Number(j.block),
      jobId: j.jobId || j.job_id
    }));
    const lot = job?.lot_no;
    if (!lot) return;

    wsSend?.({ type: 'lot:activate', payload: { lot_no: lot } });

    // สลับ view
    navState.showMainWithQueue = false;
    stopAutoReturnTimer();
    stopActivityDetection();

    const queueSelectionView = document.getElementById('queueSelectionView');
    const mainView = document.getElementById('mainView');
    if (queueSelectionView) queueSelectionView.style.display = 'none';
    if (mainView) mainView.style.display = 'block';

    try {
      console.log('[NAV] executing renderAllOverride after activation');
      renderAllOverride();
    } catch (e) { console.error('[NAV] renderAllOverride failed', e); }
    try { syncBackButton(); } catch { }

    console.log(`[NAV] activateLotAndNavigate success: ${lotNo} (${mode})`);
    return true;
  }

  // 🔼 END: goBackToQueue 🔼

  // ----- queue notification button -----
  function updateQueueNotificationButton() {
    const queueBtn = document.getElementById('queueNotificationBtn');
    const queueCountBadge = document.getElementById('queueCountBadge');

    const queue = getQueueSafe();
    const queueCount = (new Set(queue.map(j => j.lot_no))).size;
    const showMain = !!navState.showMainWithQueue;

    if (!queueBtn || !queueCountBadge) { syncBackButton(); return; }

    if (showMain && queueCount > 0) {
      queueBtn.style.display = 'flex';
      queueCountBadge.textContent = queueCount;
      if (queueCount >= 3) queueBtn.classList.add('pulse'); else queueBtn.classList.remove('pulse');
    } else {
      queueBtn.style.display = 'none';
      queueBtn.classList.remove('pulse');
    }

    // ให้ปุ่ม Back ไปซิงก์ตามสถานะล่าสุด
    syncBackButton();
  }

  // ----- expose to window (ให้ของเก่า / HTML ใช้งานได้เหมือนเดิม) -----
  window.goBackToMain = goBackToMain;
  window.goToQueueSelection = goToQueueSelection;
  window.goBackToQueue = goBackToQueue;
  window.startAutoReturnTimer = startAutoReturnTimer;
  window.stopAutoReturnTimer = stopAutoReturnTimer;
  window.resetAutoReturnTimer = resetAutoReturnTimer;
  window.startActivityDetection = startActivityDetection;
  window.stopActivityDetection = stopActivityDetection;
  window.updateQueueNotificationButton = updateQueueNotificationButton;
  window.activateLotAndNavigate = activateLotAndNavigate;

  // ให้ debug ได้ถ้าจำเป็น
  window.renderQueueSelectionViewModern = renderQueueSelectionViewModern;

  // ----- override renderAll ทันทีที่ navigation.js โหลดเสร็จ -----
  console.log('[NAV] override renderAll immediately');
  window.renderAll = renderAllOverride;

  // ====== Store Subscriptions ======
  store.subscribe(KEYS.QUEUE, () => renderAllOverride());
  store.subscribe(KEYS.ACTIVE_LOT, () => renderAllOverride());
  store.subscribe(KEYS.ACTIVE_JOB, () => renderAllOverride());

  // อัปเดตปุ่มครั้งแรกทันที
  try { updateQueueNotificationButton(); } catch { }

})();
