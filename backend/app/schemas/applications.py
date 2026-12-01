from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .common import BaseSchema, TimestampMixin


class ApplicationStatus(str, Enum):
    NEW = "NEW"
    IN_REVIEW = "IN_REVIEW"
    SHORTLIST = "SHORTLIST"
    REJECTED_SCREENING = "REJECTED_SCREENING"
    INTERVIEW = "INTERVIEW"
    REJECTED_INTERVIEW = "REJECTED_INTERVIEW"
    OFFERED = "OFFERED"
    ACCEPTED = "ACCEPTED"


class FileProcessingStatus(str, Enum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    NEEDS_HR_REVIEW = "NEEDS_HR_REVIEW"
    ERROR_UNSUPPORTED = "ERROR_UNSUPPORTED"


class MatchingStatus(str, Enum):
    NOT_ASSESSED = "NOT_ASSESSED"
    NEEDS_HR_VERIFICATION = "NEEDS_HR_VERIFICATION"
    POSSIBLE_MISMATCH = "POSSIBLE_MISMATCH"
    MEETS_MANDATORY = "MEETS_MANDATORY"
    #: Không trích xuất được chữ từ CV. Không phải "ứng viên thiếu bằng chứng",
    #: và không phải việc HR phải đọc — chỉ cần một bản CV khác.
    CV_UNREADABLE = "CV_UNREADABLE"


class CVUploadItem(BaseSchema):
    filename: str
    content_type: str
    size_bytes: int


class CVBatchCreate(BaseSchema):
    position_id: UUID
    files: list[CVUploadItem]


class CVBatch(BaseSchema, TimestampMixin):
    batch_id: UUID
    position_id: UUID
    uploaded_by: UUID
    status: str  # pending, processing, completed, partially_completed, failed
    total_files: int
    total_size_bytes: int
    processed_files: int = 0
    failed_files: int = 0


class ApplicationIdentity(BaseSchema):
    display_name: str | None = None
    email: str | None = None
    phone: str | None = None


class ApplicationBase(BaseSchema):
    position_id: UUID


class Application(ApplicationBase, TimestampMixin):
    application_id: UUID
    source_code: str = "DIRECT_UPLOAD"
    application_status: ApplicationStatus
    identity: ApplicationIdentity | None = None
    # Ai đang giữ hồ sơ. NULL = chưa ai nhận; tên chỉ để hiển thị, quyết định
    # quyền vẫn nằm ở position_assignments.
    assigned_to: UUID | None = None
    assigned_to_name: str | None = None
    assigned_at: datetime | None = None


class ApplicationDocument(BaseSchema, TimestampMixin):
    document_id: UUID
    application_id: UUID
    original_filename: str
    mime_type: str
    size_bytes: int
    storage_path: str
    document_type: str = "CV"
    file_processing_status: FileProcessingStatus
    processing_error: str | None = None


class EvidenceItem(BaseSchema):
    evidence_id: UUID
    verbatim_quote: str
    page_number: int | None = None
    verification_status: str | None = None
    #: Mức khớp của trích dẫn với CV: `EXACT` (nguyên văn) hoặc `TOLERANT`
    #: (khớp sau khi bỏ dấu câu / nối các mảnh rời). `None` = không do máy tìm
    #: (HR dán vào) hoặc dòng cũ chưa đo.
    #:
    #: Tách khỏi `verification_status` vì hai câu hỏi khác nhau: "bằng chứng này
    #: có dùng được không" và "nó khớp chặt tới mức nào". Một trích dẫn TOLERANT
    #: vẫn là VERIFIED — máy đã đối chiếu và thấy khớp, chỉ là khớp lỏng hơn.
    span_source: str | None = None


class HrCriterionReviewOut(BaseSchema):
    review_id: UUID
    decision: str
    comment: str | None = None
    reviewer_user_id: UUID
    reviewer_name: str | None = None
    created_at: datetime
    #: Điểm và trạng thái của cả hồ sơ sau khi tính lại, cùng hình dạng với
    #: response của `/verdict`. Xác nhận bằng chứng là một câu trả lời, nên nó
    #: cũng đổi độ phủ và trạng thái; trả về đây để giao diện không phải tự đoán.
    matching_score: float | None = None
    evidence_coverage: float | None = None
    matching_status: str | None = None


class HrCriterionReviewCreate(BaseSchema):
    decision: Literal["CONFIRMED", "REJECTED"]
    comment: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def rejection_needs_reason(self):
        # Enforced again in the database: a rejection without a reason is a click,
        # not a review, and the next person to open the profile cannot use it.
        if self.decision == "REJECTED" and not (self.comment or "").strip():
            raise ValueError("Cần nêu lý do khi đánh dấu bằng chứng không đúng")
        return self


OUTCOME_VALUES = ("STRONG_MATCH", "MATCH", "UNCLEAR", "NO_MATCH")


class HrCriterionVerdictCreate(BaseSchema):
    """Quyết định của HR về *kết luận* của một tiêu chí (khác với review bằng chứng).

    Ba thao tác HR cần, và ở đây chúng là một trường duy nhất:

    * nâng cấp — ``decided_outcome`` cao hơn kết luận máy đưa ra
      (máy nói NO_MATCH, HR thấy CV có Docker ⇒ MATCH);
    * hạ cấp  — ngược lại, kèm lý do bắt buộc;
    * đồng ý  — ``decided_outcome`` trùng kết luận máy (vẫn ghi, để đóng hàng
      đợi "cần xác minh" và tạo mẫu dữ liệu dương tính cho ML).

    Dùng *kết luận tuyệt đối* thay vì delta: người sau đọc bảng không phải cộng
    trừ lịch sử để biết hiện tại là gì.
    """

    decided_outcome: Literal["STRONG_MATCH", "MATCH", "UNCLEAR", "NO_MATCH"]
    comment: str | None = Field(default=None, max_length=1000)
    #: Đoạn trích HR tự chọn từ CV. Khi có, nó trở thành bằng chứng của tiêu chí
    #: và thay bằng chứng máy sai — nhờ vậy nâng cấp có căn cứ, không chỉ là
    #: "tôi bảo thế".
    evidence_quote: str | None = Field(default=None, max_length=1000)
    #: Chặn trên để một con số gõ nhầm (dán cả chuỗi dài vào ô trang) không tới
    #: được cột `INTEGER` của DB — ở đó nó là DataError, tức 500, sau khi quyết
    #: định đã được ghi.
    evidence_page: int | None = Field(default=None, ge=1, le=10000)

    # Luật "hạ cấp phải nêu lý do" không kiểm được ở đây: nó so sánh với kết
    # luận hiện tại của máy, mà schema này không đọc DB. Một validator rỗng tên
    # như vậy từng nằm ở đây và chỉ gây hiểu nhầm là đã có kiểm. Nay luật nằm ở
    # `hr_verdicts.verdict_problem`, chỗ thật sự gọi được nó.


class HrCriterionVerdictOut(BaseSchema):
    verdict_id: UUID
    result_id: UUID | None = None
    decided_outcome: str
    machine_outcome: str
    direction: str
    comment: str | None = None
    evidence_quote: str | None = None
    evidence_page: int | None = None
    reviewer_user_id: UUID
    reviewer_name: str | None = None
    created_at: datetime
    #: Điểm và trạng thái của cả hồ sơ sau khi áp quyết định này, để giao diện
    #: cập nhật ngay mà không phải gọi lại ba endpoint.
    matching_score: float | None = None
    evidence_coverage: float | None = None
    matching_status: str | None = None


class HrVerdictSummary(BaseSchema):
    """Quyết định mới nhất của HR về kết luận của một tiêu chí.

    Khác `HrCriterionReviewOut` (quyết định về *trích dẫn*): đây là quyết định
    về *kết luận*, và chính nó là thứ đổi điểm.
    """

    decided_outcome: str
    machine_outcome: str | None = None
    direction: str | None = None
    comment: str | None = None
    evidence_quote: str | None = None
    reviewer_name: str | None = None
    created_at: datetime | None = None


class CriterionResult(BaseSchema):
    # Needed by the review endpoint; without it the profile page cannot address
    # the decision the reviewer just took.
    result_id: UUID | None = None
    criterion_id: UUID
    criterion_name: str
    category: str
    outcome: str
    score: float | None = None
    confidence: float | None = None
    confidence_band: str | None = None
    reasoning: str | None = None
    requires_verification: bool = False
    decision_source: str | None = None
    evidence_strength: float | None = None
    evidence_chunk_id: str | None = None
    rule_version: str | None = None
    verbatim_quote: str | None = None
    page_number: int | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    # Reviewer decisions, newest first. Present so the profile page can show
    # "you confirmed this" without a second request per criterion.
    hr_reviews: list[HrCriterionReviewOut] = Field(default_factory=list)
    #: Quyết định của HR về kết luận (không phải về trích dẫn). Có mặt nghĩa là
    #: `outcome`/`score` ở trên đã do người sửa, không phải máy chấm.
    hr_verdict: HrVerdictSummary | None = None


class AssessmentRun(BaseSchema, TimestampMixin):
    assessment_id: UUID
    position_id: UUID
    application_id: UUID
    criteria_version_id: UUID
    status: str
    matching_status: MatchingStatus
    matching_score: float | None = None
    evidence_coverage: float | None = None
    confidence: float | None = None
    summary: str | None = None
    assessment_fingerprint: str | None = None
    matching_policy_version: str | None = None
    prompt_version: str | None = None
    provider_model_snapshot: dict | None = None
    criterion_results: list[CriterionResult] = Field(default_factory=list)
    #: Ngưỡng độ phủ đang áp dụng, để giao diện không viết lại 0.7. Đổi biến môi
    #: trường là màn hình đổi theo, không cần sửa frontend.
    coverage_threshold: float | None = None
    #: Liên kết tới trace của lần chấm trong Langfuse, chỉ trả cho người có quyền
    #: vận hành hồ sơ và chỉ khi host + project id đã cấu hình. Không phải dữ
    #: liệu nghiệp vụ và không chứa nội dung CV.
    langfuse_trace_url: str | None = None
    #: Môi trường Langfuse **tại lúc chấm**, đọc từ snapshot của chính lần chấm
    #: đó. Không suy từ cấu hình hiện tại: đổi cấu hình thì trace cũ vẫn mang
    #: nhãn cũ, nên nhãn suy lại sẽ nói sai về đúng thứ đang được chẩn đoán.
    #: `None` = lần chấm trước khi có trường này, hoặc observability đang tắt.
    langfuse_environment: str | None = None


class ApplicationStatusUpdate(BaseSchema):
    new_status: ApplicationStatus
    reason: str | None = Field(default=None, max_length=1000)
    note: str | None = Field(default=None, max_length=2000)


class ApplicationAssignmentUpdate(BaseSchema):
    """`None` trả hồ sơ về "chưa ai nhận" — không phải lỗi."""

    assigned_to_user_id: UUID | None = None


class ApplicationCapabilities(BaseSchema):
    """One flag per action, each mirroring the gate of the endpoint it calls.

    The three flags on ``ApplicationWithAssessment`` are kept for older clients;
    this object is what the profile screen reads.
    """

    view_cv: bool = False
    view_evidence: bool = False
    update_status: bool = False
    review_evidence: bool = False
    manage_hr_notes: bool = False
    edit_profile: bool = False
    view_status_history: bool = False
    reprocess_cv: bool = False


class ApplicationWithAssessment(Application):
    latest_assessment: AssessmentRun | None = None
    documents: list[ApplicationDocument] = Field(default_factory=list)
    rank_number: int | None = None
    file_processing_status: str = "UNKNOWN"
    file_error: str | None = None
    has_duplicate_warning: bool = False
    can_view_cv: bool = False
    can_view_assessment_evidence: bool = False
    can_update_status: bool = False
    can_manage_hr_notes: bool = False
    capabilities: ApplicationCapabilities = Field(default_factory=ApplicationCapabilities)


class RankingCriterionResult(BaseSchema):
    """Per-criterion summary shown next to a ranking row.

    ``effective_weight`` is the criterion's share of the whole rubric in
    percent (group total x weight inside the group), so HR can see why a
    partial score only covers part of the rubric.
    """

    criterion_id: UUID
    criterion_name: str
    category: str
    outcome: str
    score: float | None = None
    effective_weight: float | None = None
    requires_verification: bool = False


class RankingItem(BaseSchema):
    rank_number: int | None
    application_id: UUID
    candidate_name: str | None
    matching_status: MatchingStatus
    matching_score: float | None
    evidence_coverage: float | None
    ltr_score: float | None = None
    needs_verification: bool
    has_mismatch: bool
    #: Ngưỡng độ phủ đang áp dụng đi kèm từng dòng, để giao diện không giữ bản
    #: sao 0.7 của riêng nó.
    coverage_threshold: float | None = None
    criterion_results: list[RankingCriterionResult] = Field(default_factory=list)
