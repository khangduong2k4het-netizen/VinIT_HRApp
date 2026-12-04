'use client';

// Applications (CVs), their processing, assessments, evidence sign-offs and cross-position duplicates.
import apiClient from './client';

export const applicationsApi = {
  uploadBatch: (positionId: string, files: File[], onProgress?: (percent: number) => void) => {
    const formData = new FormData();
    files.forEach((file) => formData.append('files', file));
    return apiClient.post(`/applications/upload-batch/${positionId}`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: (progressEvent) => {
        if (onProgress && progressEvent.total) {
          onProgress(Math.round((progressEvent.loaded * 100) / progressEvent.total));
        }
      },
    });
  },
  list: (positionId: string, params?: any) =>
    apiClient.get('/applications', { params: { position_id: positionId, ...params } }),
  listAll: async (positionId: string) => {
    const all: any[] = [];
    const pageSize = 100;
    for (let page = 1; ; page += 1) {
      const response = await apiClient.get('/applications', {
        params: { position_id: positionId, page, page_size: pageSize },
      });
      all.push(...response.data);
      if (response.data.length < pageSize) return all;
    }
  },
  getById: (id: string) => apiClient.get(`/applications/${id}`),
  getProfile: (id: string) => apiClient.get(`/applications/${id}/profile`),
  updateProfile: (id: string, data: any) => apiClient.put(`/applications/${id}/profile`, data),
  getPrivateNotes: (id: string) => apiClient.get(`/applications/${id}/private-notes`),
  addPrivateNote: (id: string, content: string) => apiClient.post(`/applications/${id}/private-notes`, { content }),
  getStatusEvents: (id: string) => apiClient.get(`/applications/${id}/status-events`),
  reprocess: (id: string) => apiClient.post(`/applications/${id}/reprocess`),
  updateStatus: (id: string, newStatus: string, reason?: string, note?: string, overrideReasonCode?: string) =>
    apiClient.patch(`/applications/${id}/status`, { new_status: newStatus, reason, note, override_reason_code: overrideReasonCode }),
  // F2.03: does this decision contradict the AI conclusion (and so need a reason)?
  checkOverride: (id: string, newStatus: string) =>
    apiClient.get(`/applications/${id}/override-check`, { params: { new_status: newStatus } }),
  getCvUrl: (id: string) => apiClient.get(`/applications/${id}/cv-download-url`),
  getCvBlob: (id: string) => apiClient.get(`/applications/${id}/cv-file`, { responseType: 'blob' }),
};

export const operationsApi = {
  getStatus: (id: string) => apiClient.get(`/operations/${id}`),
  getActiveForPosition: (id: string) => apiClient.get(`/operations/position/${id}/active`),
};

export const assessmentsApi = {
  runForPosition: (positionId: string) =>
    apiClient.post(`/assessments/run/${positionId}`),
  getById: (id: string) => apiClient.get(`/assessments/${id}`),
  generateRanking: (positionId: string) =>
    apiClient.post(`/assessments/ranking/generate/${positionId}`),
  getLatestRanking: (positionId: string) =>
    apiClient.get(`/assessments/ranking/latest/${positionId}`),
};

// Closed-loop HR evidence verification (CONFIRMED / DISPUTED per criterion result).
export const evidenceSignoffsApi = {
  forApplication: (applicationId: string) =>
    apiClient.get(`/assessments/applications/${applicationId}/signoffs`),
  signoff: (resultId: string, data: { verdict: 'CONFIRMED' | 'DISPUTED'; reason_code?: string; note?: string }) =>
    apiClient.post(`/assessments/results/${resultId}/signoff`, data),
};

export const crossDuplicatesApi = {
  list: (id: string) => apiClient.get(`/cross-duplicates/applications/${id}`),
  scan: (id: string) => apiClient.post(`/cross-duplicates/applications/${id}/scan`),
  review: (id: string, decision: 'CONFIRMED' | 'DISMISSED') => apiClient.post(`/cross-duplicates/signals/${id}/review`, { decision }),
};
