// static/js/ui/barcodeScanner.js
import { getQueue } from '../core/store.js';
import { parseLocationFromBarcode } from '../lib/barcode.js';

// ---- small helpers / fallbacks ----
const showNotification = (msg, type = 'info') =>
  (window.showNotification ? window.showNotification(msg, type) : console.log(`[NOTI:${type}]`, msg));

const isValidLotNumberFormat = (lot) =>
  /^[A-Za-z0-9\-_/]{3,30}(\.[0-9]{1,3})?$/.test(String(lot || '').trim());

// ---- core ----
let _focusInterval = null;

export function setupBarcodeScanner() {
  const scannerInput = document.getElementById('barcode-scanner-input');
  const lotInput = document.getElementById('lot-no-input');
  const debugInput = document.getElementById('debug-keyboard-input');

  console.log('[barcode] setupBarcodeScanner (Global Mode) initialized');

  // Robust Global Focus Management
  const refocus = () => {
    // 1) Find which inputs are actually focusable/visible
    const queueView = document.getElementById('queueSelectionView');
    const isQueueVisible = (queueView && queueView.style.display !== 'none');

    // 2) Determine targets
    const activeEl = document.activeElement;
    const isUserTypingInManualInput = (lotInput && activeEl === lotInput);
    const isUserTypingInDebugInput = (debugInput && activeEl === debugInput);

    // 3) Decision:
    // If user is in queue view and typing manually, OR typing in debug keyboard, let them.
    // Otherwise, always pull focus to the global hidden scanner.
    if ((isQueueVisible && isUserTypingInManualInput) || isUserTypingInDebugInput) {
      return;
    }

    if (scannerInput && activeEl !== scannerInput) {
      // Small delay prevents focus-stealing loops during tab/navigation
      scannerInput.focus();
    }
  };

  // Aggressive focus policy
  if (_focusInterval) clearInterval(_focusInterval);
  _focusInterval = setInterval(refocus, 1000);

  // Refocus on any user interaction to catch the scanner
  document.addEventListener('mousedown', () => setTimeout(refocus, 100), { passive: true });
  document.addEventListener('keydown', (ev) => {
    // Only pull focus if user isn't already focused on an input
    const tag = document.activeElement.tagName;
    if (tag !== 'INPUT' && tag !== 'TEXTAREA') {
      refocus();
    }
  }, { passive: true });

  if (scannerInput) {
    scannerInput.onkeydown = (ev) => {
      // Detailed logging for hardware debugging
      console.log(`[barcode] Global Input KeyDown: "${ev.key}" (Code: ${ev.code})`);
    };
    scannerInput.onkeyup = (ev) => {
      if (ev.key === 'Enter') {
        processScanInput(scannerInput.value);
        scannerInput.value = '';
      }
    };
    scannerInput.onblur = () => setTimeout(refocus, 100);
  }

  if (lotInput) {
    lotInput.onkeyup = (ev) => {
      if (ev.key === 'Enter') {
        processScanInput(lotInput.value);
        lotInput.value = '';
      }
    };
  }

  // Initial focus
  refocus();
}

/**
 * Unified processing logic for BOTH global scanner and manual search
 */
export function processScanInput(raw) {
  const valet = String(raw || '').trim();
  if (!valet) return;

  console.log(`[barcode] processing input: "${valet}"`);

  const q = getQueue() || [];
  const activeLot = (window.getActiveLotSession?.() || window.__ACTIVE_LOT__ || null);

  // 1) DEBUG Position Parsing (Restored)
  const loc = parseLocationFromBarcode(valet, {
    totalLevels: Number(window.TOTAL_LEVELS || Object.keys(window.SHELF_CONFIG || {}).length || 0),
    shelfConfig: window.SHELF_CONFIG || {},
  });

  if (loc) {
    const pos = `L${loc.level}B${loc.block}`;
    if (!activeLot) {
      showNotification('Select lot first (position hit ignored).', 'warning');
      return;
    }
    console.log(`[barcode] debug position hit: ${pos}`);
    window.wsSend?.({ type: 'debug:position_hit', payload: { position: pos } });
    showNotification(`🧪 Debug position hit: ${pos}`, 'info');
    return;
  }

  // 2) Safety: If a lot is active, prevent switching
  if (activeLot) {
    if (activeLot.lot_no === valet) {
      showNotification(`Lot ${valet} already active`, 'info');
    } else {
      // Check if scanned barcode is actually a lot in queue to avoid positions (if parsed as lot)
      const isAnotherLot = q.some(j => j?.lot_no === valet);
      if (isAnotherLot) {
        showNotification(`Cannot switch to ${valet} while ${activeLot.lot_no} is active`, 'warning');
      } else {
        console.log(`[barcode] ignored input "${valet}" while lot active`);
      }
    }
    return;
  }

  // 3) Try exact match in queue
  const match = q.find(j => j?.lot_no === valet);
  if (match) {
    console.log(`[barcode] match found: ${valet}`);
    if (window.activateLotAndNavigate) {
      window.activateLotAndNavigate(valet);
    } else {
      window.wsSend?.({ type: 'lot:activate', payload: { lot_no: valet } });
      showNotification(`Activate lot: ${valet}`, 'success');
    }
    return;
  }

  // 4) Try unknown lot / LMS check if format is valid
  if (isValidLotNumberFormat(valet)) {
    if (typeof window.handleUnknownLotScanned === 'function') {
      window.handleUnknownLotScanned(valet);
    } else {
      showNotification(`Lot not found: ${valet}`, 'error');
    }
  } else {
    // showNotification(`Invalid barcode: ${valet}`, 'error');
    if (typeof window.showLotFormatWarningPopup === 'function') {
      window.showLotFormatWarningPopup(valet);
    } else {
      showNotification(`Invalid barcode: ${valet}`, 'error');
    }
  }
}

// ---- Maintain existing names for bridge/backwards compatibility ----
export function handleLotSearch() {
  const input = document.getElementById('lot-no-input');
  if (input) {
    processScanInput(input.value);
    input.value = '';
  }
}

export function handleBarcodeScanned() {
  const input = document.getElementById('barcode-scanner-input');
  if (input) {
    processScanInput(input.value);
    input.value = '';
  }
}

// ---- legacy bridge ----
if (!window.setupBarcodeScanner) window.setupBarcodeScanner = setupBarcodeScanner;
if (!window.handleBarcodeScanned) window.handleBarcodeScanned = handleBarcodeScanned;
if (!window.handleLotSearch) window.handleLotSearch = handleLotSearch;
if (!window.processScanInput) window.processScanInput = processScanInput;
