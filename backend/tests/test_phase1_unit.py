import io

import pytest
from docx import Document

from app.core.exceptions import FileValidationError
from app.services.absence_check import apply_absence_rule
from app.services.document_processor import document_processor
from app.services.matching import matching_engine


def test_matching_uses_weights_confidence_and_coverage():
    criteria = [
        {"criterion_id": "must", "category": "MUST_HAVE", "weight_in_group": 100},
        {"criterion_id": "nice", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [
        {"criterion_id": "must", "outcome": "STRONG_MATCH", "confidence": .9, "confidence_band": "HIGH"},
        {"criterion_id": "nice", "outcome": "MATCH", "confidence": .8, "confidence_band": "HIGH"},
    ]
    score, coverage, status, _, review = matching_engine.calculate_assessment_scores(criteria, findings)
    assert (score, coverage, status, review) == (94.0, 1.0, "MEETS_MANDATORY", False)
    score, coverage, status, _, review = matching_engine.calculate_assessment_scores(criteria, findings[1:])
    assert (score, coverage, status, review) == (80.0, 0.3, "NEEDS_HR_VERIFICATION", True)
    findings[0]["outcome"] = "NO_MATCH"
    assert matching_engine.calculate_assessment_scores(criteria, findings)[2] == "POSSIBLE_MISMATCH"


def test_unclear_is_excluded_from_score_but_counts_against_coverage():
    criteria = [
        {"criterion_id": "must", "category": "MUST_HAVE", "weight_in_group": 100},
        {"criterion_id": "nice", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    group_weights = {"MUST_HAVE": .5, "NICE_TO_HAVE": .5}
    findings = [
        {"criterion_id": "must", "outcome": "STRONG_MATCH", "confidence": .9,
         "confidence_band": "HIGH"},
    ]
    score, coverage, status, augmented, review = matching_engine.calculate_assessment_scores(
        criteria, findings, group_weights)
    assert score == 100.0
    assert coverage == 0.5
    assert status == "NEEDS_HR_VERIFICATION"
    assert review is True
    assert augmented[1]["outcome"] == "UNCLEAR"
    assert augmented[1]["score"] is None


def test_no_scored_criteria_has_no_score_and_scored_no_match_is_zero():
    criteria = [
        {"criterion_id": "must", "category": "MUST_HAVE", "weight_in_group": 100},
        {"criterion_id": "nice", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    score, coverage, status, _, _ = matching_engine.calculate_assessment_scores(criteria, [])
    assert score is None
    assert coverage == 0
    assert status == "NEEDS_HR_VERIFICATION"

    findings = [
        {"criterion_id": "must", "outcome": "NO_MATCH", "confidence": .9,
         "confidence_band": "HIGH"},
    ]
    score, coverage, status, _, _ = matching_engine.calculate_assessment_scores(criteria, findings)
    assert score == 0.0
    assert coverage == 0.7
    assert status == "POSSIBLE_MISMATCH"


def test_unverified_quotes_and_duplicates_are_not_authoritative():
    text = "Developed Python systems for five years."
    assert matching_engine.verify_verbatim_quote("Python systems for five years", text)
    assert not matching_engine.verify_verbatim_quote("Managed a completely imaginary team", text)
    pages = "--- Page 1 ---\nOther content\n--- Page 2 ---\nDeveloped Python systems for five years."
    assert matching_engine.quote_pages("Python systems for five years", pages) == [2]
    assert matching_engine.quote_pages("Python systems for five years", text) == []
    apps = [{"application_id": "a", "identity": {"email": "TEST@example.com"}},
            {"application_id": "b", "identity": {"email": "test@example.com"}},
            {"application_id": "c", "identity": {}}]
    assert matching_engine.detect_duplicates(apps) == [("a", "b", .98, "EMAIL_MATCH")]


def test_quote_span_tolerates_accents_punctuation_and_spacing():
    text = "--- Page 1 ---\nKinh nghiệm: xây dựng Python, FastAPI cho 5 năm."
    quote = "xay dung python fastapi cho 5 nam"
    span = matching_engine.find_quote_span(quote, text)
    assert span is not None
    assert "Python, FastAPI" in text[span[0]:span[1]]
    assert matching_engine.quote_pages(quote, text) == [1]


def test_matching_canonicalizes_findings_and_has_no_confidence_cliff():
    criteria = [
        {"criterion_id": "must", "category": "MUST_HAVE", "weight_in_group": 100},
        {"criterion_id": "nice", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    low = [{"criterion_id": "must", "outcome": "MATCH", "confidence": .59, "confidence_band": "LOW"}]
    high = [{"criterion_id": "must", "outcome": "MATCH", "confidence": .61, "confidence_band": "MEDIUM"}]
    low_result = matching_engine.calculate_assessment_scores(criteria, low)
    high_result = matching_engine.calculate_assessment_scores(criteria, high)
    assert low_result[3][0]["outcome"] == high_result[3][0]["outcome"] == "MATCH"
    assert low_result[0] == high_result[0] == 80.0
    assert [item["criterion_id"] for item in low_result[3]] == ["must", "nice"]
    assert low_result[3][1]["outcome"] == "UNCLEAR"


@pytest.mark.asyncio
async def test_validates_file_signature_and_does_not_trust_filename():
    doc = Document(); doc.add_paragraph("Candidate experience with Python")
    out = io.BytesIO(); doc.save(out)
    mime = await document_processor.validate_file(out.getvalue(), "candidate.docx", "application/octet-stream")
    assert "wordprocessingml" in mime
    with pytest.raises(FileValidationError):
        await document_processor.validate_file(b"not a pdf", "candidate.pdf", "application/pdf")
    with pytest.raises(FileValidationError):
        await document_processor.validate_file(b"<html>bad</html>", "candidate.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


def test_llm_external_endpoint_policy_fails_closed(monkeypatch):
    from app.core.config import settings
    from app.services.llm_client import LLMClient, LLMError
    instance = LLMClient()
    monkeypatch.setattr(settings, "ALLOW_EXTERNAL_API", False)
    instance.base_url = "http://127.0.0.1:11434/v1"
    instance._check_endpoint_policy()
    instance.base_url = "https://8.8.8.8/v1"
    with pytest.raises(LLMError, match="External"):
        instance._check_endpoint_policy()
    instance.base_url = None
    with pytest.raises(LLMError, match="not configured"):
        instance._check_endpoint_policy()
    instance.base_url = "https://8.8.8.8/v1"
    monkeypatch.setattr(settings, "ALLOW_EXTERNAL_API", True)
    instance._check_endpoint_policy()
    instance.base_url = "http://8.8.8.8/v1"
    with pytest.raises(LLMError, match="HTTPS"):
        instance._check_endpoint_policy()
    instance.base_url = "http://127.0.0.1:11434/v1"
    instance._check_endpoint_policy()


@pytest.mark.asyncio
async def test_blank_scanned_pdf_page_markers_do_not_count_as_cv_text(monkeypatch):
    from app.services.document_processor import DocumentType
    async def validate(*args):
        return "application/pdf"
    async def detect(*args):
        return DocumentType.PDF_SCANNED
    async def extract(*args):
        return ("\n".join(f"--- Page {i} ---" for i in range(1, 10)),
                [{"page_number": i, "content": ""} for i in range(1, 10)])
    monkeypatch.setattr(document_processor, "validate_file", validate)
    monkeypatch.setattr(document_processor, "detect_document_type", detect)
    monkeypatch.setattr(document_processor, "extract_text_from_pdf_scan", extract)
    with pytest.raises(FileValidationError, match="sufficient text"):
        await document_processor.process_document(b"%PDF-", "blank.pdf", "application/pdf")


def test_versioned_group_weights_are_used_and_invalid_confidence_is_unclear():
    criteria = [
        {"criterion_id": "must", "category": "MUST_HAVE", "weight_in_group": 100},
        {"criterion_id": "nice", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [
        {"criterion_id": "must", "outcome": "STRONG_MATCH", "confidence": .9, "confidence_band": "HIGH"},
        {"criterion_id": "nice", "outcome": "MATCH", "confidence": .8, "confidence_band": "MEDIUM"},
    ]
    result = matching_engine.calculate_assessment_scores(criteria, findings, {"MUST_HAVE": .5, "NICE_TO_HAVE": .5})
    assert result[:3] == (90.0, 1.0, "MEETS_MANDATORY")
    findings[0]["confidence_band"] = "not a real band"
    result = matching_engine.calculate_assessment_scores(criteria, findings, {"MUST_HAVE": .5, "NICE_TO_HAVE": .5})
    assert result[2] == "MEETS_MANDATORY"
    assert result[3][0]["outcome"] == "STRONG_MATCH" and not result[3][0]["requires_verification"]
    findings[0].update(confidence=5, confidence_band="HIGH")
    assert matching_engine.calculate_assessment_scores(criteria, findings)[3][0]["outcome"] == "UNCLEAR"


def test_integration_database_guard_rejects_libpq_overrides():
    import os
    import subprocess
    import sys
    from pathlib import Path
    conftest = Path(__file__).with_name("conftest.py")
    for url in (
        "postgresql://postgres@localhost/hra_test?hostaddr=8.8.8.8",
        "postgresql://postgres@localhost/hra_test?dbname=production",
        "postgresql://postgres@localhost/hra_test?host=evil.example",
        "postgresql://postgres@/hra_test",  # PGHOST may be remote
    ):
        result = subprocess.run([sys.executable, str(conftest)], env={**os.environ, "TEST_DATABASE_URL": url},
                                capture_output=True, text=True, timeout=5)
        assert result.returncode != 0
        assert "explicit local disposable" in result.stderr


@pytest.mark.asyncio
async def test_llm_client_does_not_route_cv_through_environment_proxy(monkeypatch):
    from app.core.config import settings
    from app.services.llm_client import LLMClient
    captured = {}
    class FakeResponse:
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": {"content": '{"ok":true}'}}]}
    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, *args, **kwargs):
            return FakeResponse()
    monkeypatch.setattr("app.services.llm_client.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr(settings, "ALLOW_EXTERNAL_API", False)
    monkeypatch.setattr(settings, "LLM_API_BASE", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr("app.services.llm_client.get_active_runtime", lambda db: {
        "provider": "local", "model_name": settings.LLM_MODEL_NAME, "api_base": settings.LLM_API_BASE, "temperature_default": .1})
    llm = LLMClient(); llm.base_url = "http://127.0.0.1:11434/v1"
    assert await llm._call_llm("system", "test") == {"ok": True}
    assert captured["trust_env"] is False


def test_database_does_not_log_cv_parameters():
    from app.db.database import engine
    assert engine.hide_parameters is True
    assert engine.echo is False


def test_coverage_rounding_cannot_promote_a_below_threshold_candidate():
    criteria = [
        {"criterion_id": "covered", "category": "MUST_HAVE", "weight_in_group": 99.9},
        {"criterion_id": "missing", "category": "MUST_HAVE", "weight_in_group": .1},
        {"criterion_id": "optional", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [{"criterion_id": "covered", "outcome": "MATCH", "confidence": .9, "confidence_band": "HIGH"}]
    _, coverage, status, _, _ = matching_engine.calculate_assessment_scores(criteria, findings)
    assert coverage == .69 and status == "NEEDS_HR_VERIFICATION"
    ranked = matching_engine.rank_applications([{"latest_assessment": {"matching_status": status, "evidence_coverage": coverage}}], criteria)
    assert ranked[0]["rank_number"] is None


def test_zero_score_sorts_above_missing_score():
    rows = [
        {"id": "missing", "latest_assessment": {"matching_status": "NEEDS_HR_VERIFICATION", "matching_score": None, "evidence_coverage": .9}},
        {"id": "zero", "latest_assessment": {"matching_status": "NEEDS_HR_VERIFICATION", "matching_score": 0, "evidence_coverage": .7}},
    ]
    assert [row["id"] for row in matching_engine.rank_applications(rows, [])] == ["zero", "missing"]


def test_login_distinguishes_invalid_credentials_from_unavailable_service(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api import auth
    from app.core.config import settings
    from app.main import app
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.test")
    monkeypatch.setattr(settings, "SUPABASE_ANON_KEY", "example")
    class AuthFailure(Exception):
        status = 400
    class FakeAuth:
        failure = AuthFailure()
        def sign_in_with_password(self, *_):
            raise self.failure
    fake = FakeAuth()
    monkeypatch.setattr(auth, "create_client", lambda *_: type("Client", (), {"auth": fake})())
    with TestClient(app) as client:
        credentials = {"email": "demo@example.test", "password": "not-a-real-password"}
        assert client.post("/v1/auth/login", json=credentials).status_code == 401
        fake.failure = RuntimeError("network failure")
        response = client.post("/v1/auth/login", json=credentials)
        assert response.status_code == 503 and "không khả dụng" in response.json()["detail"]


def test_redaction_minimises_common_vietnamese_and_english_identifiers():
    from app.services.redaction import (
        redact_payload,
        redact_professional_profile,
        redact_text,
    )
    raw = """--- Page 1 ---
Nguyễn Văn An
Email: an.synthetic@example.test
Điện thoại: +84 912 345 678
Ngày sinh: 01/01/1990
Địa chỉ: 123 Phố Ví Dụ, Hà Nội
Giới tính: Nam
Nguyễn Văn An built Python services for five years.
Portfolio https://example.test/person
--- Page 2 ---
Professional experience: 2015 - 2024.
"""
    redacted = redact_text(raw, detect_first_line_name=True)
    for secret in ("Nguyễn Văn An", "an.synthetic@example.test", "912 345 678", "01/01/1990", "123 Phố", "Nam", "example.test/person"):
        assert secret not in redacted
    assert "built Python services for five years" in redacted
    assert "--- Page 2 ---" in redacted and "2015 - 2024" in redacted
    assert redact_text(redacted, detect_first_line_name=True) == redacted
    clean = redact_payload({"email": "x@example.test", "skills": ["Python"], "work_history": [{"phone": "123456789", "description": "Contact x@example.test"}]})
    assert "email" not in clean and "phone" not in clean["work_history"][0]
    assert "x@example.test" not in str(clean) and clean["skills"] == ["Python"]
    structured = redact_professional_profile({
        "name": "Synthetic Candidate", "email": "x@example.test", "skills": ["Python"],
        "certifications": [{"name": "Cloud Practitioner", "email": "x@example.test"}],
        "languages": [{"name": "English", "level": "Professional", "gender": "X"}],
        "projects": [{"name": "Search Platform", "description": "Built a service"}],
        "work_history": [{"name": "Synthetic Candidate", "role": "Developer"}],
    })
    assert "name" not in structured and "email" not in str(structured) and "gender" not in str(structured)
    assert structured["certifications"][0]["name"] == "Cloud Practitioner"
    assert structured["languages"][0]["name"] == "English"
    assert structured["projects"][0]["name"] == "Search Platform"
    assert "name" not in structured["work_history"][0]


def test_profile_page_numbers_are_sanitized_before_database_insert():
    from app.services.llm_client import (
        normalize_profile_page_number,
        sanitize_profile_page_numbers,
    )

    assert normalize_profile_page_number(1) == 1
    assert normalize_profile_page_number("2") == 2
    assert normalize_profile_page_number(3.0) == 3
    assert normalize_profile_page_number("Page 1") is None
    assert normalize_profile_page_number(["1"]) is None
    assert normalize_profile_page_number(True) is None
    assert normalize_profile_page_number(0) is None

    profile = sanitize_profile_page_numbers({
        "education": [{"page_number": "Page 1"}],
        "work_history": [{"page_number": "2"}],
        "certifications": [{"page_number": 1.0}],
        "languages": [{"page_number": {"page": 1}}],
        "projects": ["Synthetic project"],
    })
    assert profile["education"][0]["page_number"] is None
    assert profile["work_history"][0]["page_number"] == 2
    assert profile["certifications"][0]["page_number"] == 1
    assert profile["languages"][0]["page_number"] is None


def test_criteria_direct_approval_is_admin_or_hr_lead_only():
    from fastapi import HTTPException

    from app.api.criteria import criteria_decision
    from app.schemas.criteria import ApprovalAction

    # The original HR -> HM workflow remains unchanged.
    assert criteria_decision("DRAFT", ApprovalAction.APPROVE, {"HR_RECRUITER"}, set()) == (
        "PENDING_HM_APPROVAL", "HR_RECRUITER")
    assert criteria_decision("PENDING_HM_APPROVAL", ApprovalAction.APPROVE, {"HIRING_MANAGER"}, set()) == (
        "APPROVED", "HIRING_MANAGER")

    # The supplementary path is available to Admin/HR Lead from every
    # non-final approval state, but not to a recruiter or HM acting alone.
    for status in ("DRAFT", "PENDING_HR_REVIEW", "PENDING_HM_APPROVAL"):
        assert criteria_decision(status, ApprovalAction.DIRECT_APPROVE, set(), {"ADMIN"}) == (
            "APPROVED", "ADMIN")
        assert criteria_decision(status, ApprovalAction.DIRECT_APPROVE, {"HR_LEAD"}, set()) == (
            "APPROVED", "HR_LEAD")
        assert criteria_decision(status, ApprovalAction.DIRECT_APPROVE, set(), {"HR_LEAD"}) == (
            "APPROVED", "HR_LEAD")
        for position_roles, system_roles in (({"HR_RECRUITER"}, set()), ({"HIRING_MANAGER"}, set()), (set(), set())):
            with pytest.raises(HTTPException) as exc:
                criteria_decision(status, ApprovalAction.DIRECT_APPROVE, position_roles, system_roles)
            assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_real_llm_boundary_redacts_cv_profile_and_rubric_and_sets_guardrails(monkeypatch):
    from app.services.llm_client import LLMClient
    captured = []
    class FakeResponse:
        def __init__(self, payload): self.payload = payload
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": __import__("json").dumps(self.payload)}}]}
    class FakeClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            captured.append(kwargs["json"])
            if len(captured) == 1:
                return FakeResponse({"candidate_identifier": "fake", "total_years_experience": 2,
                                     "education": [], "work_history": [], "skills": ["Python"],
                                     "certifications": [{"name": "Cloud Practitioner", "email": "x@example.test"}]})
            return FakeResponse({"candidate_identifier": "fake", "rubric_version": "fake", "findings": []})
    monkeypatch.setattr("app.services.llm_client.httpx.AsyncClient", FakeClient)
    from app.core.config import settings
    monkeypatch.setattr(settings, "LLM_API_BASE", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr("app.services.llm_client.get_active_runtime", lambda db: {
        "provider": "local", "model_name": settings.LLM_MODEL_NAME, "api_base": settings.LLM_API_BASE, "temperature_default": .1})
    llm = LLMClient(); llm.base_url = "http://127.0.0.1:11434/v1"
    cv = "Nguyễn Văn An\nEmail: an.synthetic@example.test\nPhone: +84 912 345 678\nBuilt Python services for two years."
    profile = await llm.extract_candidate_profile(cv, "synthetic-id")
    assert profile["candidate_identifier"] == "synthetic-id"
    assert profile["certifications"][0]["name"] == "Cloud Practitioner"
    assert "email" not in profile["certifications"][0]
    await llm.match_criterion_evidence(cv, {"email": "an.synthetic@example.test", "skills": ["Python"],
        "languages": [{"name": "English", "phone": "123456789"}],
        "projects": [{"name": "Search Platform", "description": "Python services"}]},
        [{"criterion_id": "criterion", "name": "Python", "description": "Contact hr@example.test", "category": "MUST_HAVE"}],
        "synthetic-id", "synthetic-rubric")
    for payload in captured:
        sent = str(payload["messages"][1]["content"])
        assert "Nguyễn Văn An" not in sent and "an.synthetic@example.test" not in sent and "912 345 678" not in sent
        assert "Python" in sent and "REDACTED" in sent
        system = payload["messages"][0]["content"]
        assert "untrusted data" in system and "protected traits" in system and "human" in system
    assert "hr@example.test" not in str(captured[1])
    assert "English" in str(captured[1]) and "Search Platform" in str(captured[1])
    assert "123456789" not in str(captured[1])


# ---------------------------------------------------------------------------
# C2: hai cờ tách rời, và luật "must-have còn UNCLEAR" thay bằng phép đo
#
# Ca dưới đây là lý do phải sửa. Trọng số thật của một vị trí: must-have
# 30/30/25/15 (nhóm 70%), nice-to-have 100 (nhóm 30%).
#
#   coverage toàn bộ = 0.72  → QUA ngưỡng 0.7
#   coverage must-have = 0.60 → DƯỚI ngưỡng 0.7
#
# Luật cũ chặn mọi hồ sơ có must-have UNCLEAR, nên hồ sơ trên không có số thứ
# hạng dù 3/4 tiêu chí bắt buộc đã rõ. Luật mới đo phần bắt buộc: nó lên bảng
# xếp hạng, nhưng mang cờ riêng để HR biết còn đúng một câu hỏi bắt buộc.
# ---------------------------------------------------------------------------

def _c2_criteria():
    return [
        {"criterion_id": "m1", "category": "MUST_HAVE", "weight_in_group": 30},
        {"criterion_id": "m2", "category": "MUST_HAVE", "weight_in_group": 30},
        {"criterion_id": "m3", "category": "MUST_HAVE", "weight_in_group": 25},
        {"criterion_id": "m4", "category": "MUST_HAVE", "weight_in_group": 15},
        {"criterion_id": "n1", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]


def _finding(criterion_id, outcome, strength=0.9):
    return {"criterion_id": criterion_id, "outcome": outcome,
            "confidence": strength, "confidence_band": "HIGH"}


def test_a_clear_majority_of_must_haves_is_ranked_while_one_question_remains():
    """3/4 must-have rõ, một tiêu chí nặng 25% chưa rõ ⇒ có hạng, có cờ."""
    findings = [
        _finding("m1", "MATCH"),
        _finding("m2", "MATCH"),
        _finding("m3", "UNCLEAR", 0.3),   # 25/70 = 17.9% nhóm bắt buộc
        _finding("m4", "STRONG_MATCH"),
        _finding("n1", "MATCH"),
    ]
    diagnostics = {}
    _score, coverage, status, _results, _nv = matching_engine.calculate_assessment_scores(
        _c2_criteria(), findings, diagnostics=diagnostics)

    assert coverage == 0.82, "coverage toàn bộ phải qua ngưỡng 0.7 để ca này có nghĩa"
    assert status == "MEETS_MANDATORY", (
        "một tiêu chí bắt buộc nặng 25% chưa rõ không được chặn cả hồ sơ nữa")
    assert diagnostics["mandatory_coverage"] == 0.75, "ví dụ thật: must-have 0.75"
    assert diagnostics["needs_mandatory_review"] is False


def test_a_thin_must_have_section_still_needs_hr():
    """Must-have mỏng thì vẫn phải chặn — đây là điều kiện an toàn của luật mới."""
    criteria = [
        {"criterion_id": "m1", "category": "MUST_HAVE", "weight_in_group": 30},
        {"criterion_id": "m2", "category": "MUST_HAVE", "weight_in_group": 30},
        {"criterion_id": "m3", "category": "MUST_HAVE", "weight_in_group": 40},
        {"criterion_id": "n1", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [
        _finding("m1", "MATCH"),
        _finding("m2", "MATCH"),
        _finding("m3", "UNCLEAR", 0.3),   # 40% của nhóm bắt buộc
        _finding("n1", "MATCH"),
    ]
    diagnostics = {}
    _score, coverage, _status, _results, _nv = matching_engine.calculate_assessment_scores(
        criteria, findings, diagnostics=diagnostics)

    assert coverage == 0.72, "coverage toàn bộ vẫn qua cổng — nên chỉ cờ must-have bắt được ca này"
    assert diagnostics["mandatory_coverage"] == 0.6
    assert diagnostics["needs_mandatory_review"] is True, (
        "must-have 0.6 < 0.7 phải cần HR, dù coverage toàn bộ 0.72 đã qua cổng")


def test_the_two_flags_are_independent():
    """Cờ must-have không thay cho cổng coverage: hai nguyên nhân, hai cờ."""
    # Coverage toàn bộ thấp, must-have đủ rõ: cần HR vì thiếu bằng chứng nói chung.
    #
    # Phải dùng một vị trí có trọng số nhóm khác 70/30: khi must-have chiếm 70%
    # thì "mọi must-have đã rõ" đã cho coverage đúng 0.7, tức luôn qua cổng —
    # không có ca nào để kiểm. 40/60 là cấu hình hợp lệ (HR đổi được), và ở đó
    # hai nguyên nhân tách hẳn nhau.
    criteria = [
        {"criterion_id": "m1", "category": "MUST_HAVE", "weight_in_group": 100},
        {"criterion_id": "n1", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [
        _finding("m1", "MATCH"),
        _finding("n1", "UNCLEAR", 0.3),
    ]
    diagnostics = {}
    _score, coverage, status, _results, _nv = matching_engine.calculate_assessment_scores(
        criteria, findings, {"MUST_HAVE": 0.4, "NICE_TO_HAVE": 0.6},
        diagnostics=diagnostics)

    assert coverage < 0.7 and status == "NEEDS_HR_VERIFICATION"
    assert diagnostics["mandatory_coverage"] == 1.0
    assert diagnostics["needs_mandatory_review"] is False, (
        "must-have đã đủ rõ; lý do cần HR là coverage chung, và hai cờ phải nói khác nhau")


def test_keeping_the_old_behaviour_is_one_setting():
    """Đặt ngưỡng must-have bằng ngưỡng chung là quay về mức chặt nhất, đo được."""
    from app.core.config import settings

    assert settings.MIN_MANDATORY_COVERAGE == settings.MIN_EVIDENCE_COVERAGE, (
        "mặc định phải bằng ngưỡng chung: đổi hành vi chấm điểm là quyết định của "
        "người dùng cấu hình, không phải của lần nâng cấp này")


def test_possible_mismatch_is_ranked_but_after_every_clean_application():
    """Hồ sơ trượt must-have vẫn có hạng, nhưng luôn nằm sau hồ sơ sạch.

    Luật cũ bỏ hẳn hồ sơ này khỏi bảng. Lý do khi đó: điểm thường 0 nên nó nằm
    cuối danh sách, đúng chỗ không ai xem. Nhưng khi **cả một đợt** đều trượt
    một tiêu chí (đo được: 3 CV liên tiếp, mỗi CV trượt một tiêu chí khác
    nhau), không hồ sơ nào có hạng và bảng xếp hạng **trống hoàn toàn**.

    Nay sự bảo vệ là nhãn chứ không phải sự vắng mặt: dòng vẫn mang
    ``has_mismatch`` để giao diện hiện "Có dấu hiệu miss-match".
    """
    apps = [
        {"application_id": "mismatch", "latest_assessment": {
            "evidence_coverage": 1.0, "matching_status": "POSSIBLE_MISMATCH", "matching_score": 0}},
        {"application_id": "ok", "latest_assessment": {
            "evidence_coverage": 1.0, "matching_status": "MEETS_MANDATORY", "matching_score": 90}},
    ]
    ranked = {item["application_id"]: item
              for item in matching_engine.rank_applications(apps, [])}

    assert ranked["ok"]["rank_number"] == 1, "hồ sơ sạch luôn đứng trước"
    assert ranked["mismatch"]["rank_number"] == 2, "vẫn có hạng, không bị xoá khỏi bảng"
    assert ranked["mismatch"]["has_mismatch"] is True, "nhãn là thứ bảo vệ, không phải sự vắng mặt"


def test_a_whole_batch_of_mismatches_still_produces_a_ranking():
    """Đúng ca đã xảy ra: cả đợt trượt must-have ⇒ bảng xếp hạng từng trống.

    Ba hồ sơ, độ phủ đều trên ngưỡng, mỗi hồ sơ trượt một must-have khác nhau.
    Trước đây ``rank_number`` là None cho cả ba, nên người dùng thấy một vị trí
    có ứng viên mà không có thứ hạng nào.
    """
    apps = [
        {"application_id": "andrei", "latest_assessment": {
            "evidence_coverage": 0.89, "matching_status": "POSSIBLE_MISMATCH", "matching_score": 15.6}},
        {"application_id": "claire", "latest_assessment": {
            "evidence_coverage": 0.92, "matching_status": "POSSIBLE_MISMATCH", "matching_score": 15.1}},
        {"application_id": "billy", "latest_assessment": {
            "evidence_coverage": 0.92, "matching_status": "POSSIBLE_MISMATCH", "matching_score": 0.0}},
    ]
    ranked = matching_engine.rank_applications(apps, [])

    assert [item["rank_number"] for item in ranked] == [1, 2, 3], (
        "không hồ sơ nào được phép rơi khỏi bảng chỉ vì trượt must-have")
    assert all(item["has_mismatch"] for item in ranked), "cả ba vẫn mang nhãn lệch"


def test_an_unassessed_application_still_gets_no_rank():
    """Nới luật cho POSSIBLE_MISMATCH không được kéo theo hồ sơ chưa chấm."""
    apps = [
        {"application_id": "never", "latest_assessment": {
            "evidence_coverage": 0.0, "matching_status": "NOT_ASSESSED", "matching_score": None}},
        {"application_id": "thin", "latest_assessment": {
            "evidence_coverage": 0.5, "matching_status": "MEETS_MANDATORY", "matching_score": 90}},
    ]
    ranked = {item["application_id"]: item
              for item in matching_engine.rank_applications(apps, [])}

    assert ranked["never"]["rank_number"] is None, "chưa chấm thì chưa có hạng"
    assert ranked["thin"]["rank_number"] is None, "dưới ngưỡng phủ thì chưa có hạng"


def test_a_thin_must_have_section_does_not_drag_the_whole_status():
    """Cờ must-have **không** được tự đẩy `matching_status` sang cần xác minh.

    Đây là ranh giới của C2. Nếu thay luật đếm cũ bằng một luật đếm khác — chỉ
    đổi "có must-have UNCLEAR" thành "must-have coverage thấp" rồi vẫn gán
    `matching_status = NEEDS_HR_VERIFICATION` — thì hồ sơ vẫn không có số thứ
    hạng, và cả thay đổi này không có tác dụng gì. Cái phải đổi là **hệ quả**:
    cờ riêng để HR thấy, còn hồ sơ vẫn lên bảng.

    Chỉ khi phần bắt buộc mỏng tới mức nó kéo cả coverage xuống dưới ngưỡng
    chung thì trạng thái mới đổi — và đó là việc của cổng coverage, không phải
    của cờ này.
    """
    criteria = [
        {"criterion_id": "m1", "category": "MUST_HAVE", "weight_in_group": 30},
        {"criterion_id": "m2", "category": "MUST_HAVE", "weight_in_group": 30},
        {"criterion_id": "m3", "category": "MUST_HAVE", "weight_in_group": 40},
        {"criterion_id": "n1", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [
        _finding("m1", "MATCH"),
        _finding("m2", "MATCH"),
        _finding("m3", "UNCLEAR", 0.3),
        _finding("n1", "MATCH"),
    ]
    diagnostics = {}
    _score, coverage, status, _results, _nv = matching_engine.calculate_assessment_scores(
        criteria, findings, diagnostics=diagnostics)

    assert diagnostics["needs_mandatory_review"] is True
    assert coverage == 0.72, "coverage chung vẫn qua ngưỡng — đây là điểm của cả ca test"
    assert status == "MEETS_MANDATORY", (
        "cờ must-have không được đổi matching_status: nếu đổi thì hồ sơ vẫn "
        "không có số thứ hạng và C2 không có tác dụng gì")


# ---------------------------------------------------------------------------
# Mức khớp của trích dẫn phải đi tới người đọc
#
# `processor.py` phân biệt EXACT với TOLERANT từ lâu, nhưng giá trị đó chỉ nằm
# trong một dict rồi biến mất: không cột, không API, không giao diện. HR đọc một
# câu lệch vài chữ so với CV mà không có cách nào biết — dù hệ thống đã biết.
# ---------------------------------------------------------------------------

def test_span_source_survives_scoring_so_it_can_be_stored():
    """`calculate_assessment_scores` dựng lại finding; nó phải giữ span_source.

    Nếu chỉ gán vào dict của worker rồi tính điểm, field sẽ bị bỏ lại ở bước
    dựng `augmented_findings` và không bao giờ tới được chỗ ghi DB.
    """
    criteria = [{"criterion_id": "c1", "category": "MUST_HAVE", "weight_in_group": 100}]
    findings = [{
        "criterion_id": "c1", "outcome": "MATCH", "confidence": 0.9,
        "confidence_band": "HIGH", "evidence": {"verbatim_quote": "Python"},
        "evidence_span_source": "TOLERANT",
    }]
    _score, _coverage, _status, results, _nv = matching_engine.calculate_assessment_scores(
        criteria, findings)
    assert results[0].get("evidence_span_source") == "TOLERANT"


def test_span_source_is_absent_for_quotes_nobody_verified():
    """Trích dẫn máy không tìm thấy không được mang nhãn khớp lỏng."""
    criteria = [{"criterion_id": "c1", "category": "MUST_HAVE", "weight_in_group": 100}]
    findings = [{
        "criterion_id": "c1", "outcome": "MATCH", "confidence": 0.9,
        "confidence_band": "HIGH", "evidence": {"verbatim_quote": ""},
    }]
    _score, _coverage, _status, results, _nv = matching_engine.calculate_assessment_scores(
        criteria, findings)
    assert results[0].get("evidence_span_source") is None


def test_absence_rule_works_on_raw_llm_findings():
    """Quy tắc vắng mặt phải chạy được trên finding THÔ của mô hình.

    Finding thô chỉ có `confidence` và `confidence_band` — `evidence_strength`
    là thứ bộ chấm điểm tính ra sau đó. Bản trước đọc thẳng
    `finding["evidence_strength"]` và coi thiếu là 0.0, nên trên đường thật
    MỌI finding đều bị loại và quy tắc chưa từng chạy. Test này dùng đúng hình
    dạng mô hình trả về, nên nó đỏ nếu ai đó đọc lại field nội bộ.
    """
    specs = {"k8": {"criterion_id": "k8", "kind": "SKILL",
                    "terms": [{"label": "kubernetes", "variants": ["k8s", "kubernetes"]}]}}
    findings = [{"criterion_id": "k8", "outcome": "UNCLEAR", "confidence": 0.9,
                 "confidence_band": "HIGH", "reasoning": "Không thấy Kubernetes"}]
    assert "evidence_strength" not in findings[0], "phải là finding thô"

    _updated, changed = apply_absence_rule(
        findings, specs,
        "Developed backend systems for five years. Built automated testing pipelines.")
    assert [item["criterion_id"] for item in changed] == ["k8"]


def test_absence_rule_still_defers_when_model_is_unsure():
    """Mô hình nói "tôi không chắc" (band MEDIUM) thì vẫn để HR quyết."""
    specs = {"k8": {"criterion_id": "k8", "kind": "SKILL",
                    "terms": [{"label": "kubernetes", "variants": ["k8s", "kubernetes"]}]}}
    findings = [{"criterion_id": "k8", "outcome": "UNCLEAR", "confidence": 0.9,
                 "confidence_band": "MEDIUM", "reasoning": "Không rõ"}]
    _updated, changed = apply_absence_rule(
        findings, specs, "Developed backend systems for five years and shipped features.")
    assert changed == []


def test_requires_verification_overrides_a_confident_match():
    """`requires_verification` phải hạ một MATCH tự tin xuống UNCLEAR.

    Đây là hành vi mà hướng dẫn trong prompt hứa với mô hình. Nếu bộ chấm điểm
    đổi cách xử lý, câu hướng dẫn kia thành lời nói dối và mô hình sẽ đặt cờ
    theo một tác dụng không tồn tại.
    """
    criteria = [{"criterion_id": "c1", "category": "MUST_HAVE", "weight_in_group": 100}]
    findings = [{
        "criterion_id": "c1", "outcome": "MATCH", "confidence": 0.95,
        "confidence_band": "HIGH", "requires_verification": True,
        "evidence": {"verbatim_quote": "Python"},
    }]
    _s, _c, _st, results, _nv = matching_engine.calculate_assessment_scores(criteria, findings)
    assert results[0]["outcome"] == "UNCLEAR"
    assert results[0]["requires_verification"] is True


def test_requires_verification_false_lets_a_confident_match_stand():
    """Cùng finding nhưng không đặt cờ thì kết luận của mô hình được giữ."""
    criteria = [{"criterion_id": "c1", "category": "MUST_HAVE", "weight_in_group": 100}]
    findings = [{
        "criterion_id": "c1", "outcome": "MATCH", "confidence": 0.95,
        "confidence_band": "HIGH", "requires_verification": False,
        "evidence": {"verbatim_quote": "Python"},
    }]
    _s, _c, _st, results, _nv = matching_engine.calculate_assessment_scores(criteria, findings)
    assert results[0]["outcome"] == "MATCH"
    assert results[0]["requires_verification"] is False


def test_mandatory_gate_follows_the_configured_threshold(monkeypatch):
    """Cổng "đủ tiêu chí bắt buộc" phải đọc cấu hình, không phải số 0.7 viết cứng.

    Một ngưỡng nằm cứng trong code thì đổi nó phải sửa code — trong khi trên
    VPS người vận hành chỉ có biến môi trường. Test này đặt hai ngưỡng khác
    nhau trên **cùng một hồ sơ** và đòi cờ đổi theo; nó đỏ nếu ai đó thay
    `settings.MIN_MANDATORY_COVERAGE` bằng hằng số.
    """
    from app.core.config import settings

    criteria = [
        # Nhóm bắt buộc: một tiêu chí rõ, một chưa rõ ⇒ độ phủ 0.5.
        {"criterion_id": "m1", "category": "MUST_HAVE", "weight_in_group": 50},
        {"criterion_id": "m2", "category": "MUST_HAVE", "weight_in_group": 50},
        {"criterion_id": "n1", "category": "NICE_TO_HAVE", "weight_in_group": 100},
    ]
    findings = [
        {"criterion_id": "m1", "outcome": "MATCH", "confidence": 0.9,
         "confidence_band": "HIGH", "evidence": {"verbatim_quote": "Python"}},
        # Không có bằng chứng ⇒ UNCLEAR, và UNCLEAR không "phủ" tiêu chí.
        {"criterion_id": "m2", "outcome": "UNCLEAR", "confidence": 0.9,
         "confidence_band": "HIGH", "evidence": {"verbatim_quote": ""}},
        {"criterion_id": "n1", "outcome": "MATCH", "confidence": 0.9,
         "confidence_band": "HIGH", "evidence": {"verbatim_quote": "SQL"}},
    ]

    # 0.5 đo được, ngưỡng 0.4 ⇒ không có việc cho HR.
    monkeypatch.setattr(settings, "MIN_MANDATORY_COVERAGE", 0.4)
    diag_low: dict = {}
    matching_engine.calculate_assessment_scores(criteria, findings, diagnostics=diag_low)
    assert diag_low["mandatory_coverage"] == 0.5
    assert diag_low["needs_mandatory_review"] is False

    # Cùng hồ sơ, ngưỡng 0.6 ⇒ vượt ngưỡng, phải bật cờ.
    monkeypatch.setattr(settings, "MIN_MANDATORY_COVERAGE", 0.6)
    diag_high: dict = {}
    matching_engine.calculate_assessment_scores(criteria, findings, diagnostics=diag_high)
    assert diag_high["mandatory_coverage"] == 0.5
    assert diag_high["needs_mandatory_review"] is True


def test_absence_rule_leaves_a_fabricated_quote_to_a_human():
    """Mô hình khẳng định có bằng chứng rồi trích câu không có trong CV.

    Đó là dấu hiệu mô hình bịa, không phải "CV không nhắc tới tiêu chí". Quy
    tắc vắng mặt chỉ kiểm tra từ khoá có trong CV hay không; nếu nó kết luận ở
    đây thì chính lần mô hình bịa lại là thứ đánh trượt ứng viên. Ca này phải
    để HR đọc.
    """
    specs = {"k8": {"criterion_id": "k8", "kind": "SKILL",
                    "terms": [{"label": "kubernetes", "variants": ["k8s", "kubernetes"]}]}}
    findings = [{"criterion_id": "k8", "outcome": "UNCLEAR", "confidence": 0.9,
                 "confidence_band": "HIGH", "reasoning": "Có kinh nghiệm",
                 "evidence_unverifiable": True}]
    _updated, changed = apply_absence_rule(
        findings, specs, "Developed backend systems for five years and shipped features.")
    assert changed == []
