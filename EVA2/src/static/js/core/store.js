// static/js/core/store.js

/**
 * Standard Keys for the Global Store
 */
export const KEYS = {
  ACTIVE_JOB: 'activeJob',
  SHELF_STATE: 'shelfState',
  QUEUE: 'queue',
  HARDWARE_HEALTH: 'hardwareHealth',
  GATEWAY_ONLINE: 'gatewayOnline',
  CONFIG: 'config',
  ACTIVE_LOT: 'activeLot', // For the new Event Worker active lot status
  ERROR_PINGS: 'errorPings', // For wrong button press highlights
  LAYOUT: 'layout', // For SHELF_CONFIG, INACTIVE_CELLS
  OCCUPANCY: 'occupancy', // For __SHELF_OCCUPIED__
  UI_STATUS: 'uiStatus', // For overlays/modal states
};

/**
 * Persisted Keys (saved to localStorage)
 */
const PERSISTED_KEYS = [
  KEYS.ACTIVE_JOB, KEYS.SHELF_STATE, KEYS.QUEUE,
  KEYS.LAYOUT, KEYS.OCCUPANCY,
  'globalShelfState', 'shelfQueue'
];

// localStorage helpers
export const ls = {
  get(k, def = null) {
    try {
      const v = localStorage.getItem(k);
      return v == null ? def : JSON.parse(v);
    } catch { return def; }
  },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)); },
  remove(k) { localStorage.removeItem(k); }
};

/**
 * Reactive State Management
 */
class StateStore {
  constructor() {
    this.state = {
      [KEYS.ACTIVE_JOB]: ls.get('activeJob', null),
      [KEYS.SHELF_STATE]: ls.get('globalShelfState', []),
      [KEYS.QUEUE]: ls.get('shelfQueue', []),
      [KEYS.HARDWARE_HEALTH]: null,
      [KEYS.GATEWAY_ONLINE]: false,
      [KEYS.CONFIG]: {},
      [KEYS.ACTIVE_LOT]: null,
      [KEYS.ERROR_PINGS]: {}, // { "L1B1": timestamp }
      [KEYS.LAYOUT]: ls.get('shelfLayout', { config: {}, inactive: {} }),
      [KEYS.OCCUPANCY]: ls.get('shelfOccupancy', []),
      [KEYS.UI_STATUS]: { gatewayOverlay: false, loading: false }
    };
    this.subscribers = {};
  }

  /**
   * Subscribe to changes for a specific key.
   * @returns {Function} unsubscribe function
   */
  subscribe(key, fn) {
    if (!this.subscribers[key]) this.subscribers[key] = [];
    this.subscribers[key].push(fn);
    return () => {
      this.subscribers[key] = this.subscribers[key].filter(s => s !== fn);
    };
  }

  /**
   * Update state and notify subscribers.
   */
  set(key, val, force = false) {
    const oldVal = this.state[key];

    // Use JSON stringification for deep comparison of arrays/objects
    const isSame = !force && JSON.stringify(oldVal) === JSON.stringify(val);
    if (isSame) return;

    this.state[key] = val;

    // Persist to localStorage if needed
    if (key === KEYS.ACTIVE_JOB) ls.set('activeJob', val);
    if (key === KEYS.SHELF_STATE) ls.set('globalShelfState', val);
    if (key === KEYS.QUEUE) ls.set('shelfQueue', val);
    if (key === KEYS.LAYOUT) ls.set('shelfLayout', val);
    if (key === KEYS.OCCUPANCY) ls.set('shelfOccupancy', val);

    // Notify subscribers
    if (this.subscribers[key]) {
      this.subscribers[key].forEach(fn => {
        try { fn(val, oldVal); } catch (e) {
          console.error(`[Store] Error notifying subscriber for "${key}":`, e);
        }
      });
    }
  }

  /**
   * Multi-state update (bulk) with batched notifications.
   */
  patch(updates, force = false) {
    const updatedKeys = [];
    Object.entries(updates).forEach(([key, val]) => {
      const oldVal = this.state[key];
      const isSame = !force && JSON.stringify(oldVal) === JSON.stringify(val);
      if (!isSame) {
        this.state[key] = val;
        updatedKeys.push({ key, oldVal, newVal: val });

        // Persist to localStorage if needed
        if (key === KEYS.ACTIVE_JOB) ls.set('activeJob', val);
        if (key === KEYS.SHELF_STATE) ls.set('globalShelfState', val);
        if (key === KEYS.QUEUE) ls.set('shelfQueue', val);
        if (key === KEYS.LAYOUT) ls.set('shelfLayout', val);
        if (key === KEYS.OCCUPANCY) ls.set('shelfOccupancy', val);
      }
    });

    // Notify subscribers for each updated key
    updatedKeys.forEach(({ key, oldVal, newVal }) => {
      if (this.subscribers[key]) {
        this.subscribers[key].forEach(fn => {
          try { fn(newVal, oldVal); } catch (e) {
            console.error(`[Store] Error notifying subscriber for "${key}":`, e);
          }
        });
      }
    });
  }

  get(key, def = null) {
    return this.state[key] !== undefined ? this.state[key] : def;
  }
}

// Singleton Instance
export const store = new StateStore();

/**
 * Backward Compatibility Wrappers (Legacy Exports)
 */
export function getActiveJob() { return store.get(KEYS.ACTIVE_JOB); }
export function setActiveJob(job) { store.set(KEYS.ACTIVE_JOB, job); }
export function clearActiveJob() { store.set(KEYS.ACTIVE_JOB, null); }

export function getQueue() { return store.get(KEYS.QUEUE); }
export function setQueue(q) { store.set(KEYS.QUEUE, Array.isArray(q) ? q : []); }
export function addToQueue(job) {
  const q = store.get(KEYS.QUEUE) || [];
  q.push(job);
  store.set(KEYS.QUEUE, [...q]);
}
export function removeFromQueueByIndex(idx) {
  const q = store.get(KEYS.QUEUE) || [];
  if (idx >= 0 && idx < q.length) {
    q.splice(idx, 1);
    store.set(KEYS.QUEUE, [...q]);
  }
  return q;
}

export function getShelfState() { return store.get(KEYS.SHELF_STATE); }
export function setShelfState(v) { store.set(KEYS.SHELF_STATE, v); }

export function getLotsInCell(level, block) {
  const shelfState = store.get(KEYS.SHELF_STATE);
  const L = String(level), B = String(block);
  for (const cellData of shelfState) {
    if (Array.isArray(cellData)) {
      const [lv, bk, lots] = cellData;
      if (String(lv) === L && String(bk) === B) return lots || [];
    } else if (cellData && (cellData.level != null) && (cellData.block != null)) {
      if (String(cellData.level) === L && String(cellData.block) === B) return cellData.lots || [];
    }
  }
  return [];
}
