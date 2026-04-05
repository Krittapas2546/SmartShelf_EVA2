/**
 * autoRefresh.js
 * Automatically reloads the page if the system is idle (no active lot) 
 * for more than 2 minutes.
 */

import { wsSend } from './ws.js';

const REFRESH_TIMEOUT_MS = 1 * 60 * 1000;
const SOFT_SYNC_MS = 30 * 1000;           // 30 seconds soft sync
let refreshTimer = null;
let softSyncTimer = null;

// Function removed, check moved inline in startRefreshTimer for better logging

/**
 * Starts or restarts the refresh timer
 */
export function startRefreshTimer(reason = 'activity') {
    stopRefreshTimer();

    // console.debug(`[AutoRefresh] Timer started/reset. Reason: ${reason}`);

    refreshTimer = setTimeout(() => {
        // Safety guard: Don't refresh if a lot is active
        const activeLot = window.getActiveLotSession?.() || window.__ACTIVE_LOT__ || null;
        if (activeLot) {
            console.log(`[AutoRefresh] Idle for 1m, but blocking refresh because LOT ${activeLot.lot_no || 'unknown'} is active.`);
            // If active, we just retry later
            startRefreshTimer('lot_active_retry');
            return;
        }

        if (wsSend && window.__WS_STATE?.socket?.readyState === 1) {
            console.info('[AutoRefresh] System idle for 1 minute. Requesting soft snapshot...');
            wsSend({ type: 'ui:request_snapshot' });
            startRefreshTimer('soft_refresh_cycle');
        } else {
            console.warn('[AutoRefresh] Sync required but WebSocket disconnected. Waiting for auto-reconnect...');
            // Don't reload! It causes "Offline" dinosaur page if backend/network is spotty.
            // ws.js handles reincarnation. We just wait and retry this logic later.
            startRefreshTimer('ws_wait_retry');
        }
    }, REFRESH_TIMEOUT_MS);

    // 🔄 NEW: Soft Sync Heartbeat (request data without flicker)
    startSoftSync();
}

/**
 * Periodically requests a snapshot if idle
 */
function startSoftSync() {
    stopSoftSync();
    softSyncTimer = setTimeout(() => {
        const activeLot = window.getActiveLotSession?.() || window.__ACTIVE_LOT__ || null;
        if (!activeLot) {
            // console.debug('[AutoRefresh] Idle: Requesting soft sync (snapshot)');
            wsSend?.({ type: 'ui:request_snapshot' });
        }
        startSoftSync();
    }, SOFT_SYNC_MS);
}

function stopSoftSync() {
    if (softSyncTimer) {
        clearTimeout(softSyncTimer);
        softSyncTimer = null;
    }
}

/**
 * Stops the refresh timer
 */
export function stopRefreshTimer() {
    if (refreshTimer) {
        clearTimeout(refreshTimer);
        refreshTimer = null;
    }
    stopSoftSync();
}

/**
 * Resets the idle timer on activity
 */
function resetActivity() {
    startRefreshTimer('user_interaction');
}

/**
 * Initialize the auto-refresh service
 */
export function initAutoRefresh() {
    console.info('[AutoRefresh] Service started. 1-minute event-driven refresh enabled.');

    // 1. Listen for global activity to reset the timer
    const events = ['mousedown', 'mousemove', 'keydown', 'scroll', 'touchstart'];
    events.forEach(name => {
        document.addEventListener(name, resetActivity, { passive: true });
    });

    // 2. Start initial timer
    startRefreshTimer();
}

// Also expose as global for non-module usage if needed
window.initAutoRefresh = initAutoRefresh;
window.startRefreshTimer = startRefreshTimer;
window.stopRefreshTimer = stopRefreshTimer;
