const isLocalhost = ['localhost', '127.0.0.1'].includes(window.location.hostname);
const configuredApiBaseUrl = window.__PULSE_ENV__?.API_BASE_URL?.trim().replace(/\/$/, '');

export const API_BASE_URL = configuredApiBaseUrl || (isLocalhost
  ? 'http://localhost:5080/api'
  : 'https://ecusabackend.scalecarepros.com/api');
