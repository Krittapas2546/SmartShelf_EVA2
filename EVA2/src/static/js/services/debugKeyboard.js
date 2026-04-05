// /static/js/services/debugKeyboard.js
// === Debug Keyboard via isolated input lane (legacy principle) ===

let enabled = false;
let inputEl = null;

function showInfo(msg) { window.showNotification?.(msg, 'info'); }
function showError(msg) { window.showNotification?.(msg, 'error'); }
function showSuccess(msg) { window.showNotification?.(msg, 'success'); }

async function getHandleButtonPress() {
  if (window.buttonService?.handleButtonPress) {
    return window.buttonService.handleButtonPress;
  }
  try {
    const mod = await import('./buttonService.js');
    window.buttonService = { ...(window.buttonService || {}), ...mod };
    return mod.handleButtonPress;
  } catch (e) {
    console.warn('[debugKeyboard] buttonService load failed', e);
    return null;
  }
}

/* -----------------------------
   parsing helpers
------------------------------*/
function parsePositionCode(txt) {
  const m = String(txt).trim().toUpperCase()
    .match(/^L?(\d+)[\s,\-_/xX]?B?(\d+)$/);
  if (!m) return null;
  return { level: +m[1], block: +m[2] };
}

function validatePosition(level, block) {
  const cfg = window.SHELF_CONFIG || {};
  const maxB = cfg?.[level] || 0;
  return level >= 1 && block >= 1 && block <= maxB;
}

/* -----------------------------
   core actions
------------------------------*/
async function simulatePosition(level, block) {
  const fn = await getHandleButtonPress();
  if (!fn) return showError('handleButtonPress not available');

  fn({
    button_index: -1,
    position: `L${level}B${block}`,
    timestamp: Date.now(),
    source: 'debug_keyboard'
  });

  showSuccess(`Simulated L${level}B${block}`);
}

async function manualComplete(lot) {
  if (!lot) return showError('No LOT to complete');

  const res = await fetch('/command/complete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lot_no: lot })
  });

  const data = await res.json().catch(() => ({}));
  if (res.ok && (data.status === 'success' || data.code === 200)) {
    if (typeof window.showLotCompletionPopup === 'function') {
      window.showLotCompletionPopup(lot);
    } else {
      showSuccess(`Completed LOT ${lot}`);
    }
  } else {
    showError(`Complete failed`);
  }
}

/* -----------------------------
   input handler (legacy-style)
------------------------------*/
function handleEnter() {
  const value = inputEl.value.trim();
  inputEl.value = '';
  if (!value) return;

  // 1) position
  const pos = parsePositionCode(value);
  if (pos) {
    if (!validatePosition(pos.level, pos.block)) {
      return showError(`Invalid L${pos.level}B${pos.block}`);
    }
    return simulatePosition(pos.level, pos.block);
  }

  // 2) LOT → manual complete
  manualComplete(value);
}

/* -----------------------------
   lifecycle
------------------------------*/
function attach() {
  inputEl = document.getElementById('debug-keyboard-input');
  if (!inputEl) {
    console.error('[debugKeyboard] debug-keyboard-input not found');
    return;
  }

  inputEl.addEventListener('keyup', (e) => {
    if (!enabled) return;
    if (e.key === 'Enter') handleEnter();
  });

  // focus loop (เหมือนยุคเก่า)
  setInterval(() => {
    if (enabled && document.activeElement !== inputEl) {
      inputEl.focus();
    }
  }, 200);
}

document.addEventListener('keydown', (e) => {
  // F6 toggle (global ได้ เพราะไม่พิมพ์ข้อมูล)
  if (e.code === 'F6') {
    enabled = !enabled;
    showInfo(enabled ? '🧪 Debug Keyboard ON' : '📴 Debug Keyboard OFF');
    if (enabled) inputEl?.focus();
  }
});

// public API
export function enableDebugKeyboard() {
  attach();
  enabled = true;
  inputEl?.focus();
  showInfo('🧪 Debug Keyboard ON');
}

export function disableDebugKeyboard() {
  enabled = false;
  showInfo('📴 Debug Keyboard OFF');
}
