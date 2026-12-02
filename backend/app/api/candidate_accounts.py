"""Candidate accounts for the public careers page, signed in with Google.

Google confirms the email address, so HRA sends no verification mail and stores no password. After the first
sign-in the candidate adds a phone number and accepts the consent wording once. A candidate session cannot reach
any HR endpoint. Off unless CANDIDATE_ACCOUNTS_ENABLED. Never log tokens, codes or cookie values.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.db.database import SessionLocal
from app.services.portal_dispatch import HELD_MARKERS

router = APIRouter()
logger = get_logger(__name__)

COOKIE = "hra_candidate"
STATE_COOKIE = "hra_candidate_state"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
PHONE_RE = re.compile(r"^\+?[0-9][0-9 .\-]{7,18}[0-9]$")


def _require_enabled() -> None:
    if not settings.CANDIDATE_ACCOUNTS_ENABLED:
        raise HTTPException(status_code=404, detail="Not found")


def _configured() -> bool:
    return bool(settings.CANDIDATE_GOOGLE_CLIENT_ID and settings.CANDIDATE_GOOGLE_CLIENT_SECRET)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _redirect_uri() -> str:
    return settings.CANDIDATE_GOOGLE_REDIRECT_URI or settings.APP_PUBLIC_URL.rstrip("/") + "/v1/public/candidate/google/callback"


def _secure() -> bool:
    return settings.APP_PUBLIC_URL.lower().startswith("https://")


def _back(error: str | None = None) -> RedirectResponse:
    target = settings.APP_PUBLIC_URL.rstrip("/") + "/apply/account" + (f"?error={error}" if error else "")
    return RedirectResponse(target, status_code=303)


def get_candidate_account(request: Request, *, complete_only: bool = True) -> Optional[dict]:
    """The signed-in candidate for this request, or None. With complete_only, the profile must have a phone and consent."""
    if not settings.CANDIDATE_ACCOUNTS_ENABLED:
        return None
    raw = request.cookies.get(COOKIE)
    if not raw:
        return None
    db = SessionLocal()
    try:
        row = db.execute(text("""SELECT a.account_id, a.email, a.display_name, a.phone, a.consent_at
            FROM app_private.candidate_sessions s JOIN app_private.candidate_accounts a USING (account_id)
            WHERE s.session_hash = :h AND s.revoked_at IS NULL AND s.expires_at > NOW()"""), {"h": _hash(raw)}).mappings().first()
        if not row:
            return None
        account = dict(row)
        account["complete"] = bool(account["phone"] and account["consent_at"])
        return account if (account["complete"] or not complete_only) else None
    finally:
        db.close()


@router.get("/candidate/config")
def candidate_config():
    return {"enabled": settings.CANDIDATE_ACCOUNTS_ENABLED and _configured()}


@router.get("/candidate/google/start")
def google_start(request: Request):
    _require_enabled()
    if not _configured():
        return _back("unavailable")
    from app.api.auth import _limit_public_calls
    _limit_public_calls(request)
    state = secrets.token_urlsafe(24)
    url = AUTH_URL + "?" + urlencode({
        "client_id": settings.CANDIDATE_GOOGLE_CLIENT_ID, "redirect_uri": _redirect_uri(), "response_type": "code",
        "scope": "openid email profile", "state": state, "prompt": "select_account"})
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(STATE_COOKIE, _hash(state), max_age=600, httponly=True, samesite="lax", secure=_secure(),
                        path="/v1/public/candidate")
    return response


def _google_profile(code: str) -> Optional[dict]:
    """Trade the one-time code for the signed-in Google profile. None on any failure."""
    try:
        token = httpx.post(TOKEN_URL, data={
            "code": code, "client_id": settings.CANDIDATE_GOOGLE_CLIENT_ID,
            "client_secret": settings.CANDIDATE_GOOGLE_CLIENT_SECRET,
            "redirect_uri": _redirect_uri(), "grant_type": "authorization_code"}, timeout=15)
        if token.status_code != 200:
            return None
        info = httpx.get(USERINFO_URL, headers={"Authorization": f"Bearer {token.json()['access_token']}"}, timeout=15)
        if info.status_code != 200:
            return None
        data = info.json()
    except (httpx.HTTPError, KeyError, ValueError):
        return None
    if not data.get("sub") or not data.get("email") or data.get("email_verified") is not True:
        return None
    return {"sub": str(data["sub"]), "email": str(data["email"]).strip().lower(),
            "name": " ".join(str(data.get("name") or data["email"].split("@")[0]).split())[:120]}


@router.get("/candidate/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    _require_enabled()
    expected = request.cookies.get(STATE_COOKIE)
    if error or not code or not state or not expected or _hash(state) != expected:
        response = _back("cancelled" if error else "failed")
        response.delete_cookie(STATE_COOKIE, path="/v1/public/candidate")
        return response
    profile = _google_profile(code)
    if not profile:
        response = _back("failed")
        response.delete_cookie(STATE_COOKIE, path="/v1/public/candidate")
        return response
    session_token = secrets.token_urlsafe(32)
    db = SessionLocal()
    try:
        account_id = db.execute(text("""INSERT INTO app_private.candidate_accounts
                (google_sub, email, display_name, email_verified_at, last_login_at)
            VALUES (:s, :e, :n, NOW(), NOW())
            ON CONFLICT (google_sub) DO UPDATE SET last_login_at = NOW()
            RETURNING account_id"""), {"s": profile["sub"], "e": profile["email"], "n": profile["name"]}).scalar_one()
        db.execute(text("""INSERT INTO app_private.candidate_sessions(session_hash, account_id, expires_at)
            VALUES (:h, :a, :e)"""), {"h": _hash(session_token), "a": account_id,
                                      "e": datetime.now(timezone.utc) + timedelta(hours=settings.CANDIDATE_SESSION_HOURS)})
        db.execute(text("DELETE FROM app_private.candidate_sessions WHERE expires_at < NOW() - INTERVAL '1 day'"))
        db.commit()
    except Exception as exc:  # e.g. the email already belongs to another Google identity
        db.rollback()
        logger.warning("Candidate sign-in failed", error_type=type(exc).__name__)
        response = _back("failed")
        response.delete_cookie(STATE_COOKIE, path="/v1/public/candidate")
        return response
    finally:
        db.close()
    response = _back()
    response.set_cookie(COOKIE, session_token, max_age=settings.CANDIDATE_SESSION_HOURS * 3600, httponly=True,
                        samesite="lax", secure=_secure(), path="/v1/public")
    response.delete_cookie(STATE_COOKIE, path="/v1/public/candidate")
    return response


@router.post("/candidate/logout")
def logout(request: Request, response: Response):
    raw = request.cookies.get(COOKIE)
    if raw:
        db = SessionLocal()
        try:
            db.execute(text("UPDATE app_private.candidate_sessions SET revoked_at = NOW() WHERE session_hash = :h"), {"h": _hash(raw)})
            db.commit()
        finally:
            db.close()
    response.delete_cookie(COOKIE, path="/v1/public")
    return {"status": "ok"}


@router.get("/candidate/me")
def me(request: Request, response: Response):
    _require_enabled()
    response.headers["Cache-Control"] = "no-store"
    account = get_candidate_account(request, complete_only=False)
    if not account:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
    return {"display_name": account["display_name"], "email": account["email"], "phone": account["phone"],
            "profile_complete": account["complete"]}


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=24)
    consent: bool
    notice_version: str = Field(max_length=100)


@router.put("/candidate/profile")
def save_profile(body: ProfileInput, request: Request):
    """Name, phone and consent, asked once after the first Google sign-in (and editable later)."""
    _require_enabled()
    account = get_candidate_account(request, complete_only=False)
    if not account:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
    if not body.consent:
        raise HTTPException(status_code=400, detail="Cần đồng ý cho phép lưu thông tin tài khoản.")
    if body.notice_version != settings.PUBLIC_INTAKE_NOTICE_VERSION:
        raise HTTPException(status_code=409, detail="Nội dung đồng ý đã thay đổi. Vui lòng tải lại trang.")
    phone = body.phone.strip()
    if not PHONE_RE.match(phone):
        raise HTTPException(status_code=400, detail="Số điện thoại không hợp lệ.")
    db = SessionLocal()
    try:
        db.execute(text("""UPDATE app_private.candidate_accounts SET display_name = :n, phone = :p,
            notice_version = :v, consent_at = COALESCE(consent_at, NOW()) WHERE account_id = :a"""),
                   {"n": " ".join(body.display_name.split()), "p": phone, "v": body.notice_version, "a": account["account_id"]})
        db.commit()
    finally:
        db.close()
    return {"status": "ok"}


def application_status(file_status: Optional[str]) -> str:
    """What the candidate may see about a CV: only intake progress, never scores or processing errors.

    PENDING: stored, waiting in line or being processed. SENT_TO_HR: processed and in the position's candidate list.
    MANUAL: HR will look at it by hand (unreadable file, needs review).
    """
    if file_status == "COMPLETED":
        return "SENT_TO_HR"
    if file_status in ("RECEIVED", "PROCESSING", None):
        return "PENDING"
    if file_status == "NEEDS_HR_REVIEW":
        return "MANUAL"
    return "MANUAL"


@router.get("/candidate/applications")
def my_applications(request: Request, response: Response):
    _require_enabled()
    response.headers["Cache-Control"] = "no-store"
    account = get_candidate_account(request, complete_only=False)
    if not account:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
    db = SessionLocal()
    try:
        rows = db.execute(text("""SELECT p.position_code, p.title, a.created_at,
                (SELECT d.file_processing_status FROM app_private.application_documents d
                  WHERE d.application_id = a.application_id AND d.document_type = 'CV'
                  ORDER BY d.created_at DESC LIMIT 1) AS file_status,
                (SELECT d.processing_error FROM app_private.application_documents d
                  WHERE d.application_id = a.application_id AND d.document_type = 'CV'
                  ORDER BY d.created_at DESC LIMIT 1) AS processing_error
            FROM app_private.applications a JOIN app_private.positions p USING (position_id)
            WHERE a.candidate_account_id = :a ORDER BY a.created_at DESC LIMIT 100"""),
                          {"a": account["account_id"]}).fetchall()
        # No screening result is shown: HR decisions are communicated by HR, not by this page. A CV held because
        # the position was busy is still "waiting in line" for the candidate, not a manual review.
        out = []
        for r in rows:
            status = application_status(r.file_status)
            if r.file_status == "NEEDS_HR_REVIEW" and r.processing_error and any(m in r.processing_error for m in HELD_MARKERS):
                status = "PENDING"
            out.append({"code": r.position_code, "title": r.title, "submitted_at": r.created_at, "status": status})
        return {"applications": out}
    finally:
        db.close()


@router.delete("/candidate/me")
def delete_account(request: Request, response: Response):
    """Erase the account (name, phone, email, sessions). Submitted applications stay with HR under their own
    consent and retention rules; only their link to this account is removed."""
    _require_enabled()
    account = get_candidate_account(request, complete_only=False)
    if not account:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM app_private.candidate_accounts WHERE account_id = :a"), {"a": account["account_id"]})
        db.execute(text("""INSERT INTO app_private.audit_events(action_type, object_type, object_id, outcome)
            VALUES ('DELETE_CANDIDATE_ACCOUNT', 'CANDIDATE_ACCOUNT', :a, 'SUCCESS')"""), {"a": account["account_id"]})
        db.commit()
    finally:
        db.close()
    response.delete_cookie(COOKIE, path="/v1/public")
    return {"status": "deleted"}
