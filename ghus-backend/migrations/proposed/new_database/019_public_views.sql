-- New database, migration 019: the tables also appear under "public" (29 Dec 2026, asked by
-- the platform owner, Ismail Sabbar: Supabase's Table Editor opens on public, so the
-- database looked empty).
--   1. Every table of directory (and parent_link_check) gets a view of the same name in
--      public. A view holds no data: it shows the table as it is at that moment. The tables
--      stay in directory, where the platform, the writer and the safety rules use them.
--   2. Closed to the web: Supabase serves public through its Data API, and directory has
--      account emails. The API's roles (anon, authenticated, service_role) get no access,
--      and each view checks the reader's own rights on the table (security_invoker).
--   3. directory.show_in_public() makes the views again. A later migration that adds, drops
--      or retypes a column runs, in this order:
--          SELECT directory.hide_from_public();   -- a view blocks dropping or retyping
--          ALTER TABLE directory. ... ;
--          SELECT directory.show_in_public();
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/019_public_views.sql.
BEGIN;

CREATE FUNCTION directory.hide_from_public() RETURNS integer
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    t text;
    n integer := 0;
BEGIN
    -- Only the views made here: they carry this comment.
    FOR t IN SELECT c.relname FROM pg_catalog.pg_class c
              WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'v'
                AND pg_catalog.obj_description(c.oid, 'pg_class') LIKE 'Shows directory.%' LOOP
        EXECUTE format('DROP VIEW public.%I', t);
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;
COMMENT ON FUNCTION directory.hide_from_public() IS 'Removes the views show_in_public() made (019). No data is in them.';

CREATE FUNCTION directory.show_in_public() RETURNS integer
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    t text;
    reader text;
    n integer := 0;
BEGIN
    PERFORM directory.hide_from_public();
    FOR t IN SELECT c.relname FROM pg_catalog.pg_class c
              WHERE c.relnamespace = 'directory'::regnamespace AND c.relkind IN ('r', 'v')
              ORDER BY c.relname LOOP
        -- Fails by itself if public already has something of that name: never replaced.
        EXECUTE format('CREATE VIEW public.%1$I WITH (security_invoker = true) AS SELECT * FROM directory.%1$I', t);
        EXECUTE format('COMMENT ON VIEW public.%1$I IS %2$L', t,
                       'Shows directory.' || t || ' (019). The table itself is in the directory schema.');
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC', t);
        FOR reader IN SELECT rolname FROM pg_catalog.pg_roles
                       WHERE rolname IN ('anon', 'authenticated', 'service_role') LOOP
            EXECUTE format('REVOKE ALL ON public.%I FROM %I', t, reader);
        END LOOP;
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;
COMMENT ON FUNCTION directory.show_in_public() IS 'One view in public per table of directory, closed to the Data API''s roles (019). Run again after a table changes.';

SELECT directory.show_in_public();

-- Checks before committing.
DO $$
DECLARE
    open_views text;
BEGIN
    SELECT string_agg(c.relname || ' (' || r.rolname || ')', ', ') INTO open_views
      FROM pg_class c CROSS JOIN pg_roles r
     WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'v'
       AND obj_description(c.oid, 'pg_class') LIKE 'Shows directory.%'
       AND r.rolname IN ('anon', 'authenticated', 'service_role')
       AND has_table_privilege(r.oid, c.oid, 'SELECT, INSERT, UPDATE, DELETE');
    IF open_views IS NOT NULL THEN
        RAISE EXCEPTION '019: still open to the Data API: %', open_views;
    END IF;
END $$;
COMMIT;
