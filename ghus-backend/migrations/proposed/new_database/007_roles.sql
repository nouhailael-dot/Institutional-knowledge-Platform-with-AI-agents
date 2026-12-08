-- New database, migration 007: the three roles and what each may do (8 Dec 2026).
-- Copied from the live platform's roles (deferred/700_compass_accounts.sql): admin,
-- editor, viewer, with the same permission codes. directory.role was created by 002
-- but nothing filled it, and every app_user must name a role, so no account can be
-- added before this. No user is created here.
-- Rollback: rollback/007_roles.sql.
BEGIN;
INSERT INTO directory.role (code, label, description, permissions) VALUES
    ('admin', 'Admin', 'Full access, user management, all usage and costs', ARRAY[
        'records.view', 'ask.use', 'maps.view', 'dashboard.view', 'usage.view_own',
        'maps.create', 'requests.view', 'requests.create', 'datafeed.import',
        'review.view', 'review.decide', 'records.edit', 'notes.write', 'records.remove',
        'records.delete_permanent', 'usage.view_all', 'audit.view_all', 'users.manage',
        'settings.admin']),
    ('editor', 'Editor / Reviewer', 'Works on the shared database; cannot manage users or security settings', ARRAY[
        'records.view', 'ask.use', 'maps.view', 'dashboard.view', 'usage.view_own',
        'maps.create', 'requests.view', 'requests.create', 'datafeed.import',
        'review.view', 'review.decide', 'records.edit', 'notes.write', 'records.remove',
        'records.delete_permanent']),
    ('viewer', 'Viewer', 'Read-only: browse records, Ask Compass, authorized maps', ARRAY[
        'records.view', 'ask.use', 'maps.view', 'dashboard.view', 'usage.view_own']);
COMMIT;
