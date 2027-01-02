import axios from 'axios';
import { createSession } from './session';

// Bütün istekler sürümlü adrese gider. Sayfalar yolu /api/v1 olmadan yazar.
export const API_BASE = (import.meta.env.VITE_API_BASE_URL?.trim() ||
  (import.meta.env.DEV ? 'http://localhost:8000' : '')).replace(/\/+$/, '') + '/api/v1';

// Önceki sürümün kalıcı depoda bıraktığı anahtar.
localStorage.removeItem('access_token');
localStorage.removeItem('user_role');

export const session = createSession({
  store: localStorage,
  locks: navigator.locks,
  async refresh() {
    // keepalive: sayfa bu sırada yenilenirse tarayıcı yanıtı yine alır, yeni çerez kaybolmaz.
    const response = await fetch(API_BASE + '/auth/refresh', {
      method: 'POST', credentials: 'include', keepalive: true, signal: AbortSignal.timeout(10000) });
    if (response.status === 401) return null;
    if (!response.ok) throw new Error('Oturum yenilenemedi.');
    return (await response.json()).access_token;
  },
  async signOut(token) {
    const response = await fetch(API_BASE + '/auth/logout', {
      method: 'POST', credentials: 'include', headers: { Authorization: 'Bearer ' + token }, signal: AbortSignal.timeout(10000) });
    if (!response.ok && response.status !== 401) throw new Error('Oturum kapatılamadı.');
  },
});
window.addEventListener('storage', session.sync);

const api = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

api.interceptors.request.use(config => {
  const { token } = session.state();
  if (token) config.headers.Authorization = 'Bearer ' + token;
  return config;
});

// Süresi dolan veya reddedilen anahtar bir kez yenilenir ve istek bir kez tekrarlanır.
api.interceptors.response.use(response => response, async error => {
  const { config, response } = error;
  // Dosya istenen adreste hata açıklaması da dosya gibi gelir.
  if (response?.data instanceof Blob) response.data = await response.data.text().then(JSON.parse).catch(() => null);
  const used = config?.headers?.Authorization?.slice('Bearer '.length);
  if (response?.status !== 401 || !used || config.repeated) throw error;
  const token = await session.recover(used).catch(() => null);
  if (!token) throw error;
  return api({ ...config, repeated: true });
});

// Yanıtı kendisi yorumlayan istekler için fetch. Oturum kuralı aynıdır.
export async function authFetch(url, options = {}) {
  const send = token => fetch(url, {
    ...options,
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token, ...options.headers },
  });
  const { token } = session.state();
  const response = await send(token);
  const next = response.status === 401 && await session.recover(token).catch(() => null);
  return next ? send(next) : response;
}

export default api;
