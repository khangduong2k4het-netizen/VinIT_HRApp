"""Response models for endpoints that used to return plain dicts (plan §5.5).

They document the shape in OpenAPI so the frontend types can be generated from it. Every model allows
extra keys: a field the endpoint returns but this file does not list is passed through, never dropped.
"""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Open(BaseModel):
    model_config = ConfigDict(extra="allow", from_attributes=True)


class StatusMessage(Open):
    status: str


# ---------------------------------------------------------------- positions


class JDImportDraft(Open):
    source_url: str
    final_url: str
    extraction: str
    ai_used: bool
    title: str
    level: str
    level_basis: str
    jd_content: str
    language_code: str
    posting_content: str
    metadata: dict[str, Any]
    notes: list[str]


class JDVersion(Open):
    jd_version_id: UUID
    position_id: UUID
    version_number: int
    content_text: str
    language_code: Optional[str] = None
    created_by: Optional[UUID] = None
    created_at: datetime


class JDVersionCreated(JDVersion):
    jd_flag: Optional[str] = None


class OwnerChanged(Open):
    previous_owner_user_id: Optional[str] = None
    owner_user_id: str


class JDFlagState(Open):
    jd_flag: Optional[str] = None


class WorkflowStep(Open):
    code: str
    status: str


class Workflow(Open):
    current_step: Optional[str] = None
    steps: list[WorkflowStep]
    next_action: Optional[dict[str, Any]] = None


class ActiveOperation(Open):
    operation_id: str
    status: Optional[str] = None
    stage: Optional[str] = None


class WorkspacePosition(Open):
    position_id: str
    position_code: Optional[str] = None
    title: Optional[str] = None
    status: Optional[str] = None
    department_name: Optional[str] = None


class WorkspaceJD(Open):
    latest_version_id: Optional[str] = None
    version_number: Optional[int] = None


class WorkspaceCriteria(Open):
    current_version_id: Optional[str] = None
    current_status: Optional[str] = None
    version_number: Optional[int] = None
    approved_for_latest_jd: bool
    is_stale_for_latest_jd: bool


class WorkspaceViewer(Open):
    is_hr: bool
    is_hm: bool
    position_roles: list[str]
    system_roles: list[str]


class PositionWorkspace(Open):
    position: WorkspacePosition
    jd: WorkspaceJD
    criteria: WorkspaceCriteria
    counts: dict[str, int]
    active_operation: Optional[ActiveOperation] = None
    workflow: Workflow
    viewer: WorkspaceViewer


# ---------------------------------------------------------------- applications


class ApplicationStatusEvent(Open):
    event_id: UUID
    previous_status: Optional[str] = None
    new_status: str
    reason: Optional[str] = None
    note: Optional[str] = None
    changed_at: datetime
    changed_by_name: Optional[str] = None


class ReasonCode(Open):
    code: str
    label: str


class OverrideCheck(Open):
    is_override: bool
    direction: Optional[str] = None
    ai_matching_status: Optional[str] = None
    ai_matching_score: Optional[float] = None
    ai_evidence_coverage: Optional[float] = None
    reason_codes: list[ReasonCode]


class CVAccess(Open):
    """``file_url`` with local storage, ``signed_url`` with Supabase; only one is present."""

    filename: Optional[str] = None
    source: str
    file_url: Optional[str] = None
    signed_url: Optional[str] = None


# ---------------------------------------------------------------- criteria


class CriteriaApprovalEvent(Open):
    event_id: UUID
    reviewed_by: Optional[UUID] = None
    reviewer_role: Optional[str] = None
    decision: str
    comment: Optional[str] = None
    decided_at: datetime
    reviewer_name: Optional[str] = None


class TemplateMatch(Open):
    template_version_id: UUID
    version_number: int
    mandatory_weight_total: Optional[float] = None
    nice_to_have_weight_total: Optional[float] = None
    published_at: Optional[datetime] = None
    template_id: UUID
    title: str
    level_band: Optional[str] = None
    job_family_id: UUID
    job_family_name: str
    must_have_count: int
    nice_to_have_count: int
    family_match: bool
    level_match: bool


# ---------------------------------------------------------------- dashboard


class Dashboard(Open):
    open_positions: int
    total_applications: int
    applications_by_status: dict[str, int]
    applications_processing: int
    files_needing_hr_review: int
    files_needing_review: int
    files_needing_review_rate: Optional[float] = None
    duplicate_alerts: int
    assessments_completed: int
    matching_status_counts: dict[str, int]
    average_coverage: Optional[float] = None
    coverage_sample_size: int
    coverage_under_threshold: int
    hr_override_rate: Optional[float] = None
    average_processing_time_seconds: Optional[float] = None


class WorkQueueSummary(Open):
    positions_needing_attention: int
    files_needing_review: int
    applications_needing_verification: int
    duplicate_alerts: int
    criteria_pending_action: int
    shares_without_feedback: int


class WorkQueueItem(Open):
    item_id: str
    type: str
    priority: str
    count: int
    target: dict[str, Any]
    position_id: Optional[str] = None
    position_title: Optional[str] = None


class WorkQueue(Open):
    generated_at: str
    summary: WorkQueueSummary
    items: list[WorkQueueItem]
