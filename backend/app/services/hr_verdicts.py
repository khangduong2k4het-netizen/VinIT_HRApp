"""Áp quyết định của HR lên kết quả chấm máy, rồi tính lại điểm.

Vì sao cần module này
---------------------
Trước đây `POST /assessments/{id}/criterion-results/{result_id}/review` chỉ ghi
một dòng `CONFIRMED`/`REJECTED` rồi thôi. Hệ quả: HR đọc CV, xác nhận "ứng viên
này **có** Docker", và màn hình vẫn hiện "Chưa đáp ứng — 0%", hồ sơ vẫn nằm
trong hàng "Cần HR xác minh". Công sức xác minh không đổi được gì, nên HR phải
đọc lại CV từ đầu ở lần chấm sau — đúng phản ánh "chấm lại không khác gì chấm
tay".

Nguyên tắc ở đây
----------------
1. **Máy chấm tối đa, người chỉ sửa chỗ máy không quyết được.** Overlay không
   thay thế kết quả máy; nó chỉ thay đúng những tiêu chí mà HR đã ra quyết định.
   Tiêu chí không ai đụng tới giữ nguyên kết quả máy.

2. **Quyết định của người là kết quả tuyệt đối, không phải delta.** Bảng
   `hr_criterion_verdicts` lưu `decided_outcome` (STRONG_MATCH/MATCH/UNCLEAR/
   NO_MATCH). Nhờ vậy "HR đã đổi ý" luôn tra được bằng dòng mới nhất, không phải
   cộng dồn.

3. **Điểm phải tính lại từ đầu sau khi áp overlay**, bằng đúng hàm
   `calculate_assessment_scores` mà lần chấm máy dùng. Nếu tính bằng công thức
   thứ hai, hai con số sẽ lệch nhau và không ai biết tin cái nào.

4. **Coverage cũng phải tăng.** Một tiêu chí HR vừa quyết là tiêu chí *đã có
   kết luận*; nếu vẫn bị tính vào "chưa phủ", hồ sơ không bao giờ thoát hàng
   "Cần xác minh" dù HR đã duyệt hết. Đây chính là lỗi khiến việc xác minh
   không có tác dụng.

5. **Bằng chứng HR nhập vào thay bằng chứng máy** cho tiêu chí đó. Nếu HR dán
   một đoạn trích từ CV, đó là bằng chứng mạnh hơn suy luận của mô hình và phải
   được lưu để người sau đọc lại (và để ML học).

Điều module này **không** làm: không gọi LLM, không đọc DB, không tự quyết định
quyền. Nó là hàm thuần trên dữ liệu đã có, nhờ vậy test được mà không cần
PostgreSQL.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

#: Thứ tự "chặt" của kết luận. Dùng để nói một thay đổi là nâng hay hạ cấp —
#: và để kiểm tra bất biến "hạ cấp phải nêu lý do".
OUTCOME_RANK = {
    "NO_MATCH": 0,
    "UNCLEAR": 1,
    "MATCH": 2,
    "STRONG_MATCH": 3,
}

#: Nguồn của một kết luận. `HR` đứng riêng vì nó không phải máy.
SOURCE_RULE = "RULE"
SOURCE_LLM = "LLM"
SOURCE_HYBRID = "HYBRID"
SOURCE_HR = "HR"

#: `criterion_assessment_results.decision_source` có CHECK constraint chỉ cho
#: ba giá trị của MÁY (migration 00008). "HR" là khái niệm của lớp ứng dụng,
#: không phải giá trị lưu được — ghi thẳng "HR" vào DB sẽ vi phạm constraint và
#: làm hỏng cả lượt chấm của mọi hồ sơ trong operation, không chỉ hồ sơ này.
#:
#: Ánh xạ sang HYBRID là trung thực về mặt dữ liệu: kết luận cuối cùng là sự
#: kết hợp của máy và người. "Kết luận này do ai đưa ra" được trả lời chính xác
#: hơn bởi bảng `hr_criterion_verdicts` (có tác giả, thời điểm, lý do) và bởi
#: `hr_verdict` trong payload trả về giao diện.
_DB_DECISION_SOURCE = {
    SOURCE_RULE: SOURCE_RULE,
    SOURCE_LLM: SOURCE_LLM,
    SOURCE_HYBRID: SOURCE_HYBRID,
    SOURCE_HR: SOURCE_HYBRID,
}


def db_decision_source(source: str | None) -> str | None:
    """Giá trị `decision_source` hợp lệ để ghi xuống DB, hoặc None nếu không rõ."""
    if not source:
        return None
    return _DB_DECISION_SOURCE.get(str(source).upper())


def verdict_direction(machine_outcome: str, decided_outcome: str) -> str:
    """`UPGRADE`, `DOWNGRADE` hoặc `SAME`.

    Tách thành hàm riêng vì cả API (kiểm lý do) lẫn giao diện (nhãn nút) cần
    cùng một định nghĩa. Hai bản sao của luật này là cách chắc chắn nhất để hai
    màn hình nói hai chuyện khác nhau.
    """
    machine = OUTCOME_RANK.get(str(machine_outcome or "").upper())
    decided = OUTCOME_RANK.get(str(decided_outcome or "").upper())
    if machine is None or decided is None:
        return "SAME"
    if decided > machine:
        return "UPGRADE"
    if decided < machine:
        return "DOWNGRADE"
    return "SAME"


#: Mã lỗi cho câu trả lời 422 của API. Luật nằm ở đây, câu tiếng Việt nằm ở
#: lớp API — nhờ vậy giao diện, API và test đọc cùng một định nghĩa, và không
#: có bản sao thứ hai của luật trong trình duyệt.
VERDICT_NEEDS_REASON = "NEEDS_REASON"
VERDICT_PAGE_NEEDS_QUOTE = "PAGE_NEEDS_QUOTE"


def verdict_problem(
    *,
    direction: str,
    must_have_change: bool,
    comment: str | None,
    evidence_quote: str | None,
    evidence_page: int | None,
) -> str | None:
    """Mã lỗi của một quyết định chưa hợp lệ, hoặc None nếu hợp lệ.

    Ba luật, mỗi luật vì một lý do khác nhau:

    * **Hạ cấp phải nêu lý do.** Người mở hồ sơ sau phải hiểu vì sao kết luận bị
      hạ; không có lý do thì đó là một cú bấm, không phải một lần soát.
    * **Đổi kết luận của tiêu chí bắt buộc phải nêu lý do**, cả khi nâng: một
      tiêu chí bắt buộc có thể quyết định cả hồ sơ, nên mọi thay đổi ở đó cần
      người đọc lại được.
    * **Số trang chỉ có nghĩa khi có trích dẫn.** Trang là vị trí của một câu
      trong CV; gửi trang mà không có câu là con trỏ treo. Ràng buộc
      `hr_criterion_verdicts_quote_required_for_page` (migration 00042) cũng từ
      chối nó, nhưng bằng một lỗi ràng buộc — người dùng phải nhận một câu, không
      phải lỗi 500.
    """
    if (direction == "DOWNGRADE" or must_have_change) and not (comment or "").strip():
        return VERDICT_NEEDS_REASON
    if evidence_page is not None and not (evidence_quote or "").strip():
        return VERDICT_PAGE_NEEDS_QUOTE
    return None


def evidence_status_for(finding: dict[str, Any]) -> str:
    """`verification_status` để ghi cho bằng chứng của một finding.

    Chỉ trích dẫn **máy** tìm thấy trong CV mới là `VERIFIED`. Trích dẫn HR dán
    vào đã được người xác nhận nhưng chưa qua bước kiểm chứng của máy, nên ghi
    `MANUAL_FIX` — đúng giá trị mà đường tính lại điểm dùng. Ghi `FAILED` ở đây
    (như trước) biến câu HR vừa duyệt thành "bằng chứng bị bác" ngay sau lần
    chấm lại, và hai đường ghi cùng một sự việc bằng hai giá trị khác nhau.
    """
    if finding.get("evidence_verified"):
        return "VERIFIED"
    if str(finding.get("evidence_origin") or "").upper() == "HR":
        return "MANUAL_FIX"
    return "FAILED"


def apply_hr_verdicts(
    criteria: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    verdicts: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Trả (findings đã áp quyết định HR, số tiêu chí đã bị đổi).

    ``verdicts`` ánh xạ ``criterion_id`` → dòng mới nhất trong
    ``hr_criterion_verdicts``. Mỗi dòng cần ``decided_outcome``; các trường
    ``evidence_quote``, ``evidence_page``, ``comment``, ``machine_outcome`` là
    tuỳ chọn nhưng nên có.

    Không sửa ``findings`` đầu vào (caller có thể còn cần bản gốc để so sánh).

    Finding bị đổi có thêm ``evidence_origin = "HR"`` khi người dùng nhập trích
    dẫn — chỗ ghi DB dùng nó để không đánh dấu bằng chứng của người là hỏng
    (xem `evidence_status_for`).
    """
    by_criterion = {str(f.get("criterion_id")): dict(f) for f in findings}
    changed = 0

    for criterion in criteria:
        criterion_id = str(criterion.get("criterion_id"))
        verdict = verdicts.get(criterion_id)
        if not verdict:
            continue
        decided = str(verdict.get("decided_outcome") or "").upper()
        if decided not in OUTCOME_RANK:
            continue

        current = by_criterion.get(criterion_id)
        if current is None:
            # Tiêu chí chưa có finding nào (máy không chấm được). Tạo mới thay vì
            # bỏ qua: nếu bỏ, quyết định của HR biến mất khỏi bảng điểm.
            current = {
                "criterion_id": criterion_id,
                "confidence": 1.0,
                "confidence_band": "HIGH",
                "requires_verification": False,
                "evidence": {"verbatim_quote": "", "page_number": None, "chunk_id": None},
            }
        else:
            machine_outcome = str(current.get("outcome") or "").upper()
            if machine_outcome != decided:
                changed += 1

        current["outcome"] = decided
        current["decision_source"] = SOURCE_HR

        # Quyết định của người đã trả lời câu hỏi, nên không còn gì để xác minh.
        current["requires_verification"] = False

        # Điểm: để `calculate_assessment_scores` tự lấy từ SCORE_MAP theo
        # outcome, trừ khi chính sách cho phép scoring riêng. Xoá `score` cũ là
        # bắt buộc — giữ lại điểm của outcome trước sẽ khiến "MATCH" hiện 0%.
        current["score"] = None

        # Độ mạnh bằng chứng: quyết định của người là bằng chứng mạnh nhất mà
        # hệ thống có thể có (một người đã đọc CV). Không đặt 1.0 cho NO_MATCH
        # để tránh vô tình vượt ngưỡng ở nhánh chỉ xét non-UNCLEAR.
        current["evidence_strength"] = 0.9

        quote = (verdict.get("evidence_quote") or "").strip()
        page = verdict.get("evidence_page")
        comment = (verdict.get("comment") or "").strip()
        evidence = dict(current.get("evidence") or {})
        if quote:
            evidence["verbatim_quote"] = quote
            evidence["page_number"] = page
            # `chunk_id` để trống: đoạn trích do người dán vào không thuộc chunk
            # nào của máy, và bịa một id ở đây sẽ làm hỏng việc tra cứu về sau.
            evidence["chunk_id"] = None
            # Trích dẫn này không đi qua bước kiểm chứng của máy, nên nguồn phải
            # được ghi lại: nếu không, lần chấm sau sẽ ghi nó là FAILED.
            current["evidence_origin"] = "HR"
        current["evidence"] = evidence
        current["reasoning"] = comment or current.get("reasoning") or ""
        current["hr_verdict"] = {
            "decided_outcome": decided,
            "machine_outcome": verdict.get("machine_outcome"),
            "direction": verdict_direction(str(verdict.get("machine_outcome") or ""), decided),
            "comment": comment or None,
            "reviewer_name": verdict.get("reviewer_name"),
            "created_at": str(verdict.get("created_at")) if verdict.get("created_at") else None,
        }
        by_criterion[criterion_id] = current

    # Giữ nguyên thứ tự findings gốc để bảng điểm không nhảy hàng, rồi thêm
    # những tiêu chí chỉ có quyết định của HR.
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for finding in findings:
        criterion_id = str(finding.get("criterion_id"))
        if criterion_id in by_criterion and criterion_id not in seen:
            ordered.append(by_criterion[criterion_id])
            seen.add(criterion_id)
    for criterion in criteria:
        criterion_id = str(criterion.get("criterion_id"))
        if criterion_id in by_criterion and criterion_id not in seen:
            ordered.append(by_criterion[criterion_id])
            seen.add(criterion_id)

    return ordered, changed


def unscored_criteria(findings: Iterable[dict[str, Any]]) -> list[str]:
    """Tiêu chí máy đã kết luận UNCLEAR — tức là còn chờ người hoặc dữ liệu.

    Giao diện dùng danh sách này để nói "chưa chấm" thay vì in `0%`. Con số 0
    xuất phát từ chỗ "không có điểm" bị hiển thị thành "không đạt", và đó là
    điều HR hiểu sai theo hướng bất lợi cho ứng viên.
    """
    return [str(f.get("criterion_id")) for f in findings
            if str(f.get("outcome") or "").upper() == "UNCLEAR"]
