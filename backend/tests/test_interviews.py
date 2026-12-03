"""Interview Coordination, panelist conflict checks, RFC 5545 .ics export & AI Prep Brief."""

import os
from uuid import uuid4
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.db.database import engine
from app.services.candidates.interview_calendar import build_ics, build_prep_brief, format_vn_slot

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to a disposable local migrated *_test database",
)

if os.environ.get("TEST_DATABASE_URL"):
    from test_phase1_integration import client, headers, seed  # noqa: F401


def test_calendar_ics_and_prep_brief_helpers_are_pii_free_and_ordered():
    start = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)  # 09:00 GMT+7
    end = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)  # 10:00 GMT+7
    assert format_vn_slot(start, end) == "09:00 - 10:00, 01/12/2026 (GMT+7)"
    ics = build_ics(
        session_id="sess-1",
        position_code="REQ-IT-101",
        position_title="Backend Engineer",
        round_no=1,
        title="Phỏng vấn kỹ thuật",
        starts_at=start,
        ends_at=end,
        fmt="ONLINE",
        location_or_link="https://meet.vinuni.edu.vn/room-1",
    ).decode("utf-8")
    assert "BEGIN:VCALENDAR" in ics and "DTSTART:20261201T020000Z" in ics and "DTEND:20261201T030000Z" in ics
    assert "REQ-IT-101" in ics and "https://meet.vinuni.edu.vn/room-1" in ics

    brief = build_prep_brief(
        [
            {
                "criterion_id": "c1",
                "criterion_name": "Python",
                "category": "MUST_HAVE",
                "outcome": "STRONG_MATCH",
                "requires_verification": False,
                "quote": "5 years Python",
                "page_number": 1,
            },
            {
                "criterion_id": "c2",
                "criterion_name": "Kubernetes",
                "category": "NICE_TO_HAVE",
                "outcome": "UNCLEAR",
                "requires_verification": False,
                "quote": None,
                "page_number": None,
            },
            {
                "criterion_id": "c3",
                "criterion_name": "PostgreSQL",
                "category": "MUST_HAVE",
                "outcome": "UNCLEAR",
                "requires_verification": True,
                "quote": "Worked with SQL",
                "page_number": 2,
            },
        ]
    )
    assert brief["probe_count"] == 2 and brief["strength_count"] == 1
    assert brief["probe_points"][0]["criterion_name"] == "PostgreSQL"  # MUST_HAVE high priority first
    assert brief["strengths"][0]["criterion_name"] == "Python"


def test_schedule_conflict_detection_rbac_ics_and_status_update(client, seed):
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE app_private.positions SET position_code = 'REQ-IT-888', title = 'AI Engineer' WHERE position_id = :p"
            ),
            {"p": seed["pos"]},
        )
        # Add a second application in pos so we can test panelist conflict across candidates.
        app2 = conn.execute(
            text("""
            INSERT INTO app_private.applications (position_id, application_status, source_code)
            VALUES (:p, 'SHORTLIST', 'MANUAL') RETURNING application_id
        """),
            {"p": seed["pos"]},
        ).scalar_one()

    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=2, minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=1)
    payload = {
        "round_no": 1,
        "title": "Phỏng vấn vòng 1",
        "starts_at": start.isoformat(),
        "ends_at": end.isoformat(),
        "format": "ONLINE",
        "location_or_link": "https://teams.microsoft.com/l/meetup-join/demo",
        "panelists": [{"user_id": seed["hm"], "panel_role": "LEAD_INTERVIEWER"}],
    }

    # Hiring Manager and unrelated HR cannot schedule.
    assert (
        client.post(f"/v1/interviews/applications/{seed['app']}", headers=headers(seed["hm"]), json=payload).status_code
        == 403
    )
    assert (
        client.post(
            f"/v1/interviews/applications/{seed['app']}", headers=headers(seed["hr2"]), json=payload
        ).status_code
        == 403
    )

    # Position HR schedules round 1.
    created = client.post(f"/v1/interviews/applications/{seed['app']}", headers=headers(seed["hr"]), json=payload)
    assert created.status_code == 201, created.text
    sid = created.json()["session_id"]
    assert created.json()["round_no"] == 1 and len(created.json()["panelists"]) == 1

    # Duplicate active round 1 on the same application -> 409.
    dup = client.post(
        f"/v1/interviews/applications/{seed['app']}",
        headers=headers(seed["hr"]),
        json={
            **payload,
            "starts_at": (start + timedelta(hours=3)).isoformat(),
            "ends_at": (end + timedelta(hours=3)).isoformat(),
        },
    )
    assert dup.status_code == 409

    # Overlapping panelist on another application -> 409 with structured conflict details (no candidate PII).
    conflict = client.post(f"/v1/interviews/applications/{app2}", headers=headers(seed["hr"]), json=payload)
    assert conflict.status_code == 409
    assert isinstance(conflict.json()["detail"], dict) and len(conflict.json()["detail"]["conflicts"]) == 1

    # Explicit allow_conflict=True succeeds.
    forced = client.post(
        f"/v1/interviews/applications/{app2}", headers=headers(seed["hr"]), json={**payload, "allow_conflict": True}
    )
    assert forced.status_code == 201 and len(forced.json()["conflicts"]) == 1

    # HM (panelist) sees the interview in /my-schedule and can download .ics; unrelated hr2 sees nothing and gets 403 on .ics.
    hm_sched = client.get(
        "/v1/interviews/my-schedule",
        headers=headers(seed["hm"]),
        params={"from_date": (start - timedelta(days=1)).isoformat(), "to_date": (end + timedelta(days=1)).isoformat()},
    )
    assert hm_sched.status_code == 200 and any(item["session_id"] == sid for item in hm_sched.json()["items"])
    hr2_sched = client.get(
        "/v1/interviews/my-schedule",
        headers=headers(seed["hr2"]),
        params={"from_date": (start - timedelta(days=1)).isoformat(), "to_date": (end + timedelta(days=1)).isoformat()},
    )
    assert hr2_sched.status_code == 200 and hr2_sched.json()["items"] == []

    ics_ok = client.get(f"/v1/interviews/{sid}/calendar.ics", headers=headers(seed["hm"]))
    assert ics_ok.status_code == 200 and "BEGIN:VEVENT" in ics_ok.text
    assert "interview-REQ-IT-888-round-1.ics" in ics_ok.headers["content-disposition"]
    assert client.get(f"/v1/interviews/{sid}/calendar.ics", headers=headers(seed["hr2"])).status_code == 403

    # HR marks session COMPLETED.
    upd = client.patch(f"/v1/interviews/{sid}", headers=headers(seed["hr"]), json={"session_status": "COMPLETED"})
    assert upd.status_code == 200 and upd.json()["session_status"] == "COMPLETED"


def test_panelist_must_be_active_and_position_eligible_and_prep_brief_queries_evidence(client, seed):
    from uuid import uuid4
    from test_hr_analytics import _assessed_application

    app_id = _assessed_application(seed, "NEEDS_HR_VERIFICATION", "Brief Candidate")
    with engine.begin() as conn:
        aid = conn.execute(
            text("SELECT assessment_id FROM app_private.assessment_runs WHERE application_id = :a"),
            {"a": app_id},
        ).scalar_one()
        cid = conn.execute(
            text("SELECT criterion_id FROM app_private.criteria_items WHERE criteria_version_id = :cv LIMIT 1"),
            {"cv": seed["cv"]},
        ).scalar_one_or_none()
        if not cid:
            cid = str(uuid4())
            conn.execute(
                text("""
                INSERT INTO app_private.criteria_items
                    (criterion_id, criteria_version_id, name, description, category, weight_in_group, display_order)
                VALUES (:c, :cv, 'System Design', 'Distributed systems', 'MUST_HAVE', 100, 1)
            """),
                {"c": cid, "cv": seed["cv"]},
            )
        rid = conn.execute(
            text("""
            INSERT INTO app_private.criterion_assessment_results
                (assessment_id, criterion_id, outcome, score, confidence, reasoning, requires_hr_verification)
            VALUES (:a, :c, 'UNCLEAR', 40, 0.5, 'Need interview check', TRUE)
            RETURNING result_id
        """),
            {"a": aid, "c": cid},
        ).scalar_one()
        doc_id = conn.execute(
            text("""
            INSERT INTO app_private.application_documents
                (application_id, document_type, bucket, storage_path, original_filename, mime_type, size_bytes, file_processing_status)
            VALUES (:a, 'CV', 'cv', 'test/brief.pdf', 'brief.pdf', 'application/pdf', 1024, 'COMPLETED')
            RETURNING document_id
        """),
            {"a": app_id},
        ).scalar_one()
        conn.execute(
            text("""
            INSERT INTO app_private.evidence_items
                (criterion_result_id, source_document_id, verbatim_quote, page_number, verification_status)
            VALUES (:r, :d, 'Built internal API gateway', 1, 'VERIFIED')
        """),
            {"r": rid, "d": doc_id},
        )

        # Create a disabled user who even has a position assignment — must still be rejected.
        inactive_uid = str(uuid4())
        conn.execute(
            text("""
            INSERT INTO auth.users (id, email) VALUES (:u, :email)
        """),
            {"u": inactive_uid, "email": f"disabled-panelist-{inactive_uid}@example.com"},
        )
        conn.execute(
            text("""
            INSERT INTO app_private.user_profiles (user_id, display_name, account_status)
            VALUES (:u, 'Suspended Reviewer', 'SUSPENDED')
        """),
            {"u": inactive_uid},
        )
        conn.execute(
            text("""
            INSERT INTO app_private.position_assignments (position_id, user_id, position_role)
            VALUES (:p, :u, 'HIRING_MANAGER')
        """),
            {"p": seed["pos"], "u": inactive_uid},
        )

    start = (datetime.now(timezone.utc) + timedelta(days=5)).replace(hour=2, minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=1)
    base = {
        "round_no": 1,
        "title": "Vòng kiểm tra quyền hội đồng",
        "starts_at": start.isoformat(),
        "ends_at": end.isoformat(),
        "format": "ONLINE",
        "location_or_link": "https://meet.vinuni.edu.vn/check",
    }

    # Unrelated active HR (not assigned to this position) -> 400.
    bad_unrelated = client.post(
        f"/v1/interviews/applications/{app_id}",
        headers=headers(seed["hr"]),
        json={**base, "panelists": [{"user_id": seed["hr2"], "panel_role": "INTERVIEWER"}]},
    )
    assert bad_unrelated.status_code == 400

    # Disabled user even with position assignment -> 400.
    bad_inactive = client.post(
        f"/v1/interviews/applications/{app_id}",
        headers=headers(seed["hr"]),
        json={**base, "panelists": [{"user_id": inactive_uid, "panel_role": "INTERVIEWER"}]},
    )
    assert bad_inactive.status_code == 400

    # Eligible active HM on this position succeeds -> 201 (also supports optional prefilled question_notes),
    # and PATCH also rejects ineligible panelists.
    ok = client.post(
        f"/v1/interviews/applications/{app_id}",
        headers=headers(seed["hr"]),
        json={
            **base,
            "panelists": [{"user_id": seed["hm"], "panel_role": "LEAD_INTERVIEWER"}],
            "question_notes": "1. Hỏi sâu về API gateway\x00\r\n2. Hỏi về xử lý lỗi  ",
        },
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["question_notes"] == "1. Hỏi sâu về API gateway\n2. Hỏi về xử lý lỗi"
    sid = ok.json()["session_id"]

    bad_patch = client.patch(
        f"/v1/interviews/{sid}",
        headers=headers(seed["hr"]),
        json={"panelists": [{"user_id": inactive_uid, "panel_role": "OBSERVER"}]},
    )
    assert bad_patch.status_code == 400

    # GET /applications/{app_id} synthesizes the real AI Prep Brief from criterion_assessment_results + evidence_items.
    detail = client.get(f"/v1/interviews/applications/{app_id}", headers=headers(seed["hr"]))
    assert detail.status_code == 200, detail.text
    brief = detail.json()["prep_brief"]
    assert brief["probe_count"] == 1
    assert brief["probe_points"][0]["evidence_quote"] == "Built internal API gateway"
    assert brief["probe_points"][0]["page_number"] == 1


def _row(
    cid, name, outcome, *, category="MUST_HAVE", quote=None, verified=False, page=None, needs_verify=False, signoff=None
):
    return {
        "criterion_id": cid,
        "criterion_name": name,
        "category": category,
        "outcome": outcome,
        "requires_verification": needs_verify,
        "quote": quote,
        "quote_verified": verified,
        "page_number": page,
        "signoff": signoff,
    }


def test_prep_brief_questions_cite_verified_evidence_and_fill_gaps():
    brief = build_prep_brief(
        [
            _row(
                "c1",
                "Strong proficiency in Python",
                "MATCH",
                quote="Engineering: Python, PyTorch, ROS 2",
                verified=True,
                page=1,
            ),
            _row("c2", "Experience with FastAPI", "UNCLEAR"),
            _row(
                "c3",
                "Docker deployment",
                "MATCH",
                category="NICE_TO_HAVE",
                quote="Docker in CI",
                verified=True,
                page=2,
                needs_verify=True,
            ),
        ]
    )
    questions = brief["questions"]
    assert questions, "questions must be generated"
    # Must-have criteria come before nice-to-have ones.
    cats = [q["category"] for q in questions]
    assert cats == sorted(cats, key=lambda c: 0 if c == "MUST_HAVE" else 1)
    verify = next(q for q in questions if q["criterion_id"] == "c1" and q["evidence_quote"])
    assert verify["kind"] == "VERIFY"
    assert "Engineering: Python, PyTorch, ROS 2" in verify["question"] and "(tr.1)" in verify["question"]
    assert verify["page_number"] == 1 and verify["listen_for"]
    gap = next(q for q in questions if q["criterion_id"] == "c2")
    assert gap["kind"] == "GAP" and gap["evidence_quote"] is None and "FastAPI" in gap["question"]
    deepen = next(q for q in questions if q["criterion_id"] == "c3" and q["evidence_quote"])
    assert deepen["kind"] == "DEEPEN"
    assert len({q["question"] for q in questions}) == len(questions)
    assert len(questions) <= 12


def test_prep_brief_does_not_cite_unverified_or_disputed_quotes():
    brief = build_prep_brief(
        [
            _row("c1", "Strong proficiency in Python", "MATCH", quote="Unverified claim text", verified=False, page=1),
            _row(
                "c2",
                "Experience with FastAPI",
                "MATCH",
                quote="Disputed claim text",
                verified=True,
                page=1,
                signoff="DISPUTED",
            ),
            _row(
                "c3",
                "Bachelor's degree in Computer Science",
                "MATCH",
                quote="BSc Computer Science 2020",
                verified=True,
                page=1,
                signoff="CONFIRMED",
            ),
        ]
    )
    questions = brief["questions"]
    text = " ".join(q["question"] for q in questions)
    assert "Unverified claim text" not in text and "Disputed claim text" not in text
    c1 = [q for q in questions if q["criterion_id"] == "c1"]
    c2 = [q for q in questions if q["criterion_id"] == "c2"]
    assert c1 and all(q["kind"] == "GAP" and q["evidence_quote"] is None for q in c1)
    assert c2 and all(q["kind"] == "GAP" and q["hr_disputed"] for q in c2)
    c3 = [q for q in questions if q["criterion_id"] == "c3"]
    assert c3 and all(q["hr_confirmed"] for q in c3) and c3[0]["kind"] == "VERIFY"


def test_prep_brief_questions_are_pii_free_and_quotes_are_sanitised():
    long_quote = "Led platform migration " + "x" * 400
    brief = build_prep_brief(
        [
            _row(
                "c1",
                "Backend engineering experience",
                "MATCH",
                quote='Contact jane.doe@example.com or +84 912 345 678 https://linkedin.com/in/jane\x07 led "API" work',
                verified=True,
                page=1,
            ),
            _row("c2", "Strong problem-solving skills", "MATCH", quote=long_quote, verified=True, page=3),
        ]
    )
    joined = " ".join(q["question"] + " " + (q["evidence_quote"] or "") for q in brief["questions"])
    assert "jane.doe@example.com" not in joined and "912 345 678" not in joined and "linkedin.com" not in joined
    assert "\x07" not in joined and '"' not in joined
    assert all(len(q["evidence_quote"] or "") <= 160 for q in brief["questions"])
    # Question templates must never embed any candidate-identifying field.
    assert set(brief["questions"][0].keys()) >= {
        "criterion_id",
        "criterion_name",
        "kind",
        "question",
        "listen_for",
        "evidence_quote",
        "page_number",
    }


def test_prep_brief_questions_sound_natural_for_real_english_criteria():
    names = [
        "Backend/ Fullstack Engineering software development experience.",
        "Experience with backend frameworks/ teckstacks such as FastAPI,",
        "Strong foundation in machine learning and data structures.",
        "Ability to write clean, testable, maintainable, and well-documented",
        "Strong problem-solving skills and the ability to turn",
        "Ability to communicate technical assumptions, limitations, risks, and",
        "What You Will Learn & Build",
    ]
    rows = [_row(f"c{i}", n, "UNCLEAR") for i, n in enumerate(names)]
    rows.append(
        _row(
            "c8",
            "Strong proficiency in Python and at least one",
            "MATCH",
            quote="Engineering: Python, PyTorch, ROS 2, Isaac Sim",
            verified=True,
            page=1,
        )
    )
    questions = build_prep_brief(rows)["questions"]
    assert questions
    for q in questions:
        text = q["question"]
        # The long English criterion text is never pasted into a Vietnamese sentence.
        assert not any(n.rstrip(",. ") in text for n in names), text
        assert text.rstrip().endswith(("?", ".")), text
        assert q["listen_for"].rstrip().endswith("."), q["listen_for"]
        assert "“" not in text or q["evidence_quote"], text  # quotation marks only wrap a real CV quote
    text_all = " ".join(q["question"] for q in questions)
    assert "FastAPI" in text_all and "Python" in text_all  # technology names are kept
    # Different criteria do not share one rigid sentence.
    assert len({q["question"] for q in questions}) == len(questions)
    # Evidence quotes are short and never cut mid-word.
    quoted = [q for q in questions if q["evidence_quote"]]
    assert quoted and all(len(q["evidence_quote"]) <= 101 for q in quoted)


def test_question_notes_permissions_limits_audit_and_not_in_ics(client, seed):
    start = (datetime.now(timezone.utc) + timedelta(days=5)).replace(hour=2, minute=0, second=0, microsecond=0)
    payload = {
        "round_no": 1,
        "title": "Phỏng vấn vòng 1",
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
        "format": "ONLINE",
        "location_or_link": "https://teams.microsoft.com/l/meetup-join/notes",
        "panelists": [{"user_id": seed["hm"], "panel_role": "LEAD_INTERVIEWER"}],
    }
    created = client.post(f"/v1/interviews/applications/{seed['app']}", headers=headers(seed["hr"]), json=payload)
    assert created.status_code == 201, created.text
    sid = created.json()["session_id"]
    assert created.json()["question_notes"] is None

    secret = "Câu hỏi riêng SECRET-QUESTION-42"
    body = {"question_notes": f"  1. {secret}\r\n2. Dự án gần nhất?\x00\x07  "}

    # Only HR who manage the position may edit: the panelist and unrelated HR may not.
    assert client.put(f"/v1/interviews/{sid}/question-notes", headers=headers(seed["hm"]), json=body).status_code == 403
    assert (
        client.put(f"/v1/interviews/{sid}/question-notes", headers=headers(seed["hr2"]), json=body).status_code == 403
    )
    assert (
        client.put(f"/v1/interviews/{uuid4()}/question-notes", headers=headers(seed["hr"]), json=body).status_code
        == 404
    )

    saved = client.put(f"/v1/interviews/{sid}/question-notes", headers=headers(seed["hr"]), json=body)
    assert saved.status_code == 200, saved.text
    # Control characters are dropped, line breaks normalised, whitespace trimmed.
    assert saved.json()["question_notes"] == f"1. {secret}\n2. Dự án gần nhất?"

    # The manager and the session's panelist can read it back; an unrelated user is refused the whole list.
    for who in ("hr", "hm"):
        listed = client.get(f"/v1/interviews/applications/{seed['app']}", headers=headers(seed[who]))
        assert listed.status_code == 200, listed.text
        row = next(x for x in listed.json()["sessions"] if x["session_id"] == sid)
        assert row["question_notes"].startswith("1. ") and row["can_view_question_notes"] is True
    assert client.get(f"/v1/interviews/applications/{seed['app']}", headers=headers(seed["hr2"])).status_code == 403
    mine = client.get(
        "/v1/interviews/my-schedule",
        headers=headers(seed["hm"]),
        params={
            "from_date": (start - timedelta(days=1)).isoformat(),
            "to_date": (start + timedelta(days=1)).isoformat(),
        },
    )
    assert any(i["session_id"] == sid and i["question_notes"] for i in mine.json()["items"])

    # Length limit is enforced by the server; an empty sheet clears the column.
    assert (
        client.put(
            f"/v1/interviews/{sid}/question-notes", headers=headers(seed["hr"]), json={"question_notes": "x" * 8001}
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/v1/interviews/{sid}/question-notes", headers=headers(seed["hr"]), json={"question_notes": "x" * 8000}
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/v1/interviews/{sid}/question-notes",
            headers=headers(seed["hr"]),
            json={"question_notes": body["question_notes"]},
        ).status_code
        == 200
    )

    # The sheet never reaches the .ics file.
    ics = client.get(f"/v1/interviews/{sid}/calendar.ics", headers=headers(seed["hm"]))
    assert ics.status_code == 200 and "SECRET-QUESTION-42" not in ics.text and "Dự án gần nhất" not in ics.text

    # Audit keeps the session id and the length only, never the text.
    with engine.begin() as conn:
        rows = (
            conn.execute(
                text("""
            SELECT metadata::text FROM app_private.audit_events
            WHERE action_type = 'UPDATE_INTERVIEW_QUESTION_NOTES' AND object_id = :sid
        """),
                {"sid": sid},
            )
            .scalars()
            .all()
        )
    assert len(rows) == 3
    assert all("SECRET-QUESTION-42" not in r and "length" in r for r in rows)

    cleared = client.put(
        f"/v1/interviews/{sid}/question-notes", headers=headers(seed["hr"]), json={"question_notes": "  \n "}
    )
    assert cleared.status_code == 200 and cleared.json()["question_notes"] is None


def test_editing_an_interview_can_clear_prep_notes_and_keeps_panel_roles(client, seed):
    start = (datetime.now(timezone.utc) + timedelta(days=9)).replace(hour=2, minute=0, second=0, microsecond=0)
    created = client.post(
        f"/v1/interviews/applications/{seed['app']}",
        headers=headers(seed["hr"]),
        json={
            "round_no": 1,
            "title": "Vòng 1",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "format": "ONLINE",
            "location_or_link": "https://teams.microsoft.com/l/meetup-join/edit",
            "prep_notes": "Ghi chú chuẩn bị ban đầu",
            "panelists": [
                {"user_id": seed["hm"], "panel_role": "LEAD_INTERVIEWER"},
                {"user_id": seed["hr"], "panel_role": "OBSERVER"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    sid = created.json()["session_id"]
    assert created.json()["prep_notes"] == "Ghi chú chuẩn bị ban đầu"

    def roles():
        listed = client.get(f"/v1/interviews/applications/{seed['app']}", headers=headers(seed["hr"])).json()
        row = next(x for x in listed["sessions"] if x["session_id"] == sid)
        return {p["user_id"]: p["panel_role"] for p in row["panelists"]}, row

    # Editing other fields without sending the panel leaves roles (including OBSERVER) and the notes untouched.
    renamed = client.patch(f"/v1/interviews/{sid}", headers=headers(seed["hr"]), json={"title": "Vòng 1 (sửa)"})
    assert renamed.status_code == 200, renamed.text
    panel, row = roles()
    assert panel == {seed["hm"]: "LEAD_INTERVIEWER", seed["hr"]: "OBSERVER"}
    assert row["prep_notes"] == "Ghi chú chuẩn bị ban đầu"

    # An explicit null means "leave unchanged"; an empty string clears the notes.
    assert (
        client.patch(f"/v1/interviews/{sid}", headers=headers(seed["hr"]), json={"prep_notes": None}).status_code == 200
    )
    assert roles()[1]["prep_notes"] == "Ghi chú chuẩn bị ban đầu"
    cleared = client.patch(f"/v1/interviews/{sid}", headers=headers(seed["hr"]), json={"prep_notes": "   "})
    assert cleared.status_code == 200 and cleared.json()["prep_notes"] is None
    panel, row = roles()
    assert row["prep_notes"] is None and panel[seed["hr"]] == "OBSERVER"

    # Sending the panel with roles keeps exactly what was sent.
    resent = client.patch(
        f"/v1/interviews/{sid}",
        headers=headers(seed["hr"]),
        json={
            "panelists": [
                {"user_id": seed["hm"], "panel_role": "LEAD_INTERVIEWER"},
                {"user_id": seed["hr"], "panel_role": "OBSERVER"},
            ]
        },
    )
    assert resent.status_code == 200 and roles()[0][seed["hr"]] == "OBSERVER"
