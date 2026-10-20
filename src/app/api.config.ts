const hostname = window.location.hostname.toLowerCase();
const isLocalhost = ['localhost', '127.0.0.1'].includes(hostname);
const isQaHost = hostname === 'qa.ecusa.scalecarepros.com'
  || hostname === 'controlhubqa.scalecarepros.com';
const configuredApiBaseUrl = window.__PULSE_ENV__?.API_BASE_URL?.trim().replace(/\/$/, '');

export const API_BASE_URL = configuredApiBaseUrl || (isLocalhost
  ? 'http://localhost:5080/api'
  : isQaHost
    ? 'https://qa.ecusabackend.scalecarepros.com/api'
    : 'https://ecusabackend.scalecarepros.com/api');
