// static/js/services/api.js
import { store, KEYS } from '../core/store.js';

export class ApiError extends Error {
  constructor(message, status, url) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.url = url;
  }
}

export const apiClient = {
  async request(endpoint, options = {}) {
    const url = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
    const headers = { 'Content-Type': 'application/json', ...options.headers };
    const config = { ...options, headers };

    try {
      const response = await fetch(url, config);
      if (response.ok) {
        if (response.status === 204) return null;
        try { return await response.json(); } catch { return null; }
      }
      throw new ApiError(`Request failed: ${response.status} ${response.statusText}`, response.status, url);
    } catch (error) {
      console.warn(`[ApiClient] Network error on ${url}:`, error);
      store.set(KEYS.GATEWAY_ONLINE, false);
      throw error;
    }
  },
  get(endpoint) { return this.request(endpoint, { method: 'GET' }); },
  post(endpoint, body) { return this.request(endpoint, { method: 'POST', body: JSON.stringify(body) }); }
};

export const api = {
  getShelfConfig: () => apiClient.get('/api/shelf/config'),
  postLED: (body) => apiClient.post('/api/led', body),
  clearLED: () => apiClient.post('/api/led/clear', {}),
  getShelfState: () => apiClient.get('/api/shelf/state'),
  completeLot: (lot_no) => apiClient.post('/command/complete', { lot_no }),
  cancelLot: (lot_no) => apiClient.post('/clearCommand', { lot_no }),
  updateSoftware: () => apiClient.post('/api/system/update', {}),
  // Add other endpoints as needed...
};

// bridge
if (!window.__api__) window.__api__ = api;
