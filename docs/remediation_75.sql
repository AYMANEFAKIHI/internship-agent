-- REMEDIATION (NOT EXECUTED). Review, then run it yourself in the Supabase SQL editor.
-- Scope: the 20 applications approved with the invalid mock draft "75".
-- Verified read-only on 2026-12-20: all 20 are source='contacts', status='approved', draft = '75' (2 chars), have a recipient email.
-- The 6 other approved rows (palantir x5, datadog x1: drafts 1228-1461 chars, no email, manual portal) are NOT touched.
-- Result: the 20 go back to 'drafted' (blocked, shown as "a corriger" in the dashboard, NOT approvable), their bad draft is blanked,
-- and each change is logged in events. `agent redraft` then regenerates them and re-validates before they can reach pending_approval.

BEGIN;

-- 1. Safety check: abort unless exactly 20 rows match.
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM applications
   WHERE status = 'approved' AND source = 'contacts' AND draft = '75';
  IF n <> 20 THEN
    RAISE EXCEPTION 'expected 20 rows, found % : aborting, nothing changed', n;
  END IF;
END $$;

-- 2. Evidence log first (append-only), same transaction.
INSERT INTO events (ts, dedup_key, event, detail)
SELECT now(), dedup_key, 'remediated_invalid_draft', 'status approved->drafted: draft was the mock text "75" (audit 2026-12-20)'
  FROM applications
 WHERE status = 'approved' AND source = 'contacts' AND draft = '75';

-- 3. The fix. The WHERE clause repeats the exact predicate so no legitimate row can be affected.
UPDATE applications
   SET status = 'drafted', draft = '', doc_check = 'A CORRIGER: brouillon invalide (mock "75") remplace par un brouillon vide'
 WHERE status = 'approved' AND source = 'contacts' AND draft = '75';

-- 4. Post-check: nothing approved may remain with a short draft, and the 6 legitimate rows are still approved.
DO $$
DECLARE bad int; ok int;
BEGIN
  SELECT count(*) INTO bad FROM applications WHERE status = 'approved' AND length(coalesce(draft,'')) < 500 AND source = 'contacts';
  SELECT count(*) INTO ok  FROM applications WHERE status = 'approved' AND source IN ('lever:palantir','greenhouse:datadog');
  IF bad <> 0 OR ok <> 6 THEN
    RAISE EXCEPTION 'post-check failed (bad=%, legit approved=%): rolling back', bad, ok;
  END IF;
END $$;

COMMIT;
-- Afterwards (quota permitting): LLM_PROVIDER=gemini agent redraft   -> regenerates 'drafted' rows with an empty draft,
-- validates each letter, and only valid ones move to 'pending_approval'.
