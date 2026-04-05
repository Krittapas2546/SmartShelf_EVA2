// static/js/ui/queue.js
// === Queue data & helpers only. No DOM render here ===

import {
  getQueue as coreGetQueue,
  setQueue as coreSetQueue,
  addToQueue as coreAddToQueue,
  removeFromQueueByIndex as coreRemoveFromQueueByIndex,
} from '../core/store.js';

// ====== Core queue API (thin wrappers over store.js) ======
export function getQueue() {
  return coreGetQueue();
}

export function setQueue(q) {
  coreSetQueue(Array.isArray(q) ? q : []);
  // ให้ตัวอื่นอัพเดต badge / LED เองผ่าน global fn (side-effects ตามเดิม)
  try { window.updateQueueNotificationButton?.(); } catch {}
  try { window.__led__?.queueBlue?.(coreGetQueue()); } catch {}
}

export function addToQueue(job) {
  coreAddToQueue(job);
  try { window.updateQueueNotificationButton?.(); } catch {}
  try { window.__led__?.queueBlue?.(coreGetQueue()); } catch {}
}

export function removeFromQueueByIndex(idx) {
  coreRemoveFromQueueByIndex(idx);
  try { window.updateQueueNotificationButton?.(); } catch {}
  try { window.__led__?.queueBlue?.(coreGetQueue()); } catch {}
}

export function activateJobFromQueue(index) {
  const q = coreGetQueue();
  if (index < 0 || index >= q.length) return;

  const job = q[index];
  const lot = job?.lot_no;
  if (!lot) return;

  window.wsSend?.({ type: 'lot:activate', payload: { lot_no: lot } });

  if (typeof window.goBackToMain === 'function') window.goBackToMain();
  else {
    const queueSelectionView = document.getElementById('queueSelectionView');
    const mainView = document.getElementById('mainView');
    if (queueSelectionView) queueSelectionView.style.display = 'none';
    if (mainView) mainView.style.display = 'block';
    try { window.renderShelfGrid?.(); } catch {}
    try { window.setupBarcodeScanner?.(); } catch {}
  }
}


// ====== Bridge to window (legacy code ใช้ต่อได้) ======
if (!window.getQueue) window.getQueue = getQueue;
if (!window.setQueue) window.setQueue = setQueue;
if (!window.addToQueue) window.addToQueue = addToQueue;
if (!window.removeFromQueueByIndex) window.removeFromQueueByIndex = removeFromQueueByIndex;
if (!window.activateJobFromQueue) window.activateJobFromQueue = activateJobFromQueue;
