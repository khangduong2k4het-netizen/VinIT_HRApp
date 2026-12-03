'use client';

/** The axios instance every API module uses: same-origin /v1, bearer token, localized errors, 401 sign-out. */
import axios, { AxiosInstance } from 'axios';
import { localizeServerMessage } from '@/i18n/serverMessages';
import { clearNavMemory } from '../navMemory';

// The browser always uses the same origin. Next.js proxies /v1 to the backend,
// which also works when the UI is viewed through a remote preview host.
const apiClient: AxiosInstance = axios.create({
  baseURL: '/v1',
  headers: {
    'Content-Type': 'application/json',
  },
});

// Add request interceptor to attach auth token
apiClient.interceptors.request.use((config) => {
  if (typeof window !== 'undefined') {
    const token = localStorage.getItem('hra_access_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

// Add response interceptor to handle 401
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const detail = error.response?.data?.detail;
    if (detail && typeof detail === 'object' && !Array.isArray(detail) && typeof detail.message === 'string') {
      // Structured errors (e.g. 409 interview conflicts) keep their payload; only the message is localized.
      detail.message = localizeServerMessage(detail.message);
    } else if (detail) {
      error.response.data.detail = localizeServerMessage(detail);
    }
    if (error.response?.status === 401 && typeof window !== 'undefined' && !error.config?.url?.includes('/auth/login') && !error.config?.url?.includes('/auth/recovery')) {
      localStorage.removeItem('hra_access_token');
      clearNavMemory();
      window.location.href = '/';
    }
    return Promise.reject(error);
  }
);

export default apiClient;
