'use client';

// Shortlists shared with Hiring Managers, scorecards and candidate comparison/export.
import apiClient from './client';
import type { ScorecardUpdateInput } from '@/types';

export const shortlistApi = {
  create: (data: any) => apiClient.post('/shortlist/share', data),
  getSharedWithMe: () => apiClient.get('/shortlist/shared-with-me'),
  getDetail: (id: string) => apiClient.get(`/shortlist/${id}`),
  getPotentialRecipients: (positionId: string) =>
    apiClient.get(`/shortlist/potential-recipients/${positionId}`),
  getShortlistedApps: (positionId: string) =>
    apiClient.get(`/shortlist/shortlisted-applications/${positionId}`),
  addFeedback: (id: string, content: string, applicationId?: string) =>
    apiClient.post(`/shortlist/${id}/feedback`, { content, application_id: applicationId }),
  revoke: (id: string) => apiClient.post(`/shortlist/${id}/revoke`),
};

// F2.02 — Structured scorecards
export const scorecardApi = {
  mine: (status?: 'NOT_STARTED' | 'IN_PROGRESS' | 'SUBMITTED' | 'OVERDUE' | 'OPEN') =>
    apiClient.get('/shortlist/my-scorecards', { params: { status } }),
  get: (id: string) => apiClient.get(`/shortlist/scorecards/${id}`),
  save: (id: string, data: ScorecardUpdateInput) => apiClient.patch(`/shortlist/scorecards/${id}`, data),
  submit: (id: string) => apiClient.post(`/shortlist/scorecards/${id}/submit`),
  reopen: (id: string, reason: string) => apiClient.post(`/shortlist/scorecards/${id}/reopen`, { reason }),
  summary: (shareId: string) => apiClient.get(`/shortlist/${shareId}/scorecard-summary`),
};

// F2.09: side-by-side comparison and custom export (never contains email/phone).
export const candidateReportsApi = {
  compare: (positionId: string, applicationIds: string[]) =>
    apiClient.get(`/candidate-reports/positions/${positionId}/comparison`, {
      params: { application_ids: applicationIds },
      paramsSerializer: { indexes: null },
    }),
  export: (positionId: string, data: {
    format: 'xlsx' | 'pdf'; columns: string[]; application_ids?: string[]; language: 'vi' | 'en';
  }) => apiClient.post(`/candidate-reports/positions/${positionId}/export`, data, { responseType: 'blob' }),
};
