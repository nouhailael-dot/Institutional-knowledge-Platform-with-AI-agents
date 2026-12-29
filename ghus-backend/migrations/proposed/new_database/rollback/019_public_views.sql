-- Rollback of 019: the views in public go; no data is in them.
BEGIN;
SELECT directory.hide_from_public();
DROP FUNCTION directory.show_in_public();
DROP FUNCTION directory.hide_from_public();
COMMIT;
