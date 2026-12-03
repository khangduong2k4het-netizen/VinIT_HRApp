'use client';

// Accounts, AI configuration, worker health, user lookup and the audit trail.
import apiClient from './client';

export const adminApi = {
  listUsers: (params: { search?: string; role?: string; account_status?: string; page?: number }) =>
    apiClient.get('/admin/users', { params }),
  createUser: (data: { email: string; display_name: string; password: string; roles: string[] }) =>
    apiClient.post('/admin/users', data),
  updateUser: (id: string, data: { display_name: string; account_status: string; roles: string[] }) =>
    apiClient.patch(`/admin/users/${id}`, data),
  accountsSummary: () => apiClient.get('/admin/users/summary'),
  listResetRequests: (status = 'PENDING') => apiClient.get('/admin/reset-requests', { params: { status } }),
  approveResetRequest: (id: string) => apiClient.post(`/admin/reset-requests/${id}/approve`),
  rejectResetRequest: (id: string, note: string) => apiClient.post(`/admin/reset-requests/${id}/reject`, { note }),
  resolveResetRequest: (id: string, outcome: 'HANDLED' | 'DISMISSED') => apiClient.post(`/admin/reset-requests/${id}/resolve`, { outcome }),
  resetUserPassword: (id: string, new_password: string) =>
    apiClient.post(`/admin/users/${id}/reset-password`, { new_password }),
  listAiConfigs: () => apiClient.get('/admin/ai/config'),
  testAiConnection: (data: any) => apiClient.post('/admin/ai/test-connection', data),
  createAiConfig: (data: any) => apiClient.post('/admin/ai/config', data),
  enableAiConfig: (id: string) => apiClient.post(`/admin/ai/config/${id}/enable`),
  getActiveAiConfig: () => apiClient.get('/admin/ai/active-config'),
  getWorkerHealth: () => apiClient.get('/admin/worker/health'),
  getAiOptions: () => apiClient.get('/admin/ai/options'),
};

export const usersApi = {
  list: (params?: { search?: string; position_id?: string; role?: 'HIRING_MANAGER' | 'HR_RECRUITER' }) =>
    apiClient.get('/users', { params }),
};

// F1.10 / S-20 — audit trail (Admin only; metadata is never returned).
export const auditApi = {
  list: (params: { action_type?: string; actor_user_id?: string; position_id?: string; date_from?: string; date_to?: string; page?: number; page_size?: number }) =>
    apiClient.get('/admin/audit/events', { params }),
  verify: () => apiClient.get('/admin/audit/verify'),
};
