"""Tiêu chí mà CV *không hề nhắc tới* thì là NO_MATCH, không phải "cần HR xác minh".

Vấn đề thật
-----------
Prompt chấm điểm hiện có quy tắc: "If evidence is absent, you MUST output
UNCLEAR", kèm câu "UNCLEAR MUST NEVER BE TREATED AS NO_MATCH". Ý định đúng —
không được đánh trượt ứng viên chỉ vì mô hình không đọc ra. Nhưng hậu quả đo
được trên dữ liệu thật (3 CV mới nhất, 21 tiêu chí):

    UNCLEAR 15/21, trong đó 11 tiêu chí có lý do dạng "CV không nhắc tới"

Mỗi tiêu chí như vậy thành một dòng "Cần HR xác minh". HR phải bấm 11 lần để
xác nhận đúng điều máy đã biết chắc: CV không nói gì về nó. Với 4 tiêu chí bắt
buộc đều vắng mặt (CV IT support ứng tuyển Backend Python), hồ sơ lẽ ra phải
được xếp loại ngay.

Vì sao không sửa bằng cách đổi câu chữ prompt
--------------------------------------------
Prompt đã từng nhận chỉ thị ngược lại trong lịch sử và bị đảo đi đảo lại: nới ra
thì ứng viên bị đánh trượt oan khi CV viết sơ sài, siết lại thì HR ngập việc.
Một chỉ thị bằng lời không kiểm chứng được. Ở đây thay bằng **kiểm chứng khách
quan trên chính văn bản CV**, độc lập với điều mô hình nói.

Nguyên tắc
----------
Một tiêu chí chỉ bị đổi thành NO_MATCH khi thoả **tất cả**:

1. CV trích xuất được, văn bản đủ dài (ngưỡng của ``extraction_quality``) — nếu
   máy không đọc được CV thì "không thấy" chẳng nói lên điều gì.
2. Mô hình kết luận UNCLEAR **và** tỏ ra chắc chắn (band HIGH **và** độ mạnh
   bằng chứng >= 0.8, đo bằng cùng thang mà bộ chấm điểm dùng). Mô hình nói
   "tôi không chắc" thì vẫn để HR.
3. Không một biến thể từ khoá nào của tiêu chí xuất hiện trong **toàn bộ** CV.
   Đây là bước quan trọng nhất: nó bắt được trường hợp mô hình bỏ sót bằng chứng
   nằm ngoài các chunk nó được đưa, và trường hợp từ khoá không đủ đại diện.

Không đọc DB, không gọi dịch vụ ngoài: hàm thuần, test được.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.services.deterministic_matching import normalize_text
from app.services.extraction_quality import MIN_MEANINGFUL_CHARS
from app.services.matching import matching_engine

#: Loại tiêu chí mà "vắng mặt" là một kết luận hợp lệ.
#:
#: Cố ý loại trừ YEARS/DEGREE/LANGUAGE: ba loại đó có logic riêng (đếm năm, so
#: bậc bằng, xếp hạng ngoại ngữ) và "không thấy từ khoá" không suy ra được
#: "không đáp ứng" — ví dụ CV ghi "2019–2024" là 5 năm kinh nghiệm mà không có
#: chữ "năm"/"years" nào.
_ABSENCE_DECIDABLE_KINDS = frozenset({"SKILL", "CERTIFICATION"})

#: Mô hình phải tỏ ra chắc chắn thì mới được thay đổi kết luận của nó.
_CONFIDENT_BANDS = frozenset({"HIGH"})
_CONFIDENT_STRENGTH = 0.8


def _spec_variants(spec: dict[str, Any]) -> list[str]:
    """Mọi cách viết của tiêu chí, đã chuẩn hoá, để dò trong toàn bộ CV.

    Đọc được CẢ HAI dạng của ``requirement_spec.terms``:

    * ``[{"label": ..., "variants": [...]}, ...]`` — dạng ``RequirementSpec.to_dict()``
      trả về trong bộ nhớ;
    * ``["Docker", "container", ...]`` — dạng đã LƯU trong cột jsonb.

    Chỉ hiểu dạng thứ nhất là bỏ sót toàn bộ dữ liệu thật: ``requirement_spec``
    đọc lên từ DB có ``terms`` là list chuỗi, nên quy tắc sẽ không bao giờ kích
    hoạt trong production dù test trên dict dựng tay vẫn xanh.
    """
    variants: list[str] = []
    for term in spec.get("terms") or []:
        if isinstance(term, dict):
            candidates = term.get("variants") or []
        elif isinstance(term, str):
            candidates = [term]
        else:
            candidates = []
        for variant in candidates:
            if not isinstance(variant, str):
                continue
            normalized = normalize_text(variant)
            # Đã bọc khoảng trắng khi dò nên chỉ cần chặn chuỗi rỗng.
            if normalized:
                variants.append(normalized)
    return variants


def _appears_in(text: str, variant: str) -> bool:
    return f" {variant} " in f" {text} "


def absent_criteria(
    findings: Iterable[dict[str, Any]],
    requirement_specs: dict[str, dict[str, Any]] | None,
    cv_text: str,
    human_resolved: Iterable[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Tiêu chí mà CV hoàn toàn không nhắc tới, dù mô hình trả UNCLEAR.

    Trả về map ``criterion_id -> thông tin để ghi lại vì sao đổi kết luận``.
    Chỉ trả về tiêu chí đã thoả cả ba điều kiện ở docstring module.
    """
    specs = requirement_specs or {}
    #: Tiêu chí một NGƯỜI đã kết luận (kể cả kết luận "chưa rõ"). Máy không
    #: được đổi kết luận của người — người đã bỏ công đọc CV.
    resolved = {str(item) for item in (human_resolved or ())}
    normalized_cv = f" {normalize_text(cv_text or '')} "
    if len(normalized_cv.strip()) < MIN_MEANINGFUL_CHARS:
        # CV không đọc được: "không thấy" không nói lên điều gì về ứng viên.
        return {}

    decided: dict[str, dict[str, Any]] = {}
    for finding in findings:
        if str(finding.get("outcome") or "").strip().upper() != "UNCLEAR":
            continue
        criterion_id = str(finding.get("criterion_id") or "")
        if criterion_id in resolved:
            continue
        if finding.get("evidence_unverifiable"):
            # Mô hình khẳng định có bằng chứng nhưng trích dẫn không tìm thấy
            # trong CV. Đây không phải "CV không nhắc tới": đây là lần mô hình
            # bịa một câu, nên "không thấy từ khoá" không chứng minh được gì.
            # Kết luận thay cho mô hình ở đây là đánh trượt ứng viên bằng đúng
            # cái sai của mô hình — để HR đọc là việc đúng.
            continue
        spec = specs.get(criterion_id)
        if not spec:
            continue
        if str(spec.get("kind") or "").upper() not in _ABSENCE_DECIDABLE_KINDS:
            continue

        band = str(finding.get("confidence_band") or "").strip().upper()
        # Đo bằng ĐÚNG thang của bộ chấm điểm, không đọc thẳng
        # `finding["evidence_strength"]`.
        #
        # Bản trước đọc thẳng field đó và coi thiếu là 0.0. Nhưng finding thô
        # của mô hình KHÔNG có field này — nó chỉ có `confidence` và
        # `confidence_band`; `evidence_strength` là thứ `calculate_assessment_scores`
        # tính ra SAU bước này. Hệ quả: mọi finding đều được coi là "không đủ
        # mạnh", quy tắc vắng mặt không bao giờ chạy trên đường thật, và
        # 15/21 tiêu chí vẫn rơi vào hàng đợi HR như trước khi sửa. Test cũ
        # không bắt được vì nó gọi thẳng hàm này với finding tự chế có sẵn
        # `evidence_strength`.
        strength = matching_engine.evidence_strength(finding)
        if band not in _CONFIDENT_BANDS or strength < _CONFIDENT_STRENGTH:
            # Phải CHẮC CẢ HAI: band HIGH **và** strength >= 0.8.
            #
            # Bản đầu dùng OR, và dữ liệu thật bắt được lỗi ngay: một tiêu chí
            # có band=MEDIUM nhưng strength=0.8 (SQL của andrei — reasoning ghi
            # rõ "evidence shows hands-on SQL work") sẽ lọt qua cổng OR. Chỉ có
            # bước đối chiếu `cv_text` chặn lại. Khi đổi kết luận của mô hình,
            # điều kiện phải chặt, không được dựa vào một lớp bảo vệ duy nhất.
            continue

        variants = _spec_variants(spec)
        if not variants:
            # Không có từ khoá nào để kiểm chứng thì không được tự kết luận.
            continue
        if any(_appears_in(normalized_cv, variant) for variant in variants):
            # Bằng chứng CÓ trong CV. Mô hình không thấy (có thể vì chunk bị
            # cắt) — đó đúng là việc của HR, không phải chỗ để máy tự quyết.
            continue

        decided[criterion_id] = {
            "reason": "ABSENT_FROM_CV",
            "checked_variants": variants,
        }
    return decided


def apply_absence_rule(
    findings: list[dict[str, Any]],
    requirement_specs: dict[str, dict[str, Any]] | None,
    cv_text: str,
    human_resolved: Iterable[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Đổi UNCLEAR thành NO_MATCH cho các tiêu chí vắng mặt khỏi CV.

    Trả về ``(findings, changed)``; ``changed`` để worker ghi vào log/audit —
    mỗi lần máy tự đổi kết luận của mô hình phải để lại dấu vết.
    """
    absent = absent_criteria(findings, requirement_specs, cv_text, human_resolved)
    if not absent:
        return findings, []

    updated: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    for finding in findings:
        criterion_id = str(finding.get("criterion_id") or "")
        if criterion_id not in absent:
            updated.append(finding)
            continue
        note = absent[criterion_id]
        replacement = {
            **finding,
            "outcome": "NO_MATCH",
            "score": 0.0,
            "requires_verification": False,
            "reasoning": (
                f"{str(finding.get('reasoning') or '').strip()} "
                "[Vắng mặt: đã đối chiếu toàn bộ văn bản CV với "
                f"{len(note['checked_variants'])} cách viết của tiêu chí, "
                "không có cách nào xuất hiện.]"
            ).strip(),
            "absence_override": note,
        }
        updated.append(replacement)
        changed.append({"criterion_id": criterion_id, **note})
    return updated, changed
