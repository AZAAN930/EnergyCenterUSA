const isLocalhost = ['localhost', '127.0.0.1'].includes(window.location.hostname);

export const API_BASE_URL = isLocalhost
  ? 'http://localhost:5080/api'
  : 'https://qa.ecusabackend.scalecarepros.com/api';
