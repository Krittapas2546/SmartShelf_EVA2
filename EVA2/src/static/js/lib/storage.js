// static/js/utils/storage.js
export const KEYS = {
  ACTIVE_JOB: 'activeJob',
  GLOBAL_SHELF_STATE: 'globalShelfState',
  QUEUE: 'shelfQueue',
};

export const store = {
  get(k, def=null){ try{ const v=localStorage.getItem(k); return v==null?def:JSON.parse(v); }catch{ return def; } },
  set(k, v){ localStorage.setItem(k, JSON.stringify(v)); },
  remove: (k) => localStorage.removeItem(k),
};

if (!window.__store__) window.__store__ = { KEYS, ...store };
