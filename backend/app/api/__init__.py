from fastapi import APIRouter

from . import (
    account_admin,
    admin,
    applications,
    assessments,
    auth,
    candidate_details,
    careers,
    careers_demo,
    careers_intake,
    criteria,
    dashboard,
    departments,
    gmail_test,
    interviews,
    jd_import,
    job_families,
    notifications,
    operations,
    positions,
    retention,
    rubric_library,
    scorecards,
    shortlist,
    talent_pool,
    test_data,
    users,
)

api_router = APIRouter()
api_router.include_router(jd_import.router, prefix="/jd-import", tags=["JD import preview"])
api_router.include_router(gmail_test.router, prefix="/gmail-test", tags=["Gmail synthetic test"])
api_router.include_router(talent_pool.router, prefix="/talent-pool", tags=["Talent Pool"])
api_router.include_router(careers.router, prefix="/careers", tags=["Public careers"])
api_router.include_router(careers_intake.router, prefix="/careers", tags=["Careers synthetic test intake"])
api_router.include_router(careers_demo.router, prefix="/careers-demo", tags=["Synthetic careers demo"])
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(operations.router, prefix="/operations", tags=["Async Operations"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(departments.router, prefix="/departments", tags=["Departments"])
api_router.include_router(job_families.router, prefix="/job-families", tags=["Job families"])
api_router.include_router(interviews.router, prefix="/interviews", tags=["Interviews"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["In-app notifications"])
api_router.include_router(positions.router, prefix="/positions", tags=["Positions"])
api_router.include_router(criteria.router, prefix="/criteria", tags=["Criteria & Rubric"])
api_router.include_router(applications.router, prefix="/applications", tags=["Applications & CVs"])
api_router.include_router(candidate_details.router, prefix="/applications", tags=["Candidate details"])
api_router.include_router(assessments.router, prefix="/assessments", tags=["AI Assessment & Ranking"])
api_router.include_router(shortlist.router, prefix="/shortlist", tags=["Shortlist Sharing"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard & Reporting"])
api_router.include_router(scorecards.router, prefix="/scorecards", tags=["Scorecards"])
api_router.include_router(rubric_library.router, prefix="/rubric-library", tags=["Rubric library"])
api_router.include_router(retention.router, prefix="/retention", tags=["Retention & Deletion"])
api_router.include_router(admin.router, prefix="/admin", tags=["Admin Configuration"])
api_router.include_router(test_data.router, prefix="/admin/test-data", tags=["Admin Test Data Purge"])
api_router.include_router(account_admin.router, prefix="/admin/users", tags=["Admin Accounts"])
