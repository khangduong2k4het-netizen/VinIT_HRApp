from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .common import BaseSchema, TimestampMixin


class CriteriaCategory(str, Enum):
    MUST_HAVE = "MUST_HAVE"
    NICE_TO_HAVE = "NICE_TO_HAVE"


class CriterionRating(str, Enum):
    STRONG_MATCH = "STRONG_MATCH"
    MATCH = "MATCH"
    UNCLEAR = "UNCLEAR"
    NO_MATCH = "NO_MATCH"


class CriteriaStatus(str, Enum):
    DRAFT = "DRAFT"
    PENDING_HR_REVIEW = "PENDING_HR_REVIEW"
    PENDING_HM_APPROVAL = "PENDING_HM_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class RequirementSpec(BaseSchema):
    """Structured, HR-reviewable form of a criterion requirement.

    The deterministic engine can infer a draft spec from free text, but a
    spec stored on the criterion is the reviewed source of truth used at
    assessment time.
    """

    kind: Literal["SKILL", "YEARS", "DEGREE", "CERTIFICATION", "LANGUAGE"] = "SKILL"
    terms: list[str] = Field(default_factory=list, max_length=12)
    min_years: float | None = Field(default=None, ge=0, le=80)
    required_degree_level: int | None = Field(default=None, ge=1, le=5)
    required_languages: list[str] = Field(default_factory=list, max_length=10)
    required_ielts: float | None = Field(default=None, ge=0, le=9)
    required_toeic: int | None = Field(default=None, ge=0, le=990)
    required_cefr: Literal["A1", "A2", "B1", "B2", "C1", "C2"] | None = None
    required_language_rank: int | None = Field(default=None, ge=1, le=6)

    @model_validator(mode="after")
    def threshold_matches_kind(self):
        if self.kind == "YEARS" and self.min_years is None:
            raise ValueError("Tiêu chí số năm cần min_years")
        if self.kind == "DEGREE" and self.required_degree_level is None:
            raise ValueError("Tiêu chí bằng cấp cần required_degree_level")
        if self.kind == "LANGUAGE" and not (
            self.required_languages or self.required_ielts is not None
            or self.required_toeic is not None or self.required_cefr
            or self.required_language_rank is not None
        ):
            raise ValueError("Tiêu chí ngoại ngữ cần ngôn ngữ hoặc mức yêu cầu")
        if self.kind in ("SKILL", "CERTIFICATION") and not self.terms:
            raise ValueError("Tiêu chí kỹ năng/chứng chỉ cần ít nhất một thuật ngữ")
        return self


class CriterionBase(BaseSchema):
    name: str
    description: str
    category: CriteriaCategory
    weight_in_group: float = Field(..., ge=0, le=100, description="Weight percentage within its category group")
    expected_evidence_keywords: list[str] = Field(default_factory=list)
    requirement_spec: RequirementSpec | None = None
    evidence_guidance: str | None = None
    jd_reference_text: str | None = None


class CriterionCreate(CriterionBase):
    pass


class CriterionUpdate(BaseSchema):
    name: str | None = None
    description: str | None = None
    category: CriteriaCategory | None = None
    weight_in_group: float | None = Field(default=None, ge=0, le=100)
    expected_evidence_keywords: list[str] | None = None
    requirement_spec: RequirementSpec | None = None


class Criterion(CriterionBase, TimestampMixin):
    source_template_item_id: UUID | None = None
    criterion_id: UUID
    criteria_version_id: UUID
    display_order: int
    #: Tiêu chí đã chọn loại nhưng **chưa có ngưỡng** (bậc bằng, số năm, mức
    #: ngoại ngữ). Đây là trạng thái hợp lệ của quy trình: HR chọn loại trước,
    #: điền ngưỡng sau. Trường này tồn tại để giao diện vẫn vẽ được ô ngưỡng và
    #: biết nó đang trống — thay vì nhận ``requirement_spec = null`` rồi đoán ra
    #: SKILL và **giấu mất ô cần điền**.
    #:
    #: ``requirement_spec`` đi kèm vẫn phải qua được schema (tức đã có ngưỡng
    #: hoặc đủ thuật ngữ), nên khi cờ này bật, spec trả về là bản đã điền sẵn
    #: giá trị hợp lệ để giao diện hiển thị; giá trị thật vẫn là "chưa có".
    threshold_pending: bool = False


class CriteriaVersionBase(BaseSchema):
    jd_version_id: UUID
    origin: str = Field(default="AI_DRAFT", description="AI_DRAFT or HR_CREATED")
    mandatory_weight_total: float = 70.0
    nice_to_have_weight_total: float = 30.0
    policy_version: str | None = None


class CriteriaVersionCreate(CriteriaVersionBase):
    criteria: list[CriterionCreate]


class CriteriaWeightsUpdate(BaseSchema):
    # The groups are percentages stored in NUMERIC(5,2); keeping the sum in
    # Decimal prevents rounding a malformed rubric into an approved one.
    mandatory_weight_total: Decimal = Field(gt=0, le=100, max_digits=5, decimal_places=2)
    nice_to_have_weight_total: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)

    @model_validator(mode="after")
    def weights_total_100(self):
        if self.mandatory_weight_total + self.nice_to_have_weight_total != Decimal(100):
            raise ValueError("Tổng trọng số hai nhóm phải bằng 100%")
        return self


class CriterionWeightUpdate(BaseSchema):
    criterion_id: UUID
    weight_in_group: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)


class CriteriaItemWeightsUpdate(BaseSchema):
    items: list[CriterionWeightUpdate] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_criterion_ids(self):
        ids = [item.criterion_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Danh sách trọng số tiêu chí bị trùng")
        return self


class CriteriaVersion(CriteriaVersionBase, TimestampMixin):
    source_template_version_id: UUID | None = None
    criteria_version_id: UUID
    position_id: UUID
    version_number: int
    status: CriteriaStatus
    approved_by_hr_at: datetime | None = None
    approved_by_hm_at: datetime | None = None
    approved_by_hr: UUID | None = None
    approved_by_hm: UUID | None = None
    criteria: list[Criterion] = Field(default_factory=list)
    #: Chỉ có khi lần duyệt này làm rubric thành APPROVED và đã xếp một lượt
    #: chấm lại. Giao diện dùng nó để nói "đang chấm lại" thay vì hiện một
    #: bảng xếp hạng rỗng: duyệt rubric mới làm các dòng xếp hạng cũ (ghim vào
    #: bộ vừa bị thay thế) biến khỏi màn hình, và đó không phải lỗi.
    rerun_operation_id: UUID | None = None


class GenerateCriteriaRequest(BaseSchema):
    position_id: UUID
    jd_content: str = Field(..., description="Job Description text for AI to extract criteria")


class ApprovalAction(str, Enum):
    APPROVE = "APPROVE"
    DIRECT_APPROVE = "DIRECT_APPROVE"
    REJECT = "REJECT"
    REQUEST_CHANGES = "REQUEST_CHANGES"


class CriteriaApprovalRequest(BaseSchema):
    action: ApprovalAction
    comment: str | None = None
