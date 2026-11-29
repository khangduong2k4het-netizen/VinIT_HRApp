-- HR can raise or lower a criterion decision, and every such change is a
-- labelled training example for later ML work.
--
-- Why a new table rather than widening `hr_criterion_reviews`:
--
--  * `hr_criterion_reviews.decision` is CHECK-limited to CONFIRMED/REJECTED and
--    already has rows in production. Widening a CHECK on a live table rewrites
--    it under an exclusive lock, and it would also change the meaning of
--    existing rows after the fact — "REJECTED (the quote is wrong)" and
--    "REJECTED (downgrade the outcome)" are different facts and must stay
--    distinguishable.
--  * The queue logic asks "does any review row exist for this result". Adding
--    upgrade/downgrade rows to the same table would silently mark criteria as
--    reviewed in that queue without a verdict on the *evidence*.
--
-- So: `hr_criterion_verdicts` records the reviewer's own decision on the
-- criterion outcome, independently of whether the machine's quote was right.

CREATE TABLE app_private.hr_criterion_verdicts (
    verdict_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    result_id UUID NOT NULL REFERENCES app_private.criterion_assessment_results(result_id) ON DELETE CASCADE,
    app_position_id UUID NOT NULL REFERENCES app_private.positions(position_id) ON DELETE CASCADE,

    -- What the reviewer decided, as an outcome (not as a delta). Storing the
    -- absolute outcome means a later change is unambiguous: the newest row is
    -- the current answer, no arithmetic to replay.
    decided_outcome TEXT NOT NULL CHECK (decided_outcome IN ('STRONG_MATCH', 'MATCH', 'UNCLEAR', 'NO_MATCH')),

    -- What the machine had said at the moment of review. Kept on the row so a
    -- training set can be built by joining this table alone: (machine said X,
    -- human said Y, on this CV text). Without it, "what changed" is only
    -- answerable by replaying the assessment, which no longer exists after a
    -- re-run.
    machine_outcome TEXT NOT NULL CHECK (machine_outcome IN ('STRONG_MATCH', 'MATCH', 'UNCLEAR', 'NO_MATCH')),
    machine_source TEXT CHECK (machine_source IN ('RULE', 'LLM', 'HYBRID')),

    -- The reviewer's reason. Required for a downgrade (same rule as rejections:
    -- a downgrade without a reason is a click, not a review) and for any change
    -- to a MUST_HAVE criterion, because that is the one that can sink the
    -- application.
    comment TEXT,

    -- Optional quote the reviewer picked from the CV. When present it becomes
    -- evidence for the new outcome, which is what makes an upgrade scoreable
    -- instead of merely recorded.
    evidence_quote TEXT,
    evidence_page INTEGER,

    reviewed_by UUID NOT NULL REFERENCES auth.users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The profile page and the scoring overlay both ask "newest verdict per
-- result"; the queue asks "which results have a human verdict at all".
CREATE INDEX hr_criterion_verdicts_result_idx
    ON app_private.hr_criterion_verdicts (result_id, created_at DESC);

CREATE INDEX hr_criterion_verdicts_position_idx
    ON app_private.hr_criterion_verdicts (app_position_id, created_at DESC);

-- A machine decision that a human changed is exactly the signal an ML pipeline
-- wants, so make that slice cheap to pull. Partial index keeps it small.
CREATE INDEX hr_criterion_verdicts_changed_idx
    ON app_private.hr_criterion_verdicts (app_position_id, created_at DESC)
    WHERE decided_outcome <> machine_outcome;

COMMENT ON TABLE app_private.hr_criterion_verdicts IS
    'Human verdict on a criterion outcome; the newest row wins. Doubles as the label source for matching ML.';

-- Same posture as hr_criterion_reviews: the backend holds the only key, and
-- "who may decide" is a per-position question answered in the API.
ALTER TABLE app_private.hr_criterion_verdicts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON app_private.hr_criterion_verdicts FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON app_private.hr_criterion_verdicts TO service_role;

-- A downgrade must say why — and so must ANY decision on a MUST_HAVE
-- criterion, whichever direction it goes. A MUST_HAVE verdict can gate the
-- whole application, so "I looked and changed my mind" without a reason is not
-- reviewable by the next person. The API checks the same rule so the error
-- arrives as a sentence, not as a constraint violation.
-- (MUST_HAVE-ness lives on criteria_items, which this table cannot read in a
-- CHECK, so the API enforces it and this constraint covers the downgrade case.)
ALTER TABLE app_private.hr_criterion_verdicts
    ADD CONSTRAINT hr_criterion_verdicts_downgrade_needs_reason
    CHECK (
        NOT (machine_outcome IN ('STRONG_MATCH', 'MATCH')
             AND decided_outcome IN ('UNCLEAR', 'NO_MATCH'))
        OR (comment IS NOT NULL AND length(btrim(comment)) > 0)
    );

-- An upgrade that claims evidence must carry it: a quote with no page is fine
-- (DOCX has no pages), but a page with no quote is a dangling pointer.
ALTER TABLE app_private.hr_criterion_verdicts
    ADD CONSTRAINT hr_criterion_verdicts_quote_required_for_page
    CHECK (evidence_page IS NULL OR (evidence_quote IS NOT NULL AND length(btrim(evidence_quote)) > 0));

-- ---------------------------------------------------------------------------
-- "CV không đọc được" là một trạng thái riêng, không phải "cần HR xác minh"
-- ---------------------------------------------------------------------------
-- Bốn giá trị cũ của `matching_status` đều ngụ ý "máy đã có ý kiến về ứng
-- viên". Trích xuất rỗng (PDF scan không OCR được, tệp chỉ có ảnh) không phải
-- ý kiến nào cả — và gộp nó vào NEEDS_HR_VERIFICATION khiến HR nhận một danh
-- sách 7/7 tiêu chí cần đọc tay, trong khi việc cần làm là xin lại CV.
--
-- Đặt tên giá trị là CV_UNREADABLE (không phải ERROR) vì đây là trạng thái
-- nghiệp vụ có đường ra rõ ràng: ứng viên gửi bản khác, hoặc HR tải lên bản
-- OCR. Nó không phải sự cố hệ thống.
DO $$
DECLARE
    constraint_name TEXT;
BEGIN
    -- Tên constraint do Postgres tự sinh khi định nghĩa inline; tra theo nội
    -- dung thay vì đoán tên, để migration chạy được trên DB đã tạo tay.
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace ns ON ns.oid = rel.relnamespace
    WHERE ns.nspname = 'app_private'
      AND rel.relname = 'assessment_runs'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) LIKE '%matching_status%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE app_private.assessment_runs DROP CONSTRAINT %I', constraint_name);
    END IF;
END $$;

ALTER TABLE app_private.assessment_runs
    ADD CONSTRAINT assessment_runs_matching_status_check
    CHECK (matching_status IN (
        'NOT_ASSESSED', 'NEEDS_HR_VERIFICATION', 'POSSIBLE_MISMATCH',
        'MEETS_MANDATORY', 'CV_UNREADABLE'
    ));

COMMENT ON COLUMN app_private.assessment_runs.matching_status IS
    'CV_UNREADABLE: không trích xuất được chữ từ CV nên chưa chấm. Khác NEEDS_HR_VERIFICATION (máy đã chấm nhưng cần người xác nhận).';
