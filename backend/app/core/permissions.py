from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import text

from app.core.security import get_current_user
from app.db.database import SessionLocal


class PositionAccessChecker:
    """FastAPI dependency for checking position-level RBAC.

    Usage in endpoints:
        @router.get("/{position_id}")
        async def get_position(
            position_id: UUID,
            _: bool = Depends(PositionAccessChecker()),
        ):
            ...
    """

    def __init__(self, required_roles: list[str] | None = None, param_name: str = "position_id"):
        self.required_roles = required_roles
        self.param_name = param_name

    async def __call__(self, request: Request, current_user: dict = Depends(get_current_user)) -> bool:
        value = request.path_params.get(self.param_name)
        try:
            position_id = UUID(str(value))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid position id")
        await check_position_access(position_id, current_user, required_roles=self.required_roles)
        return True


def require_admin_role(current_user: dict = Depends(get_current_user)) -> dict:
    """Dependency requiring ADMIN system role for accessing admin endpoints."""
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    user_id = current_user.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user credentials",
        )

    db = SessionLocal()
    try:
        result = db.execute(text("""
            SELECT 1 FROM app_private.user_role_assignments
            WHERE user_id = :user_id
              AND revoked_at IS NULL
              AND role_code = 'ADMIN'
            LIMIT 1
        """), {"user_id": user_id})

        if not result.fetchone():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin role required for this endpoint",
            )
        return current_user
    finally:
        db.close()


async def check_position_access(
    position_id: UUID,
    current_user: dict,
    required_roles: list[str] | None = None,
    application_id: UUID | None = None,
) -> str:
    """Check position access and return position_id (looked up from application_id if needed).

    Raises HTTPException 403 if access is denied.
    """
    user_id = current_user.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user credentials",
        )

    # If application_id is provided but position_id isn't, look up position_id
    lookup_position_id = str(position_id) if position_id else None

    db = SessionLocal()
    try:
        if application_id and not position_id:
            app_result = db.execute(text("""
                SELECT position_id FROM app_private.applications
                WHERE application_id = :application_id
            """), {"application_id": str(application_id)})
            app_row = app_result.fetchone()
            if not app_row:
                raise HTTPException(status_code=404, detail="Application not found")
            lookup_position_id = str(app_row[0])

        # Check global admin/HR Lead access
        admin_check = db.execute(text("""
            SELECT 1 FROM app_private.user_role_assignments
            WHERE user_id = :user_id
              AND revoked_at IS NULL
              AND role_code IN ('ADMIN', 'HR_LEAD')
            LIMIT 1
        """), {"user_id": user_id})
        if admin_check.fetchone():
            return lookup_position_id

        # Check position assignment
        query = """
            SELECT 1 FROM app_private.position_assignments
            WHERE position_id = :position_id
              AND user_id = :user_id
              AND revoked_at IS NULL
        """
        params = {"position_id": lookup_position_id, "user_id": user_id}
        if required_roles:
            query += " AND position_role = ANY(:required_roles)"
            params["required_roles"] = list(set(required_roles) | ({"HR_LEAD"} if "HR_RECRUITER" in required_roles else set()))

        assignment_check = db.execute(text(query), params)
        if assignment_check.fetchone():
            return lookup_position_id

        # A generic grant must not bypass a role requirement on a write action.
        if not required_roles:
            grant_check = db.execute(text("""
                SELECT 1 FROM app_private.position_access_grants
                WHERE position_id = :position_id
                  AND user_id = :user_id
                  AND revoked_at IS NULL
                LIMIT 1
            """), {"position_id": lookup_position_id, "user_id": user_id})
            if grant_check.fetchone():
                return lookup_position_id

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this position",
        )
    finally:
        db.close()


def is_system_admin(user_id: str) -> bool:
    """True when the account holds the ADMIN system role."""
    db = SessionLocal()
    try:
        return db.execute(text("""
            SELECT 1 FROM app_private.user_role_assignments
            WHERE user_id = :user_id AND revoked_at IS NULL AND role_code = 'ADMIN'
            LIMIT 1
        """), {"user_id": user_id}).fetchone() is not None
    finally:
        db.close()


def can_update_application_status(user_id: str, position_id: str) -> bool:
    """Check if user can update application status (HR_RECRUITER on the position, or ADMIN/HR_LEAD)."""
    db = SessionLocal()
    try:
        admin_check = db.execute(text("""
            SELECT 1 FROM app_private.user_role_assignments
            WHERE user_id = :user_id AND revoked_at IS NULL AND role_code IN ('ADMIN', 'HR_LEAD')
            LIMIT 1
        """), {"user_id": user_id})
        if admin_check.fetchone():
            return True

        hr_check = db.execute(text("""
            SELECT 1 FROM app_private.position_assignments
            WHERE position_id = :position_id
              AND user_id = :user_id
              AND position_role IN ('HR_RECRUITER', 'HR_LEAD')
              AND revoked_at IS NULL
            LIMIT 1
        """), {"position_id": position_id, "user_id": user_id})
        return hr_check.fetchone() is not None
    finally:
        db.close()


def _application_access_flags(user_id: str, position_id: str, application_id: str, db=None) -> dict:
    """Resolve access to a single candidate without granting all CVs to an HM.

    Recruiters on the position and global HR leads/admins have full access;
    everyone else needs an active share containing this application. CV access
    additionally requires the share's allow_cv_view flag.

    Returns one flag per action the profile screen offers. Each flag mirrors the
    check its endpoint actually performs, so the client can hide what would be a
    403 instead of guessing from two coarse booleans.
    """
    own_session = db is None
    if own_session:
        db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT
                EXISTS (SELECT 1 FROM app_private.user_role_assignments ur
                        WHERE ur.user_id = :user_id AND ur.revoked_at IS NULL
                          AND ur.role_code IN ('ADMIN', 'HR_LEAD'))
                OR EXISTS (SELECT 1 FROM app_private.position_assignments pa
                           WHERE pa.user_id = :user_id AND pa.position_id = :position_id
                             AND pa.revoked_at IS NULL AND pa.position_role IN ('HR_RECRUITER', 'HR_LEAD')) AS hr_access,
                EXISTS (SELECT 1 FROM app_private.user_role_assignments ur
                        WHERE ur.user_id = :user_id AND ur.revoked_at IS NULL
                          AND ur.role_code IN ('ADMIN', 'HR_LEAD', 'HR_RECRUITER'))
                OR EXISTS (SELECT 1 FROM app_private.position_assignments pa
                           WHERE pa.user_id = :user_id AND pa.position_id = :position_id
                             AND pa.revoked_at IS NULL AND pa.position_role IN ('HR_RECRUITER', 'HR_LEAD')) AS hr_notes_access,
                EXISTS (SELECT 1 FROM app_private.shortlist_shares s
                        JOIN app_private.shortlist_share_items si ON si.share_id = s.share_id
                        WHERE s.shared_with = :user_id AND s.position_id = :position_id
                          AND s.status = 'ACTIVE' AND si.application_id = :application_id
                          AND EXISTS (SELECT 1 FROM app_private.position_assignments hm
                                      WHERE hm.position_id = s.position_id AND hm.user_id = :user_id
                                        AND hm.position_role = 'HIRING_MANAGER' AND hm.revoked_at IS NULL)) AS shared,
                EXISTS (SELECT 1 FROM app_private.shortlist_shares s
                        JOIN app_private.shortlist_share_items si ON si.share_id = s.share_id
                        WHERE s.shared_with = :user_id AND s.position_id = :position_id
                          AND s.status = 'ACTIVE' AND s.allow_cv_view = TRUE
                          AND si.application_id = :application_id
                          AND EXISTS (SELECT 1 FROM app_private.position_assignments hm
                                      WHERE hm.position_id = s.position_id AND hm.user_id = :user_id
                                        AND hm.position_role = 'HIRING_MANAGER' AND hm.revoked_at IS NULL)) AS shared_cv
        """), {"user_id": user_id, "position_id": position_id, "application_id": application_id}).mappings().one()
        if not row["hr_access"] and not row["shared"]:
            raise HTTPException(status_code=403, detail="Bạn không có quyền xem hồ sơ này")
        hr, notes = bool(row["hr_access"]), bool(row["hr_notes_access"])
        # review_evidence is deliberately NOT update_status: the review endpoint
        # requires the HR-notes capability, so a status-only reviewer must not be
        # offered buttons that answer 403.
        #
        # Ai được review kết luận tiêu chí (2026-12-02)
        # -------------------------------------------
        # Trước: chỉ HR_LEAD toàn hệ thống, hoặc HR_RECRUITER/HR_LEAD gán vào
        # CHÍNH vị trí đó. Đo trên production: 84 kết quả chấm, 0 verdict HR.
        # Nguyên nhân không phải thiếu tính năng — bảng, API, dialog, nút đều có
        # — mà vì 3/5 tài khoản (một HR_LEAD, một HR_RECRUITER, một VIEWER)
        # không được gán vào vị trí nào, nên nút review không bao giờ hiện.
        # Hệ quả: hệ thống có đủ khả năng thu dữ liệu hiệu chuẩn cho ML mà không
        # ai dùng được, và "AI chấm có đúng không" chỉ còn là suy đoán.
        #
        # Nay: ADMIN, HR_LEAD, HR_RECRUITER toàn hệ thống đều review được. Đây
        # là quyết định của chủ hệ thống (2026-12-02), không phải nới quyền cho
        # tiện: ba role này vốn đã xem được toàn bộ CV và đã có quyền cập nhật
        # trạng thái hồ sơ, nên cho họ nói "kết luận này sai" không mở thêm dữ
        # liệu nào họ chưa thấy. Ràng buộc thật nằm ở nơi khác và vẫn giữ:
        # hạ cấp phải nêu lý do, và mọi quyết định trên tiêu chí MUST_HAVE cũng
        # vậy — một cú bấm không phải một lần review.
        #
        # HIRING_MANAGER vẫn cần share hoạt động như trước: họ là người ra quyết
        # định tuyển, không phải người hiệu chỉnh cách máy chấm.
        # view_evidence starts at hr and is narrowed per assessment by the caller.
        return {
            "view_cv": hr or bool(row["shared_cv"]),
            "view_evidence": hr,
            "update_status": hr,
            "review_evidence": notes,
            "manage_hr_notes": notes,
            "edit_profile": hr,
            "view_status_history": hr,
            "reprocess_cv": hr,
        }
    finally:
        if own_session:
            db.close()


def application_capabilities(user_id: str, position_id: str, application_id: str, db=None) -> dict:
    """Every permission the application screen needs, in one object.

    Endpoints keep enforcing their own checks; this object only tells the client
    what those checks will allow, so the screen cannot offer a dead end.
    """
    return _application_access_flags(user_id, position_id, application_id, db)


def application_access(user_id: str, position_id: str, application_id: str, db=None) -> dict:
    """Legacy three flags, derived from the same resolution as capabilities."""
    caps = _application_access_flags(user_id, position_id, application_id, db)
    return {"can_update_status": caps["update_status"],
            "can_manage_hr_notes": caps["manage_hr_notes"],
            "can_view_cv": caps["view_cv"]}
