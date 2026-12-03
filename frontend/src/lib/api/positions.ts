'use client';

// Positions, their JD versions and owner, and departments.
import apiClient from './client';

export const positionsApi = {
  list: (status?: string, q?: string) =>
    apiClient.get('/positions', { params: { status, q: q || undefined } }),
  listAll: async () => {
    const all: any[] = [];
    for (let page = 1; ; page += 1) {
      const response = await apiClient.get('/positions', { params: { page, page_size: 100 } });
      all.push(...response.data);
      if (response.data.length < 100) return all;
    }
  },
  create: (data: any) => apiClient.post('/positions', data),
  // P3-3: show or hide the position on the public /apply portal.
  setPublicApply: (positionId: string, enabled: boolean) => apiClient.put(`/positions/${positionId}/public-apply`, { enabled }),
  // Fetch a public job-posting page and get back a JD draft (nothing is saved).
  importJd: (url: string) => apiClient.post('/positions/jd-import', { url }, { timeout: 90000 }),
  getById: (id: string) => apiClient.get(`/positions/${id}`),
  getWorkspace: (id: string) => apiClient.get(`/positions/${id}/workspace`),
  update: (id: string, data: any) => apiClient.patch(`/positions/${id}`, data),
  getStatusEvents: (id: string) => apiClient.get(`/positions/${id}/status-events`),
  getJdVersions: (id: string) => apiClient.get(`/positions/${id}/jd-versions`),
  getJdVersion: (id: string, jdVersionId: string) => apiClient.get(`/positions/${id}/jd-versions/${jdVersionId}`),
  createJdVersion: (id: string, data: { content_text: string; language_code: string; expected_jd_version_id: string; note_to_owner?: string }) => apiClient.post(`/positions/${id}/jd-versions`, data),
  // HR Lead / Admin hand the position to another recruiter.
  changeOwner: (id: string, ownerUserId: string, keepPrevious = false) =>
    apiClient.put(`/positions/${id}/owner`, { owner_user_id: ownerUserId, keep_previous: keepPrevious }),
  // JD flag: HR Lead asks the owner to change the JD / takes the flag off; the owner marks an edit as seen.
  requestJdChange: (id: string, message: string) => apiClient.post(`/positions/${id}/jd-flag/request`, { message }),
  acknowledgeJdFlag: (id: string) => apiClient.post(`/positions/${id}/jd-flag/acknowledge`),
  clearJdFlag: (id: string) => apiClient.delete(`/positions/${id}/jd-flag`),
};

export const departmentsApi = {
  list: (includeInactive = false) => apiClient.get('/departments', { params: { include_inactive: includeInactive } }),
  create: (data: { name: string; code_format: string; is_active: boolean }) => apiClient.post('/departments', data),
  update: (id: string, data: { name?: string; code_format?: string; is_active?: boolean }) => apiClient.patch(`/departments/${id}`, data),
  delete: (id: string) => apiClient.delete(`/departments/${id}`),
};
