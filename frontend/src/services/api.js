import axios from 'axios';

// Bütün istekler sürümlü adrese gider. Sayfalar yolu /api/v1 olmadan yazar.
export const API_BASE = (import.meta.env.VITE_API_BASE_URL?.trim() ||
  (import.meta.env.DEV ? 'http://localhost:8000' : '')).replace(/\/+$/, '') + '/api/v1';

const api = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request Interceptor: Her istekte localStorage'dan token'ı alıp Header'a ekler
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

// Response Interceptor: Token geçersizse veya süresi dolduysa (401) kullanıcıyı düşürür
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const current = localStorage.getItem('access_token');
    if (error.response?.status === 401 && current &&
        error.config?.headers?.Authorization === `Bearer ${current}`) {
      localStorage.removeItem('access_token');
      localStorage.removeItem('user_role');
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

export default api;