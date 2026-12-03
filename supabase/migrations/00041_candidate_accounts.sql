-- Candidate accounts for the public careers page (/apply). Separate from staff accounts
-- (auth.users / user_profiles): a candidate can never sign in to HR screens.
-- Sign-in is "Continue with Google": Google proves the email address, so HRA sends no verification mail
-- and stores no password. Backend-only: RLS on, no access for browser roles.
-- Feature flag CANDIDATE_ACCOUNTS_ENABLED (off by default).

CREATE TABLE IF NOT EXISTS app_private.candidate_accounts (
    account_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    google_sub TEXT NOT NULL,
    email TEXT NOT NULL,
    display_name TEXT NOT NULL,
    phone TEXT,                       -- asked once after the first Google sign-in
    email_verified_at TIMESTAMPTZ NOT NULL,
    notice_version TEXT,              -- consent wording accepted when the profile was completed
    consent_at TIMESTAMPTZ,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT candidate_accounts_email_lower CHECK (email = LOWER(email))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_candidate_accounts_google ON app_private.candidate_accounts(google_sub);
CREATE UNIQUE INDEX IF NOT EXISTS uq_candidate_accounts_email ON app_private.candidate_accounts(email);

-- Browser sessions; only the hash of the cookie value is stored.
CREATE TABLE IF NOT EXISTS app_private.candidate_sessions (
    session_hash TEXT PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES app_private.candidate_accounts(account_id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_candidate_sessions_account ON app_private.candidate_sessions(account_id);

-- Link an application to the account that submitted it. Deleting the account keeps the
-- application (HR processing and retention rules still apply) but removes the link.
ALTER TABLE app_private.applications
    ADD COLUMN IF NOT EXISTS candidate_account_id UUID REFERENCES app_private.candidate_accounts(account_id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_applications_candidate_account ON app_private.applications(candidate_account_id)
    WHERE candidate_account_id IS NOT NULL;

ALTER TABLE app_private.candidate_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_private.candidate_sessions ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON app_private.candidate_accounts, app_private.candidate_sessions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON app_private.candidate_accounts, app_private.candidate_sessions TO service_role;
