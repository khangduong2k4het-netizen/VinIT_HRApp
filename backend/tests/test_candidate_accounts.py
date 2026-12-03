"""Candidate accounts on the public careers page, signed in with Google (the Google calls are faked)."""

import os
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import text

from app.api import candidate_accounts as ca
from app.core.config import settings
from app.db.database import engine

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="Requires a disposable local migrated *_test database"
)
if os.environ.get("TEST_DATABASE_URL"):
    from test_phase1_integration import client, headers, seed, uid  # noqa: F401 (pytest fixtures)
    from test_public_intake_talent_pool import PDF, _apply, portal  # noqa: F401

PROFILE = {"sub": "google-sub-1", "email": "an@example.com", "name": "Nguyễn Văn An"}


@pytest.fixture
def accounts(monkeypatch):
    monkeypatch.setattr(settings, "CANDIDATE_ACCOUNTS_ENABLED", True)
    monkeypatch.setattr(settings, "CANDIDATE_GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setattr(settings, "CANDIDATE_GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(settings, "AUTH_PUBLIC_MAX_PER_IP_HOUR", 0)
    monkeypatch.setattr(settings, "PUBLIC_INTAKE_NOTICE_VERSION", "v4")
    monkeypatch.setattr(ca, "_google_profile", lambda code: dict(PROFILE) if code == "good-code" else None)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM app_private.candidate_accounts"))


def _sign_in(client, code="good-code", state_ok=True):
    start = client.get("/v1/public/candidate/google/start", follow_redirects=False)
    assert start.status_code == 303
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["client_id"] == ["client-id"] and query["scope"] == ["openid email profile"]
    return client.get(
        "/v1/public/candidate/google/callback",
        params={"code": code, "state": query["state"][0] if state_ok else "forged"},
        follow_redirects=False,
    )


def _complete(client, **over):
    body = {"display_name": "Nguyễn Văn An", "phone": "0912 345 678", "consent": True, "notice_version": "v4"}
    body.update(over)
    return client.put("/v1/public/candidate/profile", json=body)


def test_disabled_by_default(client, monkeypatch):
    monkeypatch.setattr(settings, "CANDIDATE_ACCOUNTS_ENABLED", False)
    assert client.get("/v1/public/candidate/config").json() == {"enabled": False}
    assert client.get("/v1/public/candidate/google/start", follow_redirects=False).status_code == 404
    assert client.get("/v1/public/candidate/me").status_code == 404


def test_google_sign_in_creates_verified_account_without_any_mail(client, accounts):
    assert client.get("/v1/public/candidate/config").json() == {"enabled": True}
    done = _sign_in(client)
    assert done.status_code == 303 and done.headers["location"].endswith("/apply/account")
    me = client.get("/v1/public/candidate/me").json()
    assert me == {"display_name": "Nguyễn Văn An", "email": "an@example.com", "phone": None, "profile_complete": False}
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT email_verified_at IS NOT NULL, phone FROM app_private.candidate_accounts")
        ).first()
    assert row == (True, None)
    # Signing in again reuses the account.
    _sign_in(client)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM app_private.candidate_accounts")).scalar_one() == 1


def test_forged_state_or_failed_google_exchange_signs_nobody_in(client, accounts):
    assert "error=failed" in _sign_in(client, state_ok=False).headers["location"]
    assert client.get("/v1/public/candidate/me").status_code == 401
    assert "error=failed" in _sign_in(client, code="bad-code").headers["location"]
    assert client.get("/v1/public/candidate/me").status_code == 401
    cancelled = client.get(
        "/v1/public/candidate/google/callback", params={"error": "access_denied"}, follow_redirects=False
    )
    assert "error=cancelled" in cancelled.headers["location"]


def test_not_configured_shows_unavailable(client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "CANDIDATE_GOOGLE_CLIENT_SECRET", None)
    assert client.get("/v1/public/candidate/config").json() == {"enabled": False}
    assert (
        "error=unavailable"
        in client.get("/v1/public/candidate/google/start", follow_redirects=False).headers["location"]
    )


@pytest.mark.parametrize(
    "over,status",
    [
        ({"consent": False}, 400),
        ({"phone": "abcdefghij"}, 400),
        ({"phone": "123"}, 422),
        ({"notice_version": "v1"}, 409),
        ({"display_name": "A"}, 422),
    ],
)
def test_profile_validation(client, accounts, over, status):
    _sign_in(client)
    assert _complete(client, **over).status_code == status


def test_profile_needs_sign_in(client, accounts):
    assert _complete(client).status_code == 401


def test_application_links_only_after_profile_is_complete_and_deleting_unlinks(client, accounts, portal):
    _sign_in(client)
    assert _apply(client, portal).status_code == 202  # signed in but profile incomplete: stays anonymous
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM app_private.applications WHERE candidate_account_id IS NOT NULL")
            ).scalar_one()
            == 0
        )
    assert _complete(client).status_code == 200
    assert client.get("/v1/public/candidate/me").json()["profile_complete"] is True
    # A different CV so it is not an identical-content duplicate.
    assert _apply(client, portal, content=PDF + b"\n% second").status_code == 202
    assert len(client.get("/v1/public/candidate/applications").json()["applications"]) == 1
    with engine.connect() as conn:
        row = conn.execute(
            text("""SELECT i.display_name, i.email, i.phone FROM app_private.application_identities i
            JOIN app_private.applications a USING (application_id) WHERE a.candidate_account_id IS NOT NULL""")
        ).first()
        total = conn.execute(text("SELECT COUNT(*) FROM app_private.applications")).scalar_one()
    assert row == ("Nguyễn Văn An", "an@example.com", "0912 345 678")
    assert client.delete("/v1/public/candidate/me").status_code == 200
    assert client.get("/v1/public/candidate/me").status_code == 401
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM app_private.applications")).scalar_one() == total  # HR keeps it
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM app_private.applications WHERE candidate_account_id IS NOT NULL")
            ).scalar_one()
            == 0
        )


def test_logout_ends_session(client, accounts):
    _sign_in(client)
    assert client.post("/v1/public/candidate/logout").status_code == 200
    assert client.get("/v1/public/candidate/me").status_code == 401


def test_anonymous_application_still_works_with_accounts_on(client, accounts, portal):
    assert _apply(client, portal).status_code == 202


def test_applications_list_shows_only_what_reached_hr_and_hides_internals(client, accounts, portal):
    _sign_in(client)
    assert _complete(client).status_code == 200
    assert _apply(client, portal).status_code == 202
    listed = client.get("/v1/public/candidate/applications").json()["applications"]
    assert len(listed) == 1 and set(listed[0]) == {"code", "title", "submitted_at"}
    with engine.begin() as conn:
        conn.execute(
            text("""UPDATE app_private.application_documents SET file_processing_status = 'ERROR_UNSUPPORTED',
            processing_error = 'unreadable scan'""")
        )
    body = client.get("/v1/public/candidate/applications")
    assert len(body.json()["applications"]) == 1 and "unreadable" not in body.text


def test_candidate_cannot_see_another_candidates_applications(client, accounts, portal, monkeypatch):
    _sign_in(client)
    assert _complete(client).status_code == 200
    assert _apply(client, portal).status_code == 202
    client.post("/v1/public/candidate/logout")
    monkeypatch.setattr(
        ca, "_google_profile", lambda code: {"sub": "other-sub", "email": "other@example.com", "name": "Người Khác"}
    )
    _sign_in(client)
    assert client.get("/v1/public/candidate/applications").json()["applications"] == []


def _identity_rows():
    with engine.connect() as conn:
        return (
            conn.execute(
                text("""SELECT a.candidate_account_id, i.application_id, i.display_name, i.email, i.phone
            FROM app_private.applications a JOIN app_private.application_identities i USING (application_id)
            ORDER BY a.created_at DESC LIMIT 2""")
            )
            .mappings()
            .all()
        )


def test_cv_text_does_not_overwrite_verified_account_details(client, accounts, portal):
    from app.workers.processor import apply_extracted_identity

    other_pdf = PDF + b"\n% a second, different CV"
    assert _apply(client, portal, content=other_pdf).status_code == 202  # anonymous
    _sign_in(client)
    assert _complete(client).status_code == 200
    assert _apply(client, portal).status_code == 202  # signed in
    rows = {r["candidate_account_id"] is not None: r for r in _identity_rows()}
    signed_in, anonymous = rows[True], rows[False]
    with engine.begin() as conn:
        for row in (signed_in, anonymous):
            apply_extracted_identity(conn, row["application_id"], "Tên Trong CV", "cv@example.org", "0999 000 111")
    after = {r["candidate_account_id"] is not None: r for r in _identity_rows()}
    assert (after[True]["display_name"], after[True]["email"], after[True]["phone"]) == (
        "Nguyễn Văn An",
        "an@example.com",
        "0912 345 678",
    )
    assert (after[False]["display_name"], after[False]["email"], after[False]["phone"]) == (
        "Tên Trong CV",
        "cv@example.org",
        "0999 000 111",
    )


def test_same_cv_sent_anonymously_before_is_shown_under_the_signed_in_account(client, accounts, portal):
    assert _apply(client, portal).status_code == 202  # anonymous first
    _sign_in(client)
    assert _complete(client).status_code == 200
    assert _apply(client, portal).status_code == 202  # same file again, now signed in
    listed = client.get("/v1/public/candidate/applications").json()["applications"]
    assert len(listed) == 1


def test_duplicate_cv_from_non_portal_or_other_email_is_not_linked_to_google_account(client, accounts, portal):
    import hashlib

    # 1. Anonymous PORTAL submission whose extracted/known email belongs to another person.
    other_cv = PDF + b"\n% belongs to another person"
    assert _apply(client, portal, content=other_cv).status_code == 202
    with engine.begin() as conn:
        app_other = conn.execute(
            text("""
            SELECT a.application_id FROM app_private.applications a
            JOIN app_private.application_documents d USING (application_id)
            WHERE d.content_sha256 = :sha
        """),
            {"sha": hashlib.sha256(other_cv).hexdigest()},
        ).scalar_one()
        conn.execute(
            text("""
            UPDATE app_private.application_identities SET email = 'other-person@example.com'
            WHERE application_id = :a
        """),
            {"a": app_other},
        )

    # 2. HR DIRECT_UPLOAD submission (email IS NULL, non-PORTAL source).
    hr_cv = PDF + b"\n% uploaded by HR directly"
    with engine.begin() as conn:
        pos_id = portal["pos"]
        hr_app = conn.execute(
            text("""
            INSERT INTO app_private.applications(position_id, source_code) VALUES (:p, 'DIRECT_UPLOAD')
            RETURNING application_id
        """),
            {"p": pos_id},
        ).scalar_one()
        conn.execute(text("INSERT INTO app_private.application_identities(application_id) VALUES (:a)"), {"a": hr_app})
        conn.execute(
            text("""
            INSERT INTO app_private.application_documents
                (application_id, document_type, bucket, storage_path, original_filename, mime_type, size_bytes, content_sha256)
            VALUES (:a, 'CV', 'cv', :sp, 'hr.pdf', 'application/pdf', :sz, :sha)
        """),
            {"a": hr_app, "sp": f"test/{hr_app}.pdf", "sz": len(hr_cv), "sha": hashlib.sha256(hr_cv).hexdigest()},
        )

    _sign_in(client)
    assert _complete(client).status_code == 200
    assert _apply(client, portal, content=other_cv).status_code == 202
    assert _apply(client, portal, content=hr_cv).status_code == 202
    assert client.get("/v1/public/candidate/applications").json()["applications"] == []


def test_cross_origin_candidate_mutations_are_rejected(client, accounts):
    _sign_in(client)
    evil = {"Origin": "https://evil.example"}
    assert (
        client.put(
            "/v1/public/candidate/profile",
            json={"display_name": "An", "phone": "0912345678", "consent": True, "notice_version": "v4"},
            headers=evil,
        ).status_code
        == 403
    )
    assert client.post("/v1/public/candidate/logout", headers=evil).status_code == 403
    assert client.delete("/v1/public/candidate/me", headers=evil).status_code == 403
    # Same-origin succeeds.
    assert client.post("/v1/public/candidate/logout", headers={"Origin": settings.APP_PUBLIC_URL}).status_code == 200
