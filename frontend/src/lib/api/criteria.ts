'use client';

// Criteria (rubric) versions of a position and the rubric template library.
import apiClient from './client';
import type { TemplateItemInput } from '@/types';

export const criteriaApi = {
  listVersions: (positionId: string) =>
    apiClient.get(`/criteria/position/${positionId}/versions`),
  getById: (id: string) => apiClient.get(`/criteria/${id}`),
  generateDraft: (positionId: string) =>
    apiClient.post(`/criteria/generate/${positionId}`),
  approve: (id: string, action: 'APPROVE' | 'DIRECT_APPROVE' | 'REJECT' | 'REQUEST_CHANGES', comment?: string, acceptResponsibility?: boolean) =>
    apiClient.post(`/criteria/${id}/approve`, { action, comment, accept_responsibility: !!acceptResponsibility }),
  getApprovalEvents: (id: string) => apiClient.get(`/criteria/${id}/approval-events`),
  createItem: (versionId: string, data: { name: string; description: string; category: 'MUST_HAVE' | 'NICE_TO_HAVE'; weight_in_group: number; expected_evidence_keywords: string[]; requirement_spec?: import('@/types').RequirementSpec | null }) =>
    apiClient.post(`/criteria/${versionId}/items`, data),
  updateItem: (versionId: string, itemId: string, data: { name: string; description: string; category: 'MUST_HAVE' | 'NICE_TO_HAVE'; weight_in_group: number; expected_evidence_keywords: string[]; requirement_spec?: import('@/types').RequirementSpec | null }) =>
    apiClient.patch(`/criteria/${versionId}/items/${itemId}`, data),
  deleteItem: (versionId: string, itemId: string) =>
    apiClient.delete(`/criteria/${versionId}/items/${itemId}`),
  updateItemWeights: (versionId: string, items: { criterion_id: string; weight_in_group: number }[]) =>
    apiClient.patch(`/criteria/${versionId}/items/weights`, { items }),
  updateWeights: (versionId: string, mandatory: number, nice: number) =>
    apiClient.patch(`/criteria/${versionId}/weights`, { mandatory_weight_total: mandatory, nice_to_have_weight_total: nice }),
  getApproved: (positionId: string) =>
    apiClient.get(`/criteria/position/${positionId}/approved`),
  // F1.02: copy an approved/rejected rubric into a new HR draft.
  createNewVersion: (versionId: string) =>
    apiClient.post(`/criteria/${versionId}/new-version`),
  // F2.01: apply a published rubric template as a criteria draft.
  getTemplateMatches: (positionId: string) =>
    apiClient.get(`/criteria/position/${positionId}/template-matches`),
  applyTemplate: (positionId: string, templateVersionId: string) =>
    apiClient.post(`/criteria/position/${positionId}/apply-template`, { template_version_id: templateVersionId }),
};

// F2.01 — Rubric library
export const rubricApi = {
  listFamilies: (includeInactive = false) =>
    apiClient.get('/rubric-library/families', { params: { include_inactive: includeInactive || undefined } }),
  createFamily: (data: { code: string; name: string; description?: string | null; display_order?: number }) =>
    apiClient.post('/rubric-library/families', data),
  updateFamily: (id: string, data: { name?: string; description?: string | null; status?: 'ACTIVE' | 'INACTIVE'; display_order?: number }) =>
    apiClient.patch(`/rubric-library/families/${id}`, data),
  listTemplates: (params: { job_family_id?: string; level_band?: string; status?: 'PUBLISHED' | 'DRAFT_ONLY' | 'ALL'; q?: string }) =>
    apiClient.get('/rubric-library/templates', { params }),
  createTemplate: (data: { job_family_id: string; title: string; level_band?: string | null; change_note?: string | null }) =>
    apiClient.post('/rubric-library/templates', data),
  // Save a position's APPROVED criteria as a template draft: a new template, or the next draft of `template_id`.
  createFromCriteria: (data: { criteria_version_id: string; template_id?: string | null; job_family_id?: string | null;
                               title?: string | null; level_band?: string | null; change_note?: string | null }) =>
    apiClient.post('/rubric-library/templates/from-criteria', data),
  getTemplate: (id: string) => apiClient.get(`/rubric-library/templates/${id}`),
  createVersion: (templateId: string, data: { source_version_id?: string; change_note?: string | null }) =>
    apiClient.post(`/rubric-library/templates/${templateId}/versions`, data),
  getVersion: (id: string) => apiClient.get(`/rubric-library/template-versions/${id}`),
  updateVersion: (id: string, data: { mandatory_weight_total?: number; nice_to_have_weight_total?: number; change_note?: string | null;
                                      jd_template?: string | null }) =>
    apiClient.patch(`/rubric-library/template-versions/${id}`, data),
  addItem: (versionId: string, data: TemplateItemInput) =>
    apiClient.post(`/rubric-library/template-versions/${versionId}/items`, data),
  updateItem: (itemId: string, data: Partial<TemplateItemInput>) =>
    apiClient.patch(`/rubric-library/template-items/${itemId}`, data),
  deleteItem: (itemId: string) => apiClient.delete(`/rubric-library/template-items/${itemId}`),
  publish: (versionId: string, comment?: string) =>
    apiClient.post(`/rubric-library/template-versions/${versionId}/publish`, { comment: comment || null }),
  archive: (versionId: string, comment?: string) =>
    apiClient.post(`/rubric-library/template-versions/${versionId}/archive`, { comment: comment || null }),
};
