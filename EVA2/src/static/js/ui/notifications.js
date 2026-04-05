// รวมทุกอย่างที่เกี่ยวกับ notification / toast / popup / LMS popup
import { store, KEYS } from '../core/store.js';
import { wsSend } from '../services/ws.js';

// Inject shared animations once
(function injectSharedStyles() {
  if (document.getElementById('notif-shared-styles')) return;
  const style = document.createElement('style');
  style.id = 'notif-shared-styles';
  style.textContent = `
    @keyframes fadeIn { from{opacity:0} to{opacity:1} }
    @keyframes fadeOut { from{opacity:1; transform:scale(1)} to{opacity:0; transform:scale(0.8)} }
    @keyframes slideIn { from { transform: scale(0.7) translateY(-30px); opacity:0 } to { transform: scale(1) translateY(0); opacity:1 } }
    @keyframes slideInDown { from { transform: translateY(-50px); opacity:0 } to { transform: translateY(0); opacity:1 } }
    @keyframes progressBarAnimation { from { transform: scaleX(1) } to { transform: scaleX(0) } }
    @keyframes bounce {
      0%,20%,50%,80%,100% { transform: translateY(0) }
      40% { transform: translateY(-10px) }
      60% { transform: translateY(-5px) }
    }
    @keyframes pulse {
      0% { box-shadow: 0 0 0 0 rgba(255,87,87,.7) }
      70% { box-shadow: 0 0 0 20px rgba(255,87,87,0) }
      100%{ box-shadow: 0 0 0 0 rgba(255,87,87,0) }
    }
  `;
  document.head.appendChild(style);
})();

const BASE_OVERLAY_STYLE = `
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.7);
  z-index: 10000;
  display: flex;
  justify-content: center;
  align-items: center;
  animation: fadeIn 0.3s ease-in-out;
`;

const BASE_POPUP_STYLE = `
  border: none;
  border-radius: 20px;
  padding: 40px;
  width: 90%;
  text-align: center;
  box-shadow: 0 20px 60px rgba(0,0,0,0.3);
  animation: slideIn 0.4s ease-in-out;
  position: relative;
  overflow: hidden;
`;

/* =========================================================
   Notifications
========================================================= */

export function showNotification(message, type = 'info', options = {}) {
  console.log(`[NTF] ${type.toUpperCase()}: ${message}`);

  // ลบ notification เก่าทั้งหมด (ยกเว้น persistent)
  if (!options.persistent) {
    const existing = document.querySelectorAll(
      '.notification:not(.persistent):not(#persistent-correct-shelf):not([data-persistent="true"])'
    );
    existing.forEach(n => n.remove());
  } else {
    // persistent ใหม่ → ลบ persistent เก่า
    const existingPersistent = document.querySelectorAll(
      '.notification.persistent, #persistent-correct-shelf'
    );
    existingPersistent.forEach(n => n.remove());
  }

  const n = document.createElement('div');
  n.className = `notification ${type} ${options.persistent ? 'persistent' : ''}`;
  n.textContent = message;

  const fontSize = options.persistent ? '18px' : '14px';
  const fontWeight = options.persistent ? '900' : 'bold';
  const padding = options.persistent ? '20px 25px' : '15px 20px';

  n.style.cssText = `
    position: fixed;
    top: 20px;
    right: 20px;
    padding: ${padding};
    border-radius: 8px;
    color: white;
    font-weight: ${fontWeight};
    font-size: ${fontSize};
    z-index: 1000;
    opacity: 0;
    transition: all 0.3s ease-in-out;
    transform: translateX(100%);
    box-shadow: 0 4px 8px rgba(0,0,0,0.1);
    max-width: 350px;
    word-wrap: break-word;
  `;

  switch (type) {
    case 'success': n.style.backgroundColor = '#28a745'; break;
    case 'error': n.style.backgroundColor = '#dc3545'; break;
    case 'warning': n.style.backgroundColor = '#ffc107'; n.style.color = '#212529'; break;
    case 'info': n.style.backgroundColor = '#17a2b8'; break;
    default: n.style.backgroundColor = '#6c757d';
  }

  document.body.appendChild(n);

  // animate in
  setTimeout(() => {
    n.style.opacity = '1';
    n.style.transform = 'translateX(0)';
  }, 100);

  // auto remove ถ้าไม่ persistent
  if (!options.persistent) {
    setTimeout(() => {
      n.style.opacity = '0';
      n.style.transform = 'translateX(100%)';
      setTimeout(() => n.remove(), 300);
    }, 3000);
  }
}

export function clearPersistentNotifications() {
  const nodes = document.querySelectorAll(
    '.notification.persistent, #persistent-correct-shelf, [data-persistent="true"]'
  );
  nodes.forEach(n => {
    n.style.opacity = '0';
    n.style.transform = 'translateX(100%)';
    setTimeout(() => n.parentNode && n.remove(), 300);
  });
  console.log('[NTF] Cleared persistent notifications');
}

export function protectPersistentNotifications() {
  const persistent = document.getElementById('persistent-correct-shelf');
  if (!persistent) return;

  const originalRemove = persistent.remove;
  persistent.remove = function () {
    console.log('[NTF] Prevented removal of persistent notification');
  };

  setInterval(() => {
    if (persistent.parentNode && persistent.style.display === 'none') {
      persistent.style.display = 'block';
      console.log('[NTF] Restored persistent notification visibility');
    }
  }, 1000);
}

// Rich notification แสดงข้อมูลจาก LMS แบบสั้น ๆ มุมขวาบน
export function showLMSNotification(lmsData, type = 'success') {
  console.log('[NTF] LMS Notification:', lmsData);

  const existing = document.querySelectorAll(
    '.notification:not(.persistent):not(#persistent-correct-shelf)'
  );
  existing.forEach(n => n.remove());

  const n = document.createElement('div');
  n.className = `notification lms-notification ${type}`;

  n.innerHTML = `
    <div style="display:flex;align-items:center;margin-bottom:8px;">
      <span style="font-size:16px;margin-right:8px;">[LOG]</span>
      <strong>ข้อมูลจาก LMS</strong>
    </div>
    <div style="font-size:14px;line-height:1.4;">
      <div>• LOT: <strong>${lmsData.lotNo}</strong></div>
      <div>• ชั้นวาง: <strong>${lmsData.correctShelf}</strong></div>
      <div>• ประเภท: <strong>${lmsData.placeFlg === "1" ? "วางของ" : "หยิบของ"}</strong></div>
    </div>
  `;

  n.style.cssText = `
    position: fixed;
    top: 20px;
    right: 20px;
    padding: 20px;
    border-radius: 12px;
    color: white;
    z-index: 1000;
    opacity: 0;
    transition: all 0.3s ease-in-out;
    transform: translateX(100%);
    box-shadow: 0 6px 20px rgba(0,0,0,0.15);
    max-width: 380px;
    min-width: 300px;
    border-left: 4px solid rgba(255,255,255,0.3);
  `;

  switch (type) {
    case 'success':
      n.style.background = 'linear-gradient(135deg,#28a745,#20c997)'; break;
    case 'error':
      n.style.background = 'linear-gradient(135deg,#dc3545,#e74c3c)'; break;
    case 'warning':
      n.style.background = 'linear-gradient(135deg,#ffc107,#f39c12)';
      n.style.color = '#212529';
      break;
    case 'info':
      n.style.background = 'linear-gradient(135deg,#17a2b8,#3498db)'; break;
    default:
      n.style.background = 'linear-gradient(135deg,#6c757d,#95a5a6)';
  }

  document.body.appendChild(n);

  setTimeout(() => {
    n.style.opacity = '1';
    n.style.transform = 'translateX(0)';
  }, 100);

  setTimeout(() => {
    n.style.opacity = '0';
    n.style.transform = 'translateX(100%)';
    setTimeout(() => n.remove(), 300);
  }, 5000);
}

/* =========================================================
   POPUPS
========================================================= */

// helper ภายในไฟล์
function _focusScanner() {
  const el = document.getElementById('barcode-scanner-input') || document.getElementById('lot-no-input');
  if (el) setTimeout(() => el.focus(), 120);
}

/** A) แสดง popup ยืนยันการเปลี่ยน job */
export function showJobConfirmationPopup(currentJob, newJob, scannedLot) {
  const overlay = document.createElement('div');
  overlay.style.cssText = BASE_OVERLAY_STYLE;

  const popup = document.createElement('div');
  popup.style.cssText = BASE_POPUP_STYLE + `
      background: linear-gradient(135deg, #17a2b8, #3498db);
      max-width: 650px;
  `;

  popup.innerHTML = `
      <div style="font-size: 48px; margin-bottom: 20px;">[!]</div>
      <div style="font-size: 28px; font-weight: bold; color: white; margin-bottom: 15px; text-shadow: 2px 2px 4px rgba(0,0,0,0.3);">
          Job Confirmation Required
      </div>
      <div style="font-size: 20px; color: white; margin-bottom: 25px; text-shadow: 1px 1px 2px rgba(0,0,0,0.3);">
          Current job: <strong>${currentJob?.lot_no ?? '-'}</strong><br>
          Scanned lot: <strong>${scannedLot ?? '-'}</strong>
      </div>
      <div style="font-size: 18px; color: white; margin-bottom: 30px; text-shadow: 1px 1px 2px rgba(0,0,0,0.3);">
          Is job <strong>${currentJob?.lot_no ?? '-'}</strong> completed?
      </div>
      <div style="display: flex; gap: 20px; justify-content: center; margin-top: 30px;">
          <button id="confirmYes" style="
              padding: 15px 30px; font-size: 18px; font-weight: bold;
              background: #28a745; color: white; border: none; border-radius: 10px; cursor: pointer;
              box-shadow: 0 4px 8px rgba(0,0,0,0.2); transition: all 0.2s;
          ">Yes, Complete</button>
          <button id="confirmNo" style="
              padding: 15px 30px; font-size: 18px; font-weight: bold;
              background: #dc3545; color: white; border: none; border-radius: 10px; cursor: pointer;
              box-shadow: 0 4px 8px rgba(0,0,0,0.2); transition: all 0.2s;
          ">No, Continue</button>
      </div>
  `;

  overlay.appendChild(popup);
  document.body.appendChild(overlay);



  const closePopup = () => {
    overlay.style.animation = 'fadeOut 0.3s ease-in-out forwards';
    setTimeout(() => document.body.contains(overlay) && overlay.remove(), 300);
  };

  // YES → complete job ผ่าน HTTP
  popup.querySelector('#confirmYes').addEventListener('click', async () => {
    closePopup();
    showNotification(`Completing job ${currentJob?.lot_no}...`, 'info');

    // 1. Optimistically update store for immediate feedback
    const lotNo = currentJob?.lot_no;
    const oldQueue = store.get(KEYS.QUEUE) || [];
    if (lotNo) {
      const filtered = oldQueue.filter(j => String(j.lot_no) !== String(lotNo));
      store.set(KEYS.QUEUE, filtered);
      // Immediately reflect in UI (background of popup)
      window.renderAll?.();
    }

    try {
      const res = await fetch('/command/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lot_no: lotNo })
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);

      // 2. Success: clear states
      if (typeof clearPersistentNotifications === 'function') clearPersistentNotifications();
      localStorage.removeItem(window.ACTIVE_JOB_KEY || 'activeJob');

      // เลือกงานใหม่ (ถ้ามี)
      if (newJob?.jobId && typeof window.selectJob === 'function') {
        window.selectJob(newJob.jobId);
      }
      showLotCompletionPopup(lotNo);
      window.renderAll?.();
    } catch (err) {
      console.error('[NTF] Error completing job:', err);
      showNotification(`[NTF] Failed to complete job: ${err.message}`, 'error');

      // 3. Rollback if needed (though backend might have succeeded partially)
      if (lotNo) {
        store.set(KEYS.QUEUE, oldQueue);
      }

      const retryJob = newJob?.jobId ? newJob : null;
      if (retryJob && typeof window.selectJob === 'function') {
        window.selectJob(retryJob.jobId);
      }
      window.renderAll?.();
    }
  });

  // NO → continue job ปัจจุบัน
  popup.querySelector('#confirmNo').addEventListener('click', () => {
    closePopup();
    showNotification(`Continue working on ${currentJob?.lot_no}`, 'info');
    _focusScanner();
  });

  // กดนอก/ESC เพื่อปิด (เหมือน NO)
  overlay.addEventListener('click', (e) => { if (e.target === overlay) popup.querySelector('#confirmNo').click(); });
  document.addEventListener('keydown', function esc(e) {
    if (e.key === 'Escape') {
      popup.querySelector('#confirmNo').click();
      document.removeEventListener('keydown', esc);
    }
  });
}

/** B) แสดง popup เตือนรูปแบบ LOT number */
export function showLotFormatWarningPopup(invalidLotNo = '') {
  const overlay = document.createElement('div');
  overlay.style.cssText = BASE_OVERLAY_STYLE;

  const popup = document.createElement('div');
  popup.style.cssText = BASE_POPUP_STYLE + `
    background: linear-gradient(135deg, #FF8C00, #FFA500, #FFD700);
    max-width: 600px;
  `;

  // progress bar
  const progressBar = document.createElement('div');
  progressBar.style.cssText = `
    position: absolute; bottom: 0; left: 0; height: 4px; background: rgba(255, 255, 255, .8);
    width: 100%; transform-origin: left; animation: progressBarAnimation 3s linear forwards;
  `;

  const displayLot = invalidLotNo || 'ABC123DEF.01';
  const titleText = invalidLotNo ? 'Invalid LOT Format' : 'LOT Not in Job Queue';
  const messageText = invalidLotNo
    ? 'Please scan only Lot No. data (Format: xxxxxxxxx.xx)'
    : `LOT ${displayLot} not found in current job queue`;

  popup.innerHTML = `
    <div style="font-size:48px; margin-bottom:20px;">[!]</div>
    <div style="font-size:32px; font-weight:bold; color:white; margin-bottom:15px; text-shadow:2px 2px 4px rgba(0,0,0,.3);">
      ${titleText}
    </div>
    <div style="font-size:22px; color:white; margin-bottom:25px; text-shadow:1px 1px 2px rgba(0,0,0,.3);">
      ${messageText}
    </div>
    <div style="font-size:18px; color:white; margin-bottom:30px; text-shadow:1px 1px 2px rgba(0,0,0,.3);">
      This window will close in <span id="countdown">3</span> seconds
    </div>
  `;
  popup.appendChild(progressBar);

  overlay.appendChild(popup);
  document.body.appendChild(overlay);



  let countdown = 3;
  const countdownElement = popup.querySelector('#countdown');

  const closePopup = () => {
    overlay.style.animation = 'fadeOut 0.3s ease-in-out forwards';
    setTimeout(() => {
      if (document.body.contains(overlay)) overlay.remove();
      _focusScanner();
    }, 300);
  };

  const timer = setInterval(() => {
    countdown--;
    if (countdownElement) countdownElement.textContent = countdown;
    if (countdown <= 0) {
      clearInterval(timer);
      closePopup();
    }
  }, 1000);

  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) { clearInterval(timer); closePopup(); }
  });
  document.addEventListener('keydown', function esc(e) {
    if (e.key === 'Escape') { clearInterval(timer); document.removeEventListener('keydown', esc); closePopup(); }
  });
}

/** C) แสดง Alert Popup สำหรับ LMS response (แบบเก่า) — คงโค้ดเดิม */
export function showLMSAlertPopup(title, message, details = null, type = 'warning', duration = 0) {
  const existingPopup = document.getElementById('lmsAlertPopup');
  if (existingPopup) existingPopup.remove();

  if (!document.getElementById('lmsPopupStyles')) {
    // Shared animations are handled in injectSharedStyles()
    const style = document.createElement('style');
    style.id = 'lmsPopupStyles';
    style.textContent = ''; // Managed globally
    document.head.appendChild(style);
  }

  const overlay = document.createElement('div');
  overlay.id = 'lmsAlertPopup';
  overlay.style.cssText = BASE_OVERLAY_STYLE;

  let backgroundColor, borderColor, icon;
  switch (type) {
    case 'error':
      backgroundColor = 'linear-gradient(135deg,#ff4757,#ff3838)';
      borderColor = '#ff4757';
      icon = `
        <div style="margin-bottom: 20px;">
          <div style="font-size: 80px; margin-bottom: 10px;">⚠️</div>
        </div>
      `;
      break;
    case 'success':
      backgroundColor = 'linear-gradient(135deg,#28a745,#20c997)';
      borderColor = '#28a745';
      icon = '<div style="font-size: 80px; margin-bottom: 20px;">✅</div>';
      break;
    case 'info':
      backgroundColor = 'linear-gradient(135deg,#17a2b8,#3498db)';
      borderColor = '#17a2b8';
      icon = '<div style="font-size: 80px; margin-bottom: 20px;">ℹ️</div>';
      break;
    default:
      backgroundColor = 'linear-gradient(135deg,#ffa502,#ff6348)';
      borderColor = '#ffa502';
      icon = '<div style="font-size: 80px; margin-bottom: 20px;">⚠️</div>';
  }

  const popup = document.createElement('div');
  popup.style.cssText = `
    background: ${backgroundColor}; color: #fff; padding: 40px;
    border-radius: 20px; box-shadow: 0 25px 80px rgba(0, 0, 0, 0.3);
    max-width: 600px; width: 90%; text-align: center; position: relative;
    animation: slideInDown 0.5s ease-out; border: 4px solid ${borderColor};
    ${type === 'error' ? 'animation: slideInDown 0.5s ease-out, pulse 2s infinite;' : ''}
`;

  const iconElement = document.createElement('div');
  iconElement.innerHTML = icon;
  iconElement.style.cssText = `
    margin-bottom: 20px;
    animation: bounce 1s ease-in-out infinite;
    filter: drop-shadow(2px 2px 4px rgba(0, 0, 0, 0.3));
    `;

  const titleElement = document.createElement('h2');
  titleElement.textContent = title;
  titleElement.style.cssText = `
    margin: 0 0 20px 0; font-size: 32px; font-weight: bold;
    text-shadow: 2px 2px 4px rgba(0, 0, 0, 0.3); line-height: 1.2;
    `;

  const messageElement = document.createElement('p');
  messageElement.textContent = message;
  messageElement.style.cssText = `
    margin: 0 0 25px 0; font-size: 20px; line-height: 1.5; font-weight: 500;
`;

  let detailsElement = null;
  if (details) {
    detailsElement = document.createElement('div');
    detailsElement.style.cssText = `
      background-color: rgba(255, 255, 255, 0.2);
      padding: 20px; border-radius: 12px; margin: 20px 0;
      font-size: 16px; line-height: 1.6; border: 1px solid rgba(255, 255, 255, 0.3);
    `;
    detailsElement.innerHTML = details;
  }

  let countdownElement = null;
  let progressBar = null;
  let progressFill = null;
  let countdownInterval = null;

  if (duration > 0) {
    countdownElement = document.createElement('div');
    countdownElement.style.cssText = `margin-top: 25px; font-size: 14px; opacity: 0.85; font-weight: 500;`;
    let timeLeft = Math.floor(duration / 1000);
    countdownElement.textContent = `This window will close in ${timeLeft} second`;

    progressBar = document.createElement('div');
    progressBar.style.cssText = `
      width: 100%; height: 4px; background: rgba(255, 255, 255, 0.3);
      border-radius: 2px; margin-top: 15px; overflow: hidden;
    `;
    progressFill = document.createElement('div');
    progressFill.style.cssText = `
      height: 100%; background: rgba(255, 255, 255, 0.85); width: 100%;
      border-radius: 2px; transition: width ${duration}ms linear;
    `;
    progressBar.appendChild(progressFill);
  } else {
    const manual = document.createElement('div');
    manual.style.cssText = `margin-top: 25px; font-size: 14px; opacity: 0.85; font-weight: 500;`;
    manual.textContent = 'กด ESC หรือคลิกด้านนอกเพื่อปิด';
    countdownElement = manual;
  }

  popup.appendChild(iconElement);
  popup.appendChild(titleElement);
  popup.appendChild(messageElement);
  if (detailsElement) popup.appendChild(detailsElement);
  if (countdownElement) popup.appendChild(countdownElement);
  if (progressBar) popup.appendChild(progressBar);

  overlay.appendChild(popup);
  document.body.appendChild(overlay);

  if (duration > 0 && progressFill) {
    const startTime = Date.now();
    setTimeout(() => { progressFill.style.width = '0%'; }, 100);

    countdownInterval = setInterval(() => {
      let timeLeft = Math.floor((duration - (Date.now() - startTime)) / 1000);
      if (timeLeft < 0) timeLeft = 0;
      countdownElement.textContent = `This window will close in ${timeLeft} seconds`;
      if (timeLeft <= 0) clearInterval(countdownInterval);
    }, 1000);

    setTimeout(() => {
      overlay.style.animation = 'fadeIn .3s ease-in-out reverse';
      setTimeout(() => overlay.remove(), 300);
      if (countdownInterval) clearInterval(countdownInterval);
    }, duration);
  }

  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) { if (countdownInterval) clearInterval(countdownInterval); overlay.remove(); }
  });
  document.addEventListener('keydown', function esc(e) {
    if (e.key === 'Escape') {
      if (countdownInterval) clearInterval(countdownInterval);
      overlay.remove(); document.removeEventListener('keydown', esc);
    }
  });
}

/** D) แสดง Location Popup จาก LMS (GO TO: <ShelfName>) */
export function showLMSLocationPopup(lotNo, shelfLocation, type = 'warning', duration = 0) {
  console.log(`[NTF] showLMSLocationPopup called for ${lotNo} at ${shelfLocation}`);
  // ลบของเก่าถ้ามี
  const existing = document.getElementById('lmsLocationPopup');
  if (existing) existing.remove();

  // ใส่ keyframes หนึ่งครั้ง
  if (!document.getElementById('lmsLocationPopupStyles')) {
    const style = document.createElement('style');
    style.id = 'lmsLocationPopupStyles';
    style.textContent = `
@keyframes lmsLocationFadeIn   { from { opacity: 0 } to { opacity: 1 } }
@keyframes lmsLocationSlideIn  { from { transform: translateY(-50px); opacity: 0 } to { transform: translateY(0); opacity: 1 } }
`;
    document.head.appendChild(style);
  }

  // theme สีตาม type
  let bg = '#ff6b35', border = '#e55a2b';      // warning/default
  if (type === 'error') { bg = '#ff4757'; border = '#ff3838'; }
  if (type === 'success') { bg = '#2ed573'; border = '#1dd1a1'; }
  if (type === 'info') { bg = '#3742fa'; border = '#2f3542'; }

  // overlay
  const overlay = document.createElement('div');
  overlay.id = 'lmsLocationPopup';
  overlay.style.cssText = BASE_OVERLAY_STYLE;

  // กล่อง
  const popup = document.createElement('div');
  popup.style.cssText = `
    background: ${bg}; color: #fff;
    padding: 40px 50px; border-radius: 15px;
    box-shadow: 0 20px 60px rgba(0,0,0,.4);
    max-width: 520px; width: 90%; text-align: center;
    position: relative; border: 3px solid ${border};
    animation: slideInDown .35s ease-out;
    font-weight: bold;
  `;

  // เนื้อหา
  const lot = document.createElement('div');
  lot.textContent = `Lot No. ${lotNo ?? '-'}`;
  lot.style.cssText = `
    font-size: 28px; font-weight: 800; margin: 0 0 26px 0;
    text-shadow: 2px 2px 4px rgba(0,0,0,.25);
  `;

  const goTo = document.createElement('div');
  goTo.textContent = 'GO TO:';
  goTo.style.cssText = `font-size: 18px; opacity: .9; margin: 0 0 10px 0;`;

  const loc = document.createElement('div');
  loc.textContent = (shelfLocation && shelfLocation !== 'UNKNOWN') ? shelfLocation : 'UNKNOWN';
  loc.style.cssText = `
    font-size: 34px; font-weight: 900; letter-spacing: .5px;
    margin: 0 0 32px 0; text-shadow: 2px 2px 4px rgba(0,0,0,.25);
  `;

  const ok = document.createElement('button');
  ok.textContent = 'OK';
  ok.style.cssText = `
    background: rgba(255,255,255,.95); color: ${bg};
    border: none; padding: 12px 40px; border-radius: 8px;
    font-size: 18px; font-weight: 800; cursor: pointer;
    transition: all .2s; box-shadow: 0 4px 15px rgba(0,0,0,.2);
    min-width: 120px;
  `;
  ok.addEventListener('mouseenter', () => {
    ok.style.background = '#fff';
    ok.style.transform = 'translateY(-2px)';
    ok.style.boxShadow = '0 6px 20px rgba(0,0,0,.3)';
  });
  ok.addEventListener('mouseleave', () => {
    ok.style.background = 'rgba(255,255,255,.95)';
    ok.style.transform = 'translateY(0)';
    ok.style.boxShadow = '0 4px 15px rgba(0,0,0,.2)';
  });
  ok.addEventListener('click', () => overlay.remove());

  popup.appendChild(lot);
  popup.appendChild(goTo);
  popup.appendChild(loc);
  popup.appendChild(ok);
  overlay.appendChild(popup);
  document.body.appendChild(overlay);

  // auto-close (optional)
  if (duration > 0) {
    setTimeout(() => {
      if (overlay.parentNode) {
        overlay.style.animation = 'lmsLocationFadeIn .25s ease-in reverse';
        setTimeout(() => overlay.remove(), 250);
      }
    }, duration);
  }

  // ปิดด้วยคลิกนอก/ESC
  overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.remove(); });
  document.addEventListener('keydown', function esc(e) {
    if (e.key === 'Escape') { overlay.remove(); document.removeEventListener('keydown', esc); }
  });

  // โฟกัสปุ่ม OK
  setTimeout(() => ok.focus(), 80);
}

/** E) แสดง popup ยืนยันการทำงานเสร็จสิ้น (Success Popup) */
export function showLotCompletionPopup(lotNo) {
  const overlay = document.createElement('div');
  overlay.style.cssText = BASE_OVERLAY_STYLE;

  const popup = document.createElement('div');
  popup.style.cssText = BASE_POPUP_STYLE + `
    background: linear-gradient(135deg, #28a745, #20c997);
    max-width: 550px;
  `;

  popup.innerHTML = `
    <div style="font-size: 80px; margin-bottom: 20px; animation: bounce 1s ease-in-out infinite;">✅</div>
    <div style="font-size: 32px; font-weight: bold; color: white; margin-bottom: 15px; text-shadow: 2px 2px 4px rgba(0,0,0,0.3);">
      Job Completed
    </div>
    <div style="font-size: 24px; color: white; margin-bottom: 25px; text-shadow: 1px 1px 2px rgba(0,0,0,0.3);">
      Lot: <strong>${lotNo ?? '-'}</strong>
    </div>
    <div style="display: flex; justify-content: center; margin-top: 20px;">
      <button id="completionOk" style="
        padding: 12px 40px; font-size: 20px; font-weight: bold;
        background: white; color: #28a745; border: none; border-radius: 10px; cursor: pointer;
        box-shadow: 0 4px 15px rgba(0,0,0,0.2); transition: all 0.2s;
        min-width: 150px;
      ">OK</button>
    </div>
    <div style="font-size: 14px; color: white; margin-top: 25px; opacity: 0.8;">
      Dismissing in <span id="completionCountdown">3</span>s
    </div>
  `;

  overlay.appendChild(popup);
  document.body.appendChild(overlay);
  const closePopup = () => {
    overlay.style.animation = 'fadeOut 0.3s ease-in-out forwards';
    setTimeout(() => {
      if (document.body.contains(overlay)) overlay.remove();
      // 🔄 STANDARDIZED: Soft Refresh via WebSocket Snapshot (same as autoRefresh.js)
      console.info('[NTF] Lot completion popup closed, requesting snapshot...');
      try {
        if (wsSend) {
          wsSend({ type: 'ui:request_snapshot' });
        } else {
          // Fallback to manual if WS not available
          window.renderAll?.() || window.renderShelfGrid?.();
        }
        // Ensure we are in the right view
        window.goToQueueSelection?.();
      } catch (e) {
        console.warn('[NTF] Soft refresh failed, attempting manual UI sync...', e);
        // Never reload! It freezes the Pi and causes the "Offline" dinosaur page.
        // Instead, just perform the safest possible local UI update.
        try {
          window.renderAll?.() || window.renderShelfGrid?.();
          window.goToQueueSelection?.();
        } catch (err) {
          showNotification('Job list may be out of sync. Please wait.', 'warning');
        }
      }
    }, 300);
  };

  let timeLeft = 7;
  const timer = setInterval(() => {
    timeLeft--;
    const el = document.getElementById('completionCountdown');
    if (el) el.textContent = timeLeft;
    if (timeLeft <= 0) {
      clearInterval(timer);
      closePopup();
    }
  }, 1000);

  popup.querySelector('#completionOk').addEventListener('click', () => {
    clearInterval(timer);
    closePopup();
  });

  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) { clearInterval(timer); closePopup(); }
  });

  document.addEventListener('keydown', function esc(e) {
    if (e.key === 'Escape') {
      clearInterval(timer);
      closePopup();
      document.removeEventListener('keydown', esc);
    }
  });

  // Focus the OK button
  setTimeout(() => popup.querySelector('#completionOk').focus(), 150);
}

/** F) LMS HELPERS — Unknown LOT flow + override selector */
// ดึงคิวอย่างปลอดภัย (รองรับกรณี window.getQueue ไม่มี/พัง)
function _getQueueSafe() {
  try {
    if (typeof window.getQueue === 'function') {
      const q = window.getQueue();
      return Array.isArray(q) ? q : [];
    }
    const raw = localStorage.getItem('shelfQueue');
    return raw ? JSON.parse(raw) : [];
  } catch { return []; }
}

// เก็บ reference ฟังก์ชันเดิมไว้ (ถ้ามี)
const _originalFindAndSelectJobByLot = window.findAndSelectJobByLot || null;

/** เรียก LMS API เพื่อตรวจสอบชั้นที่ถูกต้องของ LOT (นอกคิว) */
export async function checkShelfFromLMS(lotNo, placeFlg = '1') {
  if (!lotNo) {
    showLMSAlertPopup('Incomplete Data', 'Please specify LOT number', null, 'error', 0);
    return null;
  }

  try {
    showNotification(`Checking LOT ${lotNo} from LMS...`, 'info');

    const wsOk = wsSend({ type: 'lms:check_lot', payload: { lot_no: lotNo } });
    if (!wsOk) {
      // Fallback or handle error if WS closed
      console.warn('[NTF] wsSend failed for lms:check_lot');
    }

    const res = await fetch('/api/shelf/askCorrectShelf', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lot_no: lotNo })
    });

    const result = await res.json().catch(() => ({}));
    console.log('[NTF] LMS askCorrectShelf:', res.status, result);

    if (res.ok && result.status === 'success') {
      // ✅ FIX: รองรับโครงสร้าง response ของ Dummy Server (ซ้อนอยู่ใน data)
      const correctShelf = result.correct_shelf_name || result.data?.correct_shelf_name || result.correct_shelf || 'UNKNOWN';

      // ✅ FIX: ถ้าได้ UNKNOWN หรือ UNBOUND ให้ถือว่าไม่พบใน LMS
      if (['UNKNOWN', 'UNBOUND_SHELF', 'UNBOUND'].includes(correctShelf.toUpperCase())) {
        showLMSAlertPopup(
          'Not found in LMS',
          `Lot ${result.lot_no || lotNo} location is UNKNOWN`,
          null,
          'error',
          5000
        );
        return { success: false, error: 'UNKNOWN_LOCATION', message: 'Location is UNKNOWN' };
      }

      console.log(`[NTF] Extracted correctShelf: "${correctShelf}" from result:`, result);
      showLMSLocationPopup(result.lot_no || lotNo, correctShelf, 'warning', 0);
      return { success: true, correctShelf, lotNo: result.lot_no || lotNo };
    }

    showLMSAlertPopup(
      'Not found in LMS',
      result.message || `LOT ${lotNo} is not in the system`,
      null,
      'error',
      5000
    );
    return { success: false, error: result.error || 'UNKNOWN', message: result.message || '' };

  } catch (err) {
    console.error('[NTF] LMS API Error:', err);
    showLMSAlertPopup('🚫 Connection Error', 'Cannot connect to LMS system', null, 'error', 5000);
    return { success: false, error: 'NETWORK_ERROR', message: err.message };
  }
}

/** เมื่อสแกน LOT ที่ไม่อยู่ในคิว: แสดงเตือน + ยิง LMS + อนาคตค่อยตัดสินใจสร้างงานใหม่ */
export async function handleUnknownLotScanned(scannedLot) {
  if (!scannedLot) return;

  console.log(`[NTF] Processing unknown LOT: ${scannedLot} `);

  // เผื่อคิวเพิ่ง sync: ลองหาในคิวอีกรอบ
  const q = _getQueueSafe();
  const inQueue = q.find(j => j?.lot_no === scannedLot);
  if (inQueue) {
    showNotification(`พบ LOT ${scannedLot} ในคิว - กำลังเลือก...`, 'success');
    if (typeof _originalFindAndSelectJobByLot === 'function') {
      _originalFindAndSelectJobByLot(scannedLot);
    }
    return;
  }

  // ไม่อยู่ในคิว → แสดง popup แบบเก่า (แจ้งเตือน) แล้วเรียก LMS
  showLMSAlertPopup(
    'LOT Not in Job Queue',
    `LOT ${scannedLot} not found in current job queue`,
    null,
    'warning',
    3000
  );

  // สมมติเป็น Place (1) ใน phase นี้
  setTimeout(() => { checkShelfFromLMS(scannedLot, '1'); }, 1000);
}

/* ---------- Export to legacy global (ui_logic เดิม / inline onclick) ---------- */
if (!window.showNotification) window.showNotification = showNotification;
if (!window.clearPersistentNotifications) window.clearPersistentNotifications = clearPersistentNotifications;
if (!window.protectPersistentNotifications) window.protectPersistentNotifications = protectPersistentNotifications;
if (!window.showLMSNotification) window.showLMSNotification = showLMSNotification;

if (!window.showJobConfirmationPopup) window.showJobConfirmationPopup = showJobConfirmationPopup;
if (!window.showLotCompletionPopup) window.showLotCompletionPopup = showLotCompletionPopup;
if (!window.showLotFormatWarningPopup) window.showLotFormatWarningPopup = showLotFormatWarningPopup;
if (!window.showLMSAlertPopup) window.showLMSAlertPopup = showLMSAlertPopup;
if (!window.showLMSLocationPopup) window.showLMSLocationPopup = showLMSLocationPopup;

if (!window.handleUnknownLotScanned) window.handleUnknownLotScanned = handleUnknownLotScanned;
if (!window.checkShelfFromLMS) window.checkShelfFromLMS = checkShelfFromLMS;
if (!window.showHardwareErrorPopup) window.showHardwareErrorPopup = showHardwareErrorPopup;
if (!window.hideHardwareErrorPopup) window.hideHardwareErrorPopup = hideHardwareErrorPopup;
/** G) Hardware Error Popups */
export function showHardwareErrorPopup(health) {
  const existing = document.getElementById('hardware-error-overlay');
  if (existing) existing.remove();

  const overlay = document.createElement('div');
  overlay.id = 'hardware-error-overlay';
  overlay.style.cssText = BASE_OVERLAY_STYLE;

  const bgColor = 'linear-gradient(135deg, #b91c1c, #7f1d1d)'; // Red for all hardware issues

  const popup = document.createElement('div');
  popup.style.cssText = BASE_POPUP_STYLE + `
    background: ${bgColor};
    max-width: 700px;
    border: 4px solid rgba(255,255,255,0.2);
  `;

  const missingBoards = health.boards.filter(b => b.status !== 'online');
  const boardListHtml = missingBoards.map(b =>
    `<li style="margin-bottom: 8px;">Board <strong>${b.address}</strong>: <span style="text-transform: capitalize;">${b.status.replace('_', ' ')}</span></li>`
  ).join('');

  popup.innerHTML = `
    <div style="font-size: 80px; margin-bottom: 30px; animation: bounce 1s infinite;">⚠️</div>
    <div style="font-size: 42px; font-weight: 900; color: white; margin-bottom: 20px; text-shadow: 2px 2px 4px rgba(0,0,0,0.3);">
      ระบบสวิตช์ขัดข้อง
    </div>
    <div style="font-size: 28px; font-weight: bold; color: #fffee0; margin-bottom: 40px; line-height: 1.4;">
      ระบบไม่สามารถใช้งานได้<br>กรุณาติดต่อ IED ทันที
    </div>
    <button onclick="this.closest('#hardware-error-overlay').remove()" style="
        background: white; color: #92400e; border: none; padding: 15px 40px; 
        border-radius: 12px; font-size: 20px; font-weight: bold; cursor: pointer;
        box-shadow: 0 4px 15px rgba(0,0,0,0.3);
      ">ปิดแจ้งเตือน (Dismiss)</button>
    `;

  overlay.appendChild(popup);
  document.body.appendChild(overlay);

  overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.remove(); });
}

export function hideHardwareErrorPopup() {
  const existing = document.getElementById('hardware-error-overlay');
  if (existing) {
    existing.style.animation = 'fadeOut 0.3s ease-in-out forwards';
    setTimeout(() => existing.remove(), 300);
  }
}
// ====== Store Subscriptions ======
store.subscribe(KEYS.HARDWARE_HEALTH, (health) => {
  if (!health || !health.boards) return;
  const missing = health.boards.filter(b => b.status !== 'online');
  if (missing.length > 0) {
    showHardwareErrorPopup(health);
  } else {
    hideHardwareErrorPopup();
  }
});
