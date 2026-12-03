'use client';

// Dashboard, work queue, operational and AI-quality analytics, and QA inspections.
import apiClient from './client';

export const dashboardApi = {
  getSummary: () => apiClient.get('/dashboard/summary'),
  getWorkQueue: () => apiClient.get('/dashboard/work-queue'),
  getPosition: (id: string) => apiClient.get(`/dashboard/position/${id}`),
};

// F2.03 — operational analytics (pilot report).
export const analyticsApi = {
  operations: (params: { date_from?: string; date_to?: string; position_id?: string; department_id?: string }) =>
    apiClient.get('/analytics/operations', { params }),
  // P3-2 — AI quality trends (aggregates only; never broken down by recruiter).
  qualityTrends: (params: { date_from?: string; date_to?: string; grain?: string; position_id?: string; department_id?: string; job_family_id?: string }) =>
    apiClient.get('/analytics/quality/trends', { params }),
  qualityBreakdown: (params: { dimension: string; date_from?: string; date_to?: string; position_id?: string; department_id?: string; job_family_id?: string }) =>
    apiClient.get('/analytics/quality/breakdown', { params }),
  qualityMarkers: (params: { date_from?: string; date_to?: string }) =>
    apiClient.get('/analytics/quality/markers', { params }),
  createQualityMarker: (data: { occurred_on: string; title: string; note?: string }) =>
    apiClient.post('/analytics/quality/markers', data),
  exportGoldenSet: (params: { date_from?: string; date_to?: string; format?: 'json' | 'csv'; position_id?: string; department_id?: string; job_family_id?: string }) =>
    apiClient.get('/analytics/quality/golden-set/export', { params, responseType: 'blob' }),
  evidenceCalibration: (params: { date_from?: string; date_to?: string; position_id?: string; department_id?: string; job_family_id?: string }) =>
    apiClient.get('/analytics/quality/evidence-calibration', { params }),
};

export const qualityApi = {
  list: (params: { position_id?: string; status?: string; offset?: number }) => apiClient.get('/quality/inspections', { params }),
  sample: (positionId: string) => apiClient.post(`/quality/positions/${positionId}/sample`),
  detail: (id: string) => apiClient.get(`/quality/inspections/${id}`),
  source: (id: string) => apiClient.get(`/quality/inspections/${id}/source`, { responseType: 'blob' }),
  text: (id: string) => apiClient.get(`/quality/inspections/${id}/text`),
  feedback: (id: string) => apiClient.get(`/quality/inspections/${id}/feedback`),
  claim: (id: string, revision: number) => apiClient.post(`/quality/inspections/${id}/claim`, { expected_revision: revision }),
  submit: (id: string, data: unknown) => apiClient.post(`/quality/inspections/${id}/submit`, data),
};
