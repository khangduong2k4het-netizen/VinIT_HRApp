'use client';

// Candidate emails and the Talent Pool.
import apiClient from './client';

// F3.05 candidate emails: HR reviews every letter; "send" only records it until SMTP mode is on.
export type EmailTemplateCode = 'ACK_RECEIVED' | 'REQUEST_INFO' | 'INTERVIEW_INVITE' | 'REJECTION' | 'POOL_INVITE';

export const candidateEmailsApi = {
  templates: () => apiClient.get('/candidate-emails/templates'),
  updateTemplate: (code: EmailTemplateCode, data: { subject_template: string; body_template: string }) =>
    apiClient.put(`/candidate-emails/templates/${code}`, data),
  forApplication: (applicationId: string) => apiClient.get(`/candidate-emails/applications/${applicationId}`),
  compose: (applicationId: string, templateCode: EmailTemplateCode, scanId?: string) =>
    apiClient.post(`/candidate-emails/applications/${applicationId}/compose`, { template_code: templateCode, ...(scanId ? { scan_id: scanId } : {}) }),
  create: (applicationId: string, data: {
    template_code: EmailTemplateCode | null; trigger_source: 'MANUAL' | 'STATUS_CHANGE';
    to_address: string; subject: string; body: string; send: boolean; confirmed?: boolean; scan_id?: string;
  }) => apiClient.post(`/candidate-emails/applications/${applicationId}/emails`, data),
  updateDraft: (emailId: string, data: { to_address: string; subject: string; body: string }) =>
    apiClient.put(`/candidate-emails/emails/${emailId}`, data),
  sendDraft: (emailId: string, confirmed = false) => apiClient.post(`/candidate-emails/emails/${emailId}/send`, { confirmed }),
  retryFailed: (emailId: string, confirmed = false) => apiClient.post(`/candidate-emails/emails/${emailId}/retry`, { confirmed }),
  cancelDraft: (emailId: string) => apiClient.post(`/candidate-emails/emails/${emailId}/cancel`),
};

// P3-1 Talent Pool: marking (phase 1) and scanning against a new position (phase 2). No CV content or contact data.
export const talentPoolApi = {
  state: (applicationId: string) => apiClient.get(`/talent-pool/applications/${applicationId}`),
  mark: (applicationId: string, reasonCode: string) =>
    apiClient.post(`/talent-pool/applications/${applicationId}/mark`, { reason_code: reasonCode }),
  unmark: (applicationId: string) => apiClient.delete(`/talent-pool/applications/${applicationId}/mark`),
  withdrawConsent: (applicationId: string, reference?: string) =>
    apiClient.post(`/talent-pool/applications/${applicationId}/withdraw-consent`, { reference: reference || null }),
  marks: (params?: { limit?: number; offset?: number }) => apiClient.get('/talent-pool/marks', { params }),
  scan: (positionId: string) => apiClient.post(`/talent-pool/positions/${positionId}/scan`),
  scans: (positionId: string) => apiClient.get(`/talent-pool/positions/${positionId}/scans`),
  scanDetail: (scanId: string) => apiClient.get(`/talent-pool/scans/${scanId}`),
  decide: (scanId: string, applicationId: string, decision: 'CONTACT' | 'SKIP' | 'LATER') =>
    apiClient.post(`/talent-pool/scans/${scanId}/results/${applicationId}/decision`, { decision }),
  revealContact: (scanId: string, applicationId: string) =>
    apiClient.post(`/talent-pool/scans/${scanId}/results/${applicationId}/contact`),
};
