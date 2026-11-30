# Migration 850: a request's run may spend up to 30.00

Platform owner's decision of 29 Nov 2026 ("a higher cost is fine; I need the information").
Written for the database after 820 (independent of 830 and 840).

Status: **ready, not applied.**

| Changed | Before | After |
|---|---|---|
| `ck_actor_update_subscription_max_usd` (Find New Records and Update Existing Records requests) | 0 < ceiling <= 5.00 | 0 < ceiling <= 30.00 |

Why: an organization update now looks for every missing box in its own site, the public
registers and the web, at up to 1.50 per organization. At 5.00 a 20-organization request reached
three or four organizations a run. Each request still states its own ceiling and stops at it.

## After it is applied (one small code change, same day)

- `agents/collection/subscriptions.py`: `MAX_USD_PER_RUN = 30.0`
- `agents/collection/actor_updates.py` and `agents/config/sources.yaml`:
  `max_usd_per_request_run` 30.00
- `backend/app.py`: the request form's `max_usd_per_run` limit `le=30`
- the guard test `test_update_ceiling_matches_database.py`

Until then the code keeps 5.00, so no request is refused.

## Rehearsal (29 Nov 2026)

On `ghus_840_rehearsal_test`: preflight 3 of 3; apply; ledger; verify 2 of 2; a second apply
refuses; rollback restores the 5.00 constraint; 850 applies again.

## Apply sequence (Supabase SQL editor; one script per run)

1. Tell Nouhaila. Fresh backup with `pg_dump` to `C:\Users\Ismail\GHUS-data\backups`.
2. `preflight.sql`: every row `ok = true`.
3. `../deferred/850_raise_request_run_ceiling.sql`
4. `ledger.sql`
5. `verify.sql`: every row `ok = true`.
6. The code change above, then deploy.

## Rollback

1. Lower any request above 5.00, then `../deferred/rollback/850_raise_request_run_ceiling.sql`.
2. `DELETE FROM architecture_v2_migration_ledger WHERE migration_id = '850';`
