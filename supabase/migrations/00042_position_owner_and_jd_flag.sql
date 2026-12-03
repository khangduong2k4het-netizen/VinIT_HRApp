-- Each position has one owner: the HR Recruiter who runs it. HR Lead and Admin keep global
-- access and can hand a position to another recruiter.
-- HR Lead can also flag the JD for the owner: "HR Lead edited the JD" (cleared when the owner
-- marks it seen) or "HR Lead asks for a JD change" (cleared when a new JD version is saved).
-- One flag per position; the history is in audit_events. No candidate data is stored here.
-- (00041 is used by the candidate-accounts change.)

ALTER TABLE app_private.positions
    ADD COLUMN IF NOT EXISTS owner_user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS owner_assigned_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS owner_assigned_by UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS jd_flag TEXT,
    ADD COLUMN IF NOT EXISTS jd_flag_note TEXT,
    ADD COLUMN IF NOT EXISTS jd_flag_by UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS jd_flag_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS jd_flag_version_id UUID REFERENCES app_private.jd_versions(jd_version_id) ON DELETE SET NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'positions_jd_flag_kind') THEN
        ALTER TABLE app_private.positions ADD CONSTRAINT positions_jd_flag_kind
            CHECK (jd_flag IS NULL OR jd_flag IN ('EDITED_BY_LEAD', 'CHANGE_REQUESTED'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'positions_jd_flag_note_length') THEN
        ALTER TABLE app_private.positions ADD CONSTRAINT positions_jd_flag_note_length
            CHECK (jd_flag_note IS NULL OR length(jd_flag_note) <= 2000);
    END IF;
    -- A flag always has a time; with no flag every flag field is empty.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'positions_jd_flag_complete') THEN
        ALTER TABLE app_private.positions ADD CONSTRAINT positions_jd_flag_complete
            CHECK ((jd_flag IS NULL AND jd_flag_note IS NULL AND jd_flag_by IS NULL AND jd_flag_at IS NULL
                    AND jd_flag_version_id IS NULL)
                OR (jd_flag IS NOT NULL AND jd_flag_at IS NOT NULL));
    END IF;
END $$;

-- Existing positions: the recruiter assigned to them (the earliest one if there are several).
UPDATE app_private.positions p
SET owner_user_id = first_hr.user_id, owner_assigned_at = first_hr.assigned_at, owner_assigned_by = first_hr.assigned_by
FROM (
    SELECT DISTINCT ON (pa.position_id) pa.position_id, pa.user_id, pa.assigned_at, pa.assigned_by
    FROM app_private.position_assignments pa
    WHERE pa.position_role = 'HR_RECRUITER' AND pa.revoked_at IS NULL
    ORDER BY pa.position_id, pa.assigned_at, pa.assignment_id
) first_hr
WHERE first_hr.position_id = p.position_id AND p.owner_user_id IS NULL;

CREATE INDEX IF NOT EXISTS idx_positions_owner ON app_private.positions (owner_user_id);
CREATE INDEX IF NOT EXISTS idx_positions_jd_flag ON app_private.positions (jd_flag) WHERE jd_flag IS NOT NULL;
