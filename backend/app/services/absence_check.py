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


#: Cụm từ trong `reasoning` nói rằng mô hình ĐÃ TÌM THẤY bằng chứng.
#:
#: Vì sao cần danh sách này: đo trên production, một lần chấm bằng model dự
#: phòng cho ra những dòng tự mâu thuẫn —
#:
#:   SQL      → "The CV **explicitly shows SQL work** and relational database
#:              expertise" ... outcome = UNCLEAR
#:   Testing  → "Unit testing is **explicitly evidenced**" ... outcome = UNCLEAR
#:
#: Lý do khẳng định có bằng chứng, kết luận lại là "chưa rõ". Đây không phải
#: chuyện mô hình thận trọng — đây là nó điền sai trường, và hậu quả nặng:
#: UNCLEAR bị loại khỏi cả tử số lẫn mẫu số, nên một tiêu chí thật ra ĐẠT lại
#: làm điểm và độ phủ cùng tụt.
_EVIDENCE_PRESENT_CUES = (
    "explicitly shows", "explicitly evidences", "explicitly evidenced",
    "explicitly states", "explicitly mentions", "explicitly lists",
    "is listed as a skill", "are listed as skills", "is clearly evidenced",
    "the cv shows", "the cv describes", "the cv demonstrates",
    "demonstrates experience", "explicitly demonstrates", "clearly demonstrates",
    "is evidenced", "are evidenced", "is documented", "are documented",
)

#: Cụm từ nói rằng bằng chứng KHÔNG có. Dùng để không "cứu" một câu đã nói rõ
#: là thiếu: "there is no evidence that the CV explicitly shows X" chứa cả hai
#: loại cụm, và cái sau (phủ định) phải thắng.
_EVIDENCE_ABSENT_CUES = (
    "no mention", "no evidence", "not mentioned", "is absent", "are absent",
    "does not mention", "do not mention", "does not appear", "nowhere",
    "no explicit mention", "lacks", "lacking", "without any",
)


def reasoning_claims_evidence_present(reasoning: str) -> bool:
    """Lý do này có nói rằng mô hình ĐÃ thấy bằng chứng không.

    Hàm thuần, tách khỏi luật chấm điểm để test được mà không cần dựng cả một
    finding. Trả ``False`` khi câu chứa dấu hiệu phủ định — thà bỏ sót một ca
    còn hơn "cứu" một tiêu chí mà mô hình đã nói rõ là thiếu.
    """
    text = normalize_text(str(reasoning or ""))
    if not text:
        return False
    if any(cue in text for cue in _EVIDENCE_ABSENT_CUES):
        return False
    return any(cue in text for cue in _EVIDENCE_PRESENT_CUES)


def contradictory_unclear(
    findings: Iterable[dict[str, Any]],
    cv_text: str,
    human_resolved: Iterable[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Finding ``UNCLEAR`` mà lý do nói ngược lại, và từ khoá có thật trong CV.

    Hai điều kiện phải cùng đúng:

    1. ``reasoning`` khẳng định đã thấy bằng chứng (xem
       ``_EVIDENCE_PRESENT_CUES``), outcome lại là ``UNCLEAR``.
    2. Từ khoá của tiêu chí **có** trong toàn văn CV.

    Điều kiện 2 là thứ biến phép đoán thành phép đo: lời mô hình nói không đủ
    để sửa lời mô hình. Nếu từ khoá không có trong CV thì câu "explicitly shows"
    là mô hình bịa, và lúc đó ``UNCLEAR`` mới là kết luận an toàn.

    Không bao giờ đụng vào tiêu chí một NGƯỜI đã kết luận.
    """
    return _contradictions(findings, cv_text, human_resolved)


def _contradictions(
    findings: Iterable[dict[str, Any]],
    cv_text: str,
    human_resolved: Iterable[str] | None,
    requirement_specs: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Phần dùng chung; ``requirement_specs`` tuỳ chọn để không đổi chữ ký cũ."""
    resolved = {str(item) for item in (human_resolved or ())}
    normalized_cv = f" {normalize_text(cv_text or '')} "
    if len(normalized_cv.strip()) < MIN_MEANINGFUL_CHARS:
        return {}
    specs = requirement_specs or {}
    found: dict[str, dict[str, Any]] = {}
    for finding in findings:
        if str(finding.get("outcome") or "").strip().upper() != "UNCLEAR":
            continue
        criterion_id = str(finding.get("criterion_id") or "")
        if not criterion_id or criterion_id in resolved:
            continue
        if finding.get("evidence_unverifiable"):
            continue
        if not reasoning_claims_evidence_present(finding.get("reasoning") or ""):
            continue
        spec = specs.get(criterion_id)
        if spec is not None:
            variants = _spec_variants(spec)
            if not variants:
                continue
            confirmed = any(_appears_in(normalized_cv, variant) for variant in variants)
            # Từ khoá của rubric chỉ là MỘT cách chứng minh từ khoá có trong CV.
            # Nó không phải cách duy nhất, và khi nó trượt thì không có nghĩa là
            # bằng chứng không có.
            #
            # Ca thật (production 2026-12-02, hồ sơ Andrei): tiêu chí Testing có
            # terms ["unit test","integration test","pytest","code review",
            # "collaboration"], còn CV ghi "Wrote JUnit tests ... raising module
            # coverage from 30% to 65%". Không từ khoá nào khớp, nên tiêu chí
            # rơi vào hàng đợi HR — trong khi chính mô hình đã trích đúng câu đó
            # làm bằng chứng.
            #
            # Ở đây ta vẫn không tin lời mô hình: ta kiểm trích dẫn của nó có
            # thật trong toàn văn CV hay không. Đó là phép đo, không phải niềm
            # tin. Trích dẫn bịa thì `evidence_unverifiable` đã chặn từ trước và
            # không bao giờ tới được đây.
            if not confirmed:
                quote = str((finding.get("evidence") or {}).get("verbatim_quote") or "").strip()
                confirmed = bool(quote) and _appears_in(normalized_cv, normalize_text(quote))
        else:
            # Không có spec: vẫn kiểm được nếu chính lý do có trích dẫn nguyên văn
            # nằm trong CV. Không có trích dẫn thì không kết luận.
            quote = str((finding.get("evidence") or {}).get("verbatim_quote") or "").strip()
            confirmed = bool(quote) and _appears_in(normalized_cv, normalize_text(quote))
        if not confirmed:
            continue
        found[criterion_id] = {
            "reason": "REASONING_CONTRADICTS_UNCLEAR",
            "reasoning": str(finding.get("reasoning") or "")[:300],
        }
    return found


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
        outcome = str(finding.get("outcome") or "").strip().upper()
        # Xét CẢ hai nhãn "chưa quyết được": UNCLEAR (mô hình không đọc ra) và
        # NO_MATCH (mô hình tự kết luận trượt).
        #
        # Vì sao phải có NO_MATCH trong danh sách này
        # ------------------------------------------
        # Đường chính đã chặn ca xấu nhất ở tầng trên: `processor.py` biến một
        # NO_MATCH có trích dẫn KHÔNG tìm thấy trong CV thành UNCLEAR +
        # `evidence_unverifiable` (nên nó rơi vào nhánh `continue` bên dưới).
        # Nhưng còn một khe: mô hình trả NO_MATCH với **trích dẫn rỗng** và lý do
        # "không thấy X trong CV". Ca đó không có gì để xác minh nên lọt qua mọi
        # bước kiểm, và nó đi thẳng vào điểm 0 — trong khi toàn văn CV có thể
        # KHÔNG hề nhắc tới tiêu chí, đúng thứ mà hàm này đo được một cách khách
        # quan.
        #
        # Ở đây ta không *tin* lời mô hình; ta đối chiếu toàn văn CV bằng từ khoá
        # và chỉ kết luận khi không một cách viết nào xuất hiện. Với NO_MATCH sẵn
        # có, kết quả gần như luôn trùng (giữ nguyên) — nhưng khi lệch, đó đúng
        # là lúc cần biết: mô hình nói "không có" mà từ khoá có trong CV, hoặc
        # mô hình bỏ sót một tiêu chí mà CV cũng không nhắc tới.
        if outcome not in {"UNCLEAR", "NO_MATCH"}:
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
        # Chưa thấy từ khoá nào — nhưng đó chỉ là MỘT cách chứng minh vắng mặt,
        # và nó không mạnh hơn một trích dẫn có thật trong CV.
        #
        # Ca thật (production, hồ sơ Andrei): tiêu chí Testing có terms
        # ["unit test","integration test","pytest","code review","collaboration"],
        # CV ghi "Wrote JUnit tests ... raising module coverage from 30% to 65%".
        # Không từ khoá nào khớp, nên bản trước đánh NO_MATCH — ĐÁNH TRƯỢT ứng
        # viên — trong khi chính mô hình đã trích đúng câu chứng minh điều ngược
        # lại. Đây là lỗi nặng hơn việc đẩy sang HR: nó biến "từ khoá của rubric
        # không đủ rộng" thành một quyết định tuyển dụng sai.
        #
        # Trích dẫn đã được đối chiếu với toàn văn CV ở `processor.py` (bịa thì
        # `evidence_unverifiable` chặn từ trước), nên đây là phép đo. Trùng thì
        # để HR đọc, không tự kết luận theo hướng nào.
        quote = str((finding.get("evidence") or {}).get("verbatim_quote") or "").strip()
        if quote and _appears_in(normalized_cv, normalize_text(quote)):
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
    contradictory = _contradictions(findings, cv_text, human_resolved, requirement_specs)
    if not absent and not contradictory:
        return findings, []

    updated: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    for finding in findings:
        criterion_id = str(finding.get("criterion_id") or "")

        # Tự mâu thuẫn: lý do nói "đã thấy bằng chứng", outcome lại UNCLEAR.
        #
        # KHÔNG đổi outcome thành MATCH. Máy không có trích dẫn nguyên văn để
        # biện hộ cho một kết luận "đạt", và tự sinh trích dẫn là đúng thứ mà
        # cả hệ thống `evidence_items` sinh ra để chặn.
        #
        # Thay vào đó: giữ UNCLEAR (không cấp điểm nó chưa chứng minh được),
        # nhưng gắn `contradictory_reasoning` để tầng trên biết tiêu chí này
        # đáng được chấm lại thay vì đẩy sang HR đọc bằng mắt. Đây là khác biệt
        # giữa "máy không biết" và "máy nói nó biết rồi tự phủ định" — lần chấm
        # lại có giá trị với cái thứ hai, còn HR đọc lại thì không.
        if criterion_id in contradictory and criterion_id not in absent:
            note = contradictory[criterion_id]
            updated.append({
                **finding,
                "contradictory_reasoning": note,
                "requires_retry": True,
                "reasoning": (
                    f"{str(finding.get('reasoning') or '').strip()} "
                    "[Lý do khẳng định đã thấy bằng chứng nhưng kết luận là "
                    "UNCLEAR; từ khoá của tiêu chí có trong toàn văn CV. "
                    "Tiêu chí này cần được chấm lại.]"
                ).strip(),
            })
            changed.append({"criterion_id": criterion_id, **note})
            continue

        if criterion_id not in absent:
            updated.append(finding)
            continue
        note = absent[criterion_id]
        already_no_match = str(finding.get("outcome") or "").strip().upper() == "NO_MATCH"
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
        # Chỉ ghi vào `changed` (và do đó vào audit `ABSENCE_RULE_OVERRIDE`) khi
        # ta THẬT SỰ đổi kết luận của mô hình. Một NO_MATCH được đối chiếu rồi
        # xác nhận vẫn là NO_MATCH không phải là "máy tự đổi ý" — ghi nó như một
        # lần ghi đè làm nhiễu đúng thứ dấu vết mà audit này sinh ra để giữ.
        if not already_no_match:
            changed.append({"criterion_id": criterion_id, **note})
    return updated, changed
