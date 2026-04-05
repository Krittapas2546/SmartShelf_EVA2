// /static/js/legacy/queue_sync_patch.js
(function () {
  const KEYS = (window.__store__?.KEYS) || {
    ACTIVE_JOB: 'activeJob',
    GLOBAL_SHELF_STATE: 'globalShelfState',
    QUEUE: 'shelfQueue',
  };

  function lsGet(k, def = null) { try { const v = localStorage.getItem(k); return v == null ? def : JSON.parse(v); } catch { return def; } }
  function lsSet(k, v) { localStorage.setItem(k, JSON.stringify(v)); }

  function getQueue() { return (window.getQueue?.() ?? lsGet(KEYS.QUEUE, [])); }
  function setQueue(q) {
    if (typeof window.setQueue === 'function') return window.setQueue(q);
    lsSet(KEYS.QUEUE, Array.isArray(q) ? q : []);
    window.updateQueueNotificationButton?.();
  }

  // ---------- รอสัญญาณ app:ready ----------
  async function waitForAppReady(timeout = 4000) {
    if (window.__APP_READY__) return;
    await new Promise((resolve) => {
      const t = setTimeout(resolve, timeout);
      window.addEventListener('app:ready', () => { clearTimeout(t); resolve(); }, { once: true });
    });
  }

  // ---------- PATCH: syncQueueFromBackend ----------
  async function syncQueueFromBackend() {
    try {
      console.log('[Patch] Syncing queue from backend...');
      const response = await fetch('/command', { method: 'GET', headers: { 'Accept': 'application/json' } });

      if (!response.ok) {
        console.error('[Patch] Failed to sync queue from backend:', response.status);
        return { success: false, error: `HTTP ${response.status}` };
      }

      const data = await response.json();
      const backendJobs = Array.isArray(data?.jobs) ? data.jobs : [];

      setQueue(backendJobs); // เขียนลง storage + อัปเดต badge

      // ล้าง active job ถ้าไม่อยู่ใน backend แล้ว
      const activeJob = window.getActiveJob?.() || lsGet(KEYS.ACTIVE_JOB, null);
      const stillThere = activeJob
        ? backendJobs.some(j => (j.job_id || j.jobId) === (activeJob.job_id || activeJob.jobId))
        : true;

      if (activeJob && !stillThere) {
        console.log(`[Patch] Clearing orphaned active job: ${activeJob.job_id || activeJob.jobId}`);
        localStorage.removeItem(KEYS.ACTIVE_JOB);
      }

      // ห้ามเรียก renderQueueSelectionView ตรงนี้ (เลี่ยงชนของเดิม)
      // ให้ปุ่ม badge/ผู้ใช้สลับเข้าหน้าเอง หรือรอ WS กระตุ้น

      console.log(`[Patch] Queue synced: ${backendJobs.length} jobs`);
      return { success: true, jobs: backendJobs };
    } catch (error) {
      console.error('[Patch] Error syncing queue from backend:', error);
      return { success: false, error: error.message };
    }
  }

  // ---------- PATCH: loadPendingJobsFromGateway ----------
  let pendingJobsLoaded = false;
  async function loadPendingJobsFromGateway() {
    console.log('[Patch] Getting pending jobs from Gateway...');
    let shelf_id = window.SHELF_ID || window.SHELF_RESPONSE?.shelf_id || localStorage.getItem('shelf_id') || null;
    // console.log('[Patch] Current shelf_id:', shelf_id);
    // console.log('[Patch] Function called at:', new Date().toISOString());

    if (pendingJobsLoaded) {
      console.log('[Patch] Current pending jobs already loaded, skipping duplicate load');
      return { success: true, error: 'Already loaded', added: 0, skipped: 0, total: 0 };
    }
    if (!shelf_id) {
      console.warn('[Patch] No shelf_id available, Cannot load pending jobs from Gateway');
      return { success: false, error: 'No shelf_id available' };
    }

    try {
      console.log('[Patch] Sent request to: /api/shelf/pending/load');
      const response = await fetch('/api/shelf/pending/load', {
        method: 'POST',
        headers: { 'Accept': 'application/json', 'Content-Type': 'application/json' },
      });

      console.log('[Patch] Response:', response.status, response.statusText);
      if (!response.ok) throw new Error(`API request failed: ${response.status}`);

      const result = await response.json();
      console.log('[Patch] API Response:', result);
      if (result.status !== 'success') throw new Error(result.message || 'Unknown API error');

      const loadedCount = Number(result.loaded_count || 0);
      const skippedCount = Number(result.skipped_count || 0);
      const totalPending = Number(result.total_pending || 0);

      if (loadedCount > 0) {
        console.log(`[Patch] Add ${loadedCount} lots to queue`);
        // แสดง toast ถ้ามี
        if (typeof window.showNotification === 'function') {
          window.showNotification(
            `กู้คืนงานที่ค้างอยู่ ${loadedCount} งานจาก Gateway สำเร็จ` +
            (skippedCount > 0 ? ` (Skipped ${skippedCount} duplicate lots)` : ''),
            'success'
          );
        }
        // อัปเดต badge พอ
        window.updateQueueNotificationButton?.();
      } else {
        console.log('[Patch] No pending jobs were added to the queue');
        if (totalPending > 0) console.log(`[Patch] Have ${totalPending} lot`);
      }

      pendingJobsLoaded = true;
      return { success: true, added: loadedCount, skipped: skippedCount, total: totalPending };
    } catch (error) {
      console.error('[Patch] Error on getting pending jobs:', error);
      if (typeof window.showNotification === 'function') {
        window.showNotification(`Cannot load pending jobs from gateway: ${error.message}`, 'error');
      }
      return { success: false, error: error.message };
    }
  }
  function autoSwitchToQueueIfNeeded() {
    try {
      const q = getQueue();
      const activeJob = typeof window.getActiveJob === 'function'
        ? window.getActiveJob()
        : lsGet(KEYS.ACTIVE_JOB, null);

      if (Array.isArray(q) && q.length > 0 && !activeJob) {
        if (typeof window.goToQueueSelection === 'function') {
          console.log('[Patch] auto-switch to Queue Selection (queue > 0, no active job)');
          window.goToQueueSelection();
        } else if (typeof window.renderAll === 'function') {
          console.log('[Patch] auto-switch via renderAll() (fallback)');
          window.renderAll();
        }
      }
    } catch (e) {
      console.warn('[Patch] autoSwitchToQueueIfNeeded failed:', e);
    }
  }


  // ---------- Init: รอให้แอปพร้อมก่อนค่อยเริ่ม ----------
  async function initQueueBridge() {
    await waitForAppReady(); // << รอให้ app พร้อมจริง

    // --- เปิด WebSocket (ใช้ ws.js ถ้ามี) ---

    // --- prime queue + กู้คืนงานค้าง ---
    try { await syncQueueFromBackend(); } catch (e) { console.warn('[Patch] prime queue failed:', e); }
    try { await loadPendingJobsFromGateway(); } catch (e) { console.warn('[Patch] pending jobs failed:', e); }

    // 🔁 สำคัญ: ดึง queue อีกครั้ง หลังจาก pending ถูก convert เป็น job แล้ว
    try { await syncQueueFromBackend(); } catch (e) { console.warn('[Patch] re-sync queue after pending failed:', e); }

    // 🔀 ถ้าตอนนี้มี queue แต่ยังไม่มี active job → สลับไปหน้า Queue ให้เลย
    autoSwitchToQueueIfNeeded();
  }


  // expose
  window.syncQueueFromBackend = syncQueueFromBackend;
  window.loadPendingJobsFromGateway = loadPendingJobsFromGateway;
  window.initQueueBridge = initQueueBridge;

  // auto start (ไม่วิ่งทันที แต่จะรอ app:ready)
  initQueueBridge().catch(() => { });

  // console.info('[Patch] queue_sync_patch loaded');
})();
