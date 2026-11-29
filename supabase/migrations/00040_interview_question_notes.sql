-- Interview question sheet (00040):
-- A free-text sheet per interview session where HR drafts the questions to ask the candidate.
-- Additive only. The sheet is shown to HR who manage the position and to the session's panelists;
-- it is never written to the .ics file nor to any candidate email.

ALTER TABLE app_private.interview_sessions
    ADD COLUMN IF NOT EXISTS question_notes TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'interview_sessions_question_notes_len'
          AND conrelid = 'app_private.interview_sessions'::regclass
    ) THEN
        ALTER TABLE app_private.interview_sessions
            ADD CONSTRAINT interview_sessions_question_notes_len
            CHECK (question_notes IS NULL OR length(question_notes) <= 8000);
    END IF;
END $$;
