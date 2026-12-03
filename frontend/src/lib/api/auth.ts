'use client';

// Sign-in, first Admin setup, self-registration and password recovery.
import apiClient from './client';

export const authApi = {
  login: (email: string, password: string) =>
    apiClient.post('/auth/login', { email, password }),
  me: () => apiClient.get('/auth/me'),
  bootstrapStatus: () => apiClient.get('/auth/bootstrap-status'),
  bootstrap: (data: { email: string; display_name: string; password: string; setup_token: string }) =>
    apiClient.post('/auth/bootstrap', data),
  publicConfig: () => apiClient.get('/auth/public-config'),
  register: (data: { email: string; display_name: string; password: string }) =>
    apiClient.post('/auth/register', data),
  verifyEmail: (token: string) => apiClient.post('/auth/verify-email', { token }),
  forgotPassword: (email: string) => apiClient.post('/auth/forgot-password', { email }),
  recoveryEmailCode: (email: string) => apiClient.post('/auth/recovery/email-code', { email }),
  recoveryEmailReset: (email: string, code: string, new_password: string) => apiClient.post('/auth/recovery/email-code/reset', { email, code, new_password }),
  recoveryAdmins: (key: string) => apiClient.post('/auth/recovery/admins', { key }),
  recoveryReset: (key: string, user_id: string, new_password: string) => apiClient.post('/auth/recovery/reset', { key, user_id, new_password }),
  requestPasswordReset: (email: string, reason: string, fullName: string, unit: string) =>
    apiClient.post('/auth/password-reset-requests', { email, reason, full_name: fullName, unit }),
  resetPassword: (token: string, new_password: string) =>
    apiClient.post('/auth/reset-password', { token, new_password }),
  changePassword: (current_password: string, new_password: string) =>
    apiClient.post('/auth/change-password', { current_password, new_password }),
};
