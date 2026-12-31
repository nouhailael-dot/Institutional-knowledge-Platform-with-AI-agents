"""Compass accounts on the new database (schema ``directory``), 31 Dec 2026.

The same questions and answers as ``AccountsStore`` (the live platform's ``compass`` tables),
read from the new database's own tables, so the pages, the sign-in and the routes are one code:

    a person, their role, status, invitation, preferences   app_user, role
    what they brought in                                     owner_user_id of record and request
    who verified, edited, deleted                            decision
    messages                                                 notification
    sign-ins, account changes and every action               audit (never changed or removed)
    spending                                                 usage, one row per AI call

* An invitation is the person's own row (decided 4 Dec 2026): status Invited until they accept,
  Revoked when withdrawn, ``invitation_expires_at`` its deadline, ``role`` the role it gives. Its
  id is the person's id, and its history is in audit.
* Ownership is written by whoever creates the thing (the writer, the map store, the request
  store), in the same transaction. ``claim_owner`` only completes an owner that is missing.
* Spending is already recorded call by call, so ``record_usage`` has nothing to add.

Which store the platform uses: ``src.accounts.store.open_store``.
"""

from __future__ import annotations

import ipaddress
import json
from uuid import UUID

import psycopg

from src.accounts.store import Account, AccountError, AccountsStore, _utcnow

# How the pages name a record, and the new database's type.
RECORD_TYPES = {"actor": "organization", "event": "event", "person": "person", "hub": "hub"}
PAGE_TYPES = {v: k for k, v in RECORD_TYPES.items()}
# What a person starts, and its kind of request. A map and an import are named by their run.
REQUEST_KINDS = {"map": "Explore and Map", "request": "Update request", "import": "Data Feed import"}
BY_RUN = ("map", "import")
STATUS = {"Invited": "invited", "Revoked": "invited", "Active": "active", "Deactivated": "deactivated"}
# record.origin in the words the pages use for "how it came in".
ORIGIN_WORDS = {"Explore and Map": "mapped", "Data Feed": "imported", "Imported": "imported",
                "Monitor and Update": "discovered", "Hub detection": "discovered",
                "Updating agent": "discovered", "Manual": "created"}
START_WORDS = {"map": "created", "request": "requested", "import": "imported"}
# directory.run.status in the words of the live platform's runs.
RUN_STATUS = {"Running": "running", "Waiting for budget": "attention", "Stopped": "attention",
              "Finished": "succeeded", "Failed": "failed"}
MANAGES = ("EXISTS (SELECT 1 FROM directory.role mr WHERE mr.code = p.role "
           "AND 'users.manage' = ANY (mr.permissions))")
# A deactivated account: its data is shown nowhere but Users (GHUS, 29 Nov 2026).
HIDDEN_ACCOUNTS = "SELECT h.user_id FROM directory.app_user h WHERE h.status = 'Deactivated'"


def _uuid(value) -> str | None:
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


def _address(client: str | None) -> str | None:
    """The client's address when it is one (audit.client_addr holds nothing else)."""
    try:
        return str(ipaddress.ip_address(str(client))) if client else None
    except ValueError:
        return None


def _shown_id(entity_type: str, value: str) -> str:
    """A map is named by its run's id without dashes, as the map pages write it."""
    return value.replace("-", "") if entity_type == "map" else value


class DirectoryAccountsStore(AccountsStore):

    # -- people ---------------------------------------------------------------------
    def account(self, user_id: str) -> Account | None:
        now = self._clock()
        with self._lock:
            hit = self._cache.get(user_id)
            if hit and hit[0] > now:
                return hit[1]
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT p.user_id::text, p.email, coalesce(p.full_name, p.email), p.role, r.label, p.status,
                       coalesce(r.permissions, '{}'), extract(epoch FROM p.sessions_valid_after)::float8
                  FROM directory.app_user p LEFT JOIN directory.role r ON r.code = p.role
                 WHERE p.user_id = %s::uuid""", (user_id,))
            row = cur.fetchone()
        found = None
        if row is not None:
            waiting = STATUS[row[5]] == "invited"        # the role is given on accepting
            found = Account(user_id=row[0], email=row[1], full_name=row[2],
                            role_code=None if waiting else row[3], role_label=None if waiting else row[4],
                            status=STATUS[row[5]], sessions_valid_after=row[7],
                            permissions=frozenset() if waiting else frozenset(row[6]))
        with self._lock:
            self._cache[user_id] = (now + self.CACHE_SECONDS, found)
        return found

    def end_sessions(self, user_id: str, *, before: float) -> None:
        with self.connect() as conn:
            conn.execute("""UPDATE directory.app_user
                              SET sessions_valid_after = GREATEST(COALESCE(sessions_valid_after, '-infinity'),
                                                                  to_timestamp(%s))
                            WHERE user_id = %s::uuid""", (before, user_id))
        self.forget(user_id)

    def mark_login(self, user_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE directory.app_user SET last_login_at = now() WHERE user_id = %s::uuid",
                         (user_id,))

    def roles(self) -> list[dict]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT code, label, description, permissions FROM directory.role ORDER BY code")
            return [{"code": c, "label": l, "description": d, "permissions": sorted(p or [])}
                    for c, l, d, p in cur.fetchall()]

    # -- users and invitations --------------------------------------------------------
    _USERS_SQL = """
        SELECT p.user_id::text, p.email, coalesce(p.full_name, p.email), p.role, r.label, p.status,
               p.created_at, p.last_login_at, p.deactivated_at, p.invitation_expires_at, i.full_name
          FROM directory.app_user p
          LEFT JOIN directory.role r ON r.code = p.role
          LEFT JOIN directory.app_user i ON i.user_id = p.invited_by
    """

    @staticmethod
    def _user_row(row) -> dict:
        (user_id, email, name, role, label, stored, created, last_login, deactivated, expires, inviter) = row
        status = STATUS[stored]
        waiting, invitation = status == "invited", None
        if waiting or inviter:
            state = ("accepted" if not waiting else "revoked" if stored == "Revoked"
                     else "expired" if expires is not None and expires <= _utcnow() else "open")
            invitation = {"invitation_id": user_id, "state": state, "created_at": created,
                          "expires_at": expires, "invited_by": inviter or "Compass setup", "role": role}
        shown = status
        if waiting and invitation["state"] != "open":
            shown = f"invitation {invitation['state']}"
        return {"user_id": user_id, "email": email, "full_name": name, "role": None if waiting else role,
                "role_label": None if waiting else label, "status": status, "status_label": shown,
                "created_at": created, "last_login_at": last_login, "deactivated_at": deactivated,
                "invitation": invitation}

    def users(self) -> list[dict]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(self._USERS_SQL + " ORDER BY lower(coalesce(p.full_name, p.email))")
            return [self._user_row(r) for r in cur.fetchall()]

    def record_invitation(self, *, user_id: str, email: str, full_name: str, role_code: str,
                          invited_by: str | None, days: float, bootstrap: bool = False) -> dict:
        """The person's row, status Invited, with the role they get on accepting. The first
        administrator's (``bootstrap``) is the one with nobody as its inviter."""
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (email,))
            self._known_role(cur, role_code)
            cur.execute("""
                INSERT INTO directory.app_user (user_id, email, full_name, role, status, invited_by,
                                                invitation_expires_at)
                VALUES (%s::uuid, %s, %s, %s, 'Invited', %s::uuid, now() + make_interval(secs => %s))
                RETURNING user_id::text, invitation_expires_at
            """, (user_id, email, full_name, role_code, None if bootstrap else invited_by, days * 86400))
            invitation_id, expires = cur.fetchone()
        return {"invitation_id": invitation_id, "expires_at": expires}

    @staticmethod
    def _known_role(cur, role_code: str) -> None:
        cur.execute("SELECT 1 FROM directory.role WHERE code = %s", (role_code,))
        if cur.fetchone() is None:
            raise AccountError("Unknown role.", 400)

    def invitation(self, invitation_id: str) -> dict | None:
        found = self.user(invitation_id) if _uuid(invitation_id) else None
        if found is None or found["invitation"] is None:
            return None
        state = found["invitation"]
        return {"invitation_id": state["invitation_id"], "email": found["email"], "full_name": found["full_name"],
                "role_code": state["role"], "user_id": found["user_id"], "expires_at": state["expires_at"],
                "accepted_at": found["created_at"] if state["state"] == "accepted" else None,
                "revoked_at": found["created_at"] if state["state"] == "revoked" else None,
                "expired": state["state"] == "expired"}

    def revoke_invitation(self, invitation_id: str, *, by: str) -> dict:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE directory.app_user SET status = 'Revoked' WHERE user_id = %s::uuid "
                        "AND status = 'Invited' RETURNING email, user_id::text", (_uuid(invitation_id),))
            row = cur.fetchone()
        if row is None:
            raise AccountError("That invitation was already accepted or revoked.", 409)
        return {"email": row[0], "user_id": row[1]}

    def reissue_invitation(self, invitation_id: str, *, by: str, days: float) -> dict:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT status FROM directory.app_user WHERE user_id = %s::uuid FOR UPDATE",
                        (_uuid(invitation_id),))
            row = cur.fetchone()
            if row is None:
                raise AccountError("Unknown invitation.", 404)
            if STATUS[row[0]] != "invited":
                raise AccountError("That person already accepted. Nothing to resend.", 409)
            cur.execute("""
                UPDATE directory.app_user SET status = 'Invited', invited_by = %s::uuid,
                       invitation_expires_at = now() + make_interval(secs => %s)
                 WHERE user_id = %s::uuid
             RETURNING user_id::text, invitation_expires_at, email, full_name
            """, (by, days * 86400, _uuid(invitation_id)))
            user_id, expires, email, name = cur.fetchone()
        return {"invitation_id": user_id, "expires_at": expires, "email": email, "full_name": name,
                "user_id": user_id}

    @staticmethod
    def _open_invitation(cur, user_id: str, *, lock: bool):
        cur.execute("SELECT user_id, role, coalesce(invitation_expires_at <= now(), false), status "
                    "FROM directory.app_user WHERE user_id = %s::uuid" + (" FOR UPDATE" if lock else ""),
                    (user_id,))
        row = cur.fetchone()
        if row is None:
            raise AccountError("This invitation is not valid.", 403)
        found, role, expired, status = row
        if status in ("Active", "Deactivated"):
            raise AccountError("This invitation was already used. Sign in instead.", 409)
        if status == "Revoked":
            raise AccountError("This invitation was withdrawn. Ask a Compass administrator.", 403)
        if expired:
            raise AccountError("This invitation has expired. Ask a Compass administrator to "
                               "send a new one.", 403)
        return found, role

    def accept_invitation(self, user_id: str, *, full_name: str | None) -> Account:
        with self.connect() as conn, conn.cursor() as cur:
            self._open_invitation(cur, user_id, lock=True)
            cur.execute("UPDATE directory.app_user SET status = 'Active', "
                        "full_name = COALESCE(NULLIF(btrim(%s), ''), full_name) WHERE user_id = %s::uuid",
                        (full_name, user_id))
        self.forget(user_id)
        return self.account(user_id)  # type: ignore[return-value]

    # -- role, activation ---------------------------------------------------------------
    @staticmethod
    def _managers_left(cur, *, without: str) -> int:
        cur.execute(f"SELECT p.user_id FROM directory.app_user p WHERE p.status = 'Active' "
                    f"AND p.user_id <> %s::uuid AND {MANAGES} FOR UPDATE OF p", (without,))
        return len(cur.fetchall())

    def _locked_profile(self, cur, user_id: str):
        cur.execute("SELECT status, role, full_name FROM directory.app_user WHERE user_id = %s::uuid FOR UPDATE",
                    (_uuid(user_id),))
        row = cur.fetchone()
        if row is None:
            raise AccountError("Unknown user.", 404)
        return STATUS[row[0]], row[1], row[2]

    def _manages(self, cur, role_code: str | None) -> bool:
        cur.execute("SELECT 1 FROM directory.role WHERE code = %s AND 'users.manage' = ANY (permissions)",
                    (role_code,))
        return cur.fetchone() is not None

    _MANAGERS_LOCK = "SELECT pg_advisory_xact_lock(hashtext('directory.managers'))"
    _LAST_MANAGER = "Compass needs at least one active administrator. Give another person that role first."

    def set_role(self, user_id: str, role_code: str) -> tuple[str | None, str]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(self._MANAGERS_LOCK)
            status, old, _ = self._locked_profile(cur, user_id)
            self._known_role(cur, role_code)
            if (status == "active" and self._manages(cur, old) and not self._manages(cur, role_code)
                    and self._managers_left(cur, without=user_id) == 0):
                raise AccountError(self._LAST_MANAGER, 409)
            cur.execute("UPDATE directory.app_user SET role = %s WHERE user_id = %s::uuid", (role_code, user_id))
        self.forget(user_id)
        return old, role_code

    def deactivate(self, user_id: str, *, by: str) -> None:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(self._MANAGERS_LOCK)
            status, role, _ = self._locked_profile(cur, user_id)
            if status == "deactivated":
                raise AccountError("That account is already deactivated.", 409)
            if status == "invited":
                raise AccountError("That person has not accepted yet. Revoke the invitation instead.", 409)
            if self._manages(cur, role) and self._managers_left(cur, without=user_id) == 0:
                raise AccountError(self._LAST_MANAGER, 409)
            cur.execute("UPDATE directory.app_user SET status = 'Deactivated', deactivated_at = now(), "
                        "deactivated_by = %s::uuid, sessions_valid_after = now() WHERE user_id = %s::uuid",
                        (by, user_id))
        self.forget(user_id)

    def activate(self, user_id: str) -> None:
        with self.connect() as conn, conn.cursor() as cur:
            status, _role, _ = self._locked_profile(cur, user_id)
            if status != "deactivated":
                raise AccountError("Only a deactivated account can be activated.", 409)
            cur.execute("UPDATE directory.app_user SET status = 'Active', deactivated_at = NULL, "
                        "deactivated_by = NULL WHERE user_id = %s::uuid", (user_id,))
        self.forget(user_id)

    def update_profile(self, user_id: str, *, full_name: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE directory.app_user SET full_name = %s WHERE user_id = %s::uuid",
                         (full_name, user_id))
        self.forget(user_id)

    def active_manager_count(self) -> int:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM directory.app_user p WHERE p.status = 'Active' AND {MANAGES}")
            return int(cur.fetchone()[0])

    def open_bootstrap_invitations(self) -> int:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM directory.app_user p WHERE p.status = 'Invited' "
                        f"AND p.invited_by IS NULL AND p.invitation_expires_at > now() AND {MANAGES}")
            return int(cur.fetchone()[0])

    # -- who brought it in ----------------------------------------------------------------
    # (entity id, owner, origin, since) of one kind of thing, narrowed by {where}.
    @staticmethod
    def _owned_sql(entity_type: str, where: str = "true") -> str:
        if entity_type in RECORD_TYPES:
            return (f"SELECT x.record_id::text, x.owner_user_id::text, x.origin, x.created_at "
                    f"FROM directory.record x WHERE x.record_type = '{RECORD_TYPES[entity_type]}' "
                    f"AND x.deleted_at IS NULL AND x.merged_into IS NULL AND {where}")
        kind = REQUEST_KINDS[entity_type]
        if entity_type in BY_RUN:
            return (f"SELECT u.run_id::text, x.owner_user_id::text, NULL, u.started_at FROM directory.run u "
                    f"JOIN directory.request x ON x.request_id = u.request_id "
                    f"WHERE x.kind = '{kind}' AND u.parent_run_id IS NULL AND {where}")
        return (f"SELECT x.request_id::text, x.owner_user_id::text, NULL, x.created_at "
                f"FROM directory.request x WHERE x.kind = '{kind}' AND {where}")

    def claim_owner(self, *, entity_type: str, entity_id: str, owner_user_id: str, origin: str,
                    source_ref: str | None = None) -> bool:
        """Whether this person is its owner. What creates a map, a request, an import or a
        record names its owner itself; one with none is completed here, never replaced. A
        record's owner is only ever set by the writer (AGENTS.md rule 1)."""
        found = _uuid(entity_id)
        if found is None:
            return False
        if entity_type in REQUEST_KINDS:
            column = "run" if entity_type in BY_RUN else "request"
            which = ("x.request_id = (SELECT u.request_id FROM directory.run u WHERE u.run_id = %s::uuid)"
                     if column == "run" else "x.request_id = %s::uuid")
            with self.connect() as conn:
                conn.execute(f"UPDATE directory.request x SET owner_user_id = %s::uuid "
                             f"WHERE x.owner_user_id IS NULL AND x.kind = %s AND {which}",
                             (owner_user_id, REQUEST_KINDS[entity_type], found))
        return self.owner_of(entity_type, found) == owner_user_id

    def owner_of(self, entity_type: str, entity_id: str) -> str | None:
        found = _uuid(entity_id)
        if found is None:
            return None
        if entity_type in RECORD_TYPES:
            query = "SELECT owner_user_id::text FROM directory.record WHERE record_id = %s::uuid"
        elif entity_type in BY_RUN:                       # a people search belongs with its map
            query = ("SELECT q.owner_user_id::text FROM directory.run u JOIN directory.request q "
                     "ON q.request_id = u.request_id WHERE u.run_id = %s::uuid")
        else:
            query = "SELECT owner_user_id::text FROM directory.request WHERE request_id = %s::uuid"
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(query, (found,))
            row = cur.fetchone()
        return row[0] if row else None

    def owner_ids(self, entity_type: str) -> dict[str, str]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(self._owned_sql(entity_type, "x.owner_user_id IS NOT NULL"))
            return {_shown_id(entity_type, r[0]): r[1] for r in cur.fetchall()}

    def owners(self, entity_type: str) -> dict[str, dict]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT user_id::text, coalesce(full_name, email) FROM directory.app_user "
                        "WHERE status <> 'Deactivated'")
            names = dict(cur.fetchall())
            cur.execute(self._owned_sql(entity_type, "x.owner_user_id IS NOT NULL"))
            return {_shown_id(entity_type, eid): {"owner_user_id": uid, "owner": names[uid], "owned_since": at,
                                                  "origin": self._origin(entity_type, origin)}
                    for eid, uid, origin, at in cur.fetchall() if uid in names}

    @staticmethod
    def _origin(entity_type: str, origin: str | None) -> str:
        return START_WORDS.get(entity_type) or ORIGIN_WORDS.get(origin or "", "created")

    def owned_by(self, user_id: str, entity_type: str | None = None) -> list[dict]:
        kinds = [entity_type] if entity_type else [*RECORD_TYPES, *REQUEST_KINDS]
        out = []
        with self.connect() as conn, conn.cursor() as cur:
            for kind in kinds:
                cur.execute(self._owned_sql(kind, "x.owner_user_id = %s::uuid"), (user_id,))
                out += [{"entity_type": kind, "entity_id": _shown_id(kind, eid), "source_ref": None,
                         "origin": self._origin(kind, origin), "recorded_at": at}
                        for eid, _uid, origin, at in cur.fetchall()]
        return sorted(out, key=lambda o: o["recorded_at"], reverse=True)

    def check_owners(self) -> dict[str, str]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT reference, user_id::text FROM directory.usage "
                        "WHERE kind = 'Record check' AND reference IS NOT NULL AND user_id IS NOT NULL")
            return dict(cur.fetchall())

    def deletion_owner(self, deletion_id: str) -> str | None:
        """Who deleted it: a deletion is named by its decision."""
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT by_user_id::text FROM directory.decision "
                        "WHERE decision_id = %s::uuid AND action = 'Delete'", (_uuid(deletion_id),))
            row = cur.fetchone()
        return row[0] if row else None

    def review_run_links(self, run_ids: list[str]) -> dict[str, dict]:
        runs = {r.split(":", 1)[1]: r for r in run_ids if r.startswith(("discovery:", "actor-update:"))}
        runs = {k: v for k, v in runs.items() if _uuid(k)}
        if not runs:
            return {}
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT run_id::text, request_id::text FROM directory.run WHERE run_id = ANY(%s::uuid[])",
                        (list(runs),))
            return {runs[run]: {"request": request, "check": None} for run, request in cur.fetchall()}

    def owned_imports(self, user_id: str | None = None, run_id: str | None = None) -> list[dict]:
        return []                       # the writer makes the importer the owner as it saves

    # -- audit ----------------------------------------------------------------------------
    def audit(self, *, action: str, account: Account | None, label: str | None = None,
              entity_type: str | None = None, entity_id: str | None = None,
              detail: dict | None = None, client: str | None = None) -> None:
        """One entry of the permanent history. What it is about is kept in its detail."""
        kept = {**(detail or {}), **({"entity_type": entity_type} if entity_type else {}),
                **({"entity_id": str(entity_id)} if entity_id else {})}
        with self.connect() as conn:
            conn.execute("INSERT INTO directory.audit (user_id, user_label, action, detail, client_addr) "
                         "VALUES (%s::uuid, %s, %s, %s::jsonb, %s::inet)",
                         (account.user_id if account else None,
                          label or (account.full_name if account else "Not recorded"), action,
                          json.dumps(kept, default=str), _address(client)))

    def audit_entries(self, *, user_id: str | None = None, actions: tuple[str, ...] = (),
                      entity_type: str | None = None, entity_id: str | None = None,
                      limit: int = 200) -> list[dict]:
        clauses, params = [f"(a.user_id IS NULL OR a.user_id NOT IN ({HIDDEN_ACCOUNTS}))"], []
        if user_id:
            clauses.append("a.user_id = %s::uuid"); params.append(user_id)
        if actions:
            clauses.append("(" + " OR ".join("a.action LIKE %s" for _ in actions) + ")")
            params.extend(f"{prefix}%" for prefix in actions)
        for name, value in (("entity_type", entity_type), ("entity_id", entity_id)):
            if value:
                clauses.append(f"a.detail->>'{name}' = %s"); params.append(value)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(f"""
                SELECT a.audit_id, a.occurred_at, a.user_id::text, a.user_label, a.action,
                       a.detail->>'entity_type', a.detail->>'entity_id',
                       coalesce(a.detail, '{{}}'::jsonb) - 'entity_type' - 'entity_id'
                  FROM directory.audit a WHERE {' AND '.join(clauses)}
                 ORDER BY a.audit_id DESC LIMIT %s
            """, (*params, max(1, min(int(limit), 1000))))
            keys = ("audit_id", "occurred_at", "user_id", "user_label", "action", "entity_type",
                    "entity_id", "detail")
            return [dict(zip(keys, row)) for row in cur.fetchall()]

    _NAME_SQL = {
        "user": "SELECT user_id::text, full_name FROM directory.app_user WHERE user_id = ANY(%s::uuid[])",
        "request": "SELECT request_id::text, title FROM directory.request WHERE request_id = ANY(%s::uuid[])",
        **{kind: "SELECT record_id::text, name FROM directory.record WHERE record_id = ANY(%s::uuid[])"
           for kind in RECORD_TYPES},
        **{kind: "SELECT u.run_id::text, q.title FROM directory.run u JOIN directory.request q "
                 "ON q.request_id = u.request_id WHERE u.run_id = ANY(%s::uuid[])" for kind in BY_RUN}}

    def entity_names(self, ids_by_type: dict[str, set[str]]) -> dict[tuple[str, str], str]:
        names: dict[tuple[str, str], str] = {}
        with self.connect() as conn, conn.cursor() as cur:
            for kind, ids in ids_by_type.items():
                wanted = {_uuid(i): str(i) for i in ids if _uuid(i)}      # answered as it was asked
                if kind in self._NAME_SQL and wanted:
                    cur.execute(self._NAME_SQL[kind], (list(wanted),))
                    names.update({(kind, wanted[i]): name for i, name in cur.fetchall() if name})
        return names

    # -- preferences and notifications ---------------------------------------------------------
    def preferences(self, user_id: str) -> dict:
        from src.accounts.preferences import complete
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT preferences FROM directory.app_user WHERE user_id = %s::uuid", (user_id,))
            row = cur.fetchone()
        return complete(row[0] if row else {})

    def set_preferences(self, user_id: str, preferences: dict) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE directory.app_user SET preferences = %s::jsonb WHERE user_id = %s::uuid",
                         (json.dumps(preferences), user_id))

    def add_notification(self, *, user_id: str, kind: str, title: str, body: str = "",
                         link: str | None = None, dedupe_key: str, email_requested: bool = False) -> bool:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO directory.notification (user_id, kind, title, body, link, dedupe_key, email_requested)
                VALUES (%s::uuid, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, dedupe_key) DO NOTHING RETURNING notification_id
            """, (user_id, kind, title[:200], body[:2000], link, dedupe_key[:200], email_requested))
            return cur.fetchone() is not None

    def notifications(self, user_id: str, *, limit: int = 50, unread_only: bool = False) -> dict:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT notification_id::text, created_at, kind, title, body, link, read_at
                  FROM directory.notification WHERE user_id = %s::uuid AND (NOT %s OR read_at IS NULL)
                 ORDER BY created_at DESC, notification_id LIMIT %s
            """, (user_id, unread_only, max(1, min(limit, 200))))
            keys = ("id", "created_at", "kind", "title", "body", "link", "read_at")
            items = [dict(zip(keys, row)) for row in cur.fetchall()]
            cur.execute("SELECT count(*) FROM directory.notification WHERE user_id = %s::uuid AND read_at IS NULL",
                        (user_id,))
            unread = int(cur.fetchone()[0])
        return {"unread": unread, "items": items}

    def mark_read(self, user_id: str, notification_id=None) -> int:
        one = _uuid(notification_id) if notification_id is not None else None
        if notification_id is not None and one is None:
            return 0
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                UPDATE directory.notification SET read_at = now()
                 WHERE user_id = %s::uuid AND read_at IS NULL AND (%s::uuid IS NULL OR notification_id = %s::uuid)
            """, (user_id, one, one))
            return cur.rowcount

    _EMAILS_SQL = """
        SELECT n.notification_id::text, p.email, coalesce(p.full_name, p.email), n.title, n.body, n.link, n.created_at
          FROM directory.notification n JOIN directory.app_user p ON p.user_id = n.user_id
         WHERE n.email_requested AND n.emailed_at IS NULL AND p.status = 'Active'
         ORDER BY n.created_at LIMIT %s"""

    # -- what a person's work is doing -------------------------------------------------------------
    def request_runs(self, user_id: str, *, days: int = 14) -> list[dict]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT q.request_id::text, q.title, u.run_id::text, u.status, u.started_at, u.finished_at,
                       u.error, u.counts, coalesce(q.scope->>'mode', '') = 'update'
                  FROM directory.run u JOIN directory.request q ON q.request_id = u.request_id
                 WHERE q.kind = 'Update request' AND q.owner_user_id = %s::uuid
                   AND (u.finished_at IS NULL OR u.finished_at > now() - make_interval(days => %s))
                 ORDER BY COALESCE(u.finished_at, u.started_at) DESC LIMIT 50
            """, (user_id, days))
            return [{"request_id": request, "title": title, "run_id": run, "status": RUN_STATUS[status],
                     "started_at": started, "finished_at": finished, "reason": error,
                     "found": int((counts or {}).get("found") or 0), "staged": 0,
                     "for_review": int((counts or {}).get("review_items") or 0), "is_update": update}
                    for request, title, run, status, started, finished, error, counts, update in cur.fetchall()]

    def requests_due(self, user_id: str, *, hours: int = 24) -> list[dict]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT request_id::text, title, next_due_at FROM directory.request
                 WHERE kind = 'Update request' AND owner_user_id = %s::uuid AND status = 'Active'
                   AND next_due_at BETWEEN now() AND now() + make_interval(hours => %s)
            """, (user_id, hours))
            return [{"request_id": i, "title": t, "next_due_at": d} for i, t, d in cur.fetchall()]

    def record_trail(self, entity_type: str, entity_id: str) -> dict:
        found, people = _uuid(entity_id), "JOIN directory.app_user p ON p.user_id = {} AND p.status <> 'Deactivated'"
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT coalesce(p.full_name, p.email), x.origin, x.created_at FROM directory.record x "
                        + people.format("x.owner_user_id") + " WHERE x.record_id = %s::uuid", (found,))
            owner = cur.fetchone()

            def latest(*actions):
                cur.execute("SELECT coalesce(p.full_name, p.email), d.decided_at, lower(d.action) FROM "
                            "directory.decision d " + people.format("d.by_user_id") + " WHERE d.record_id = %s::uuid "
                            "AND d.action = ANY(%s) ORDER BY d.decided_at DESC LIMIT 1", (found, list(actions)))
                return cur.fetchone()
            verified, edited = latest("Verify", "Approve hub"), latest("Edit")
        return {"owner": {"name": owner[0], "origin": self._origin(entity_type, owner[1]), "at": owner[2]}
                if owner else None,
                "reviewed_by": {"name": verified[0], "at": verified[1], "decision": verified[2]}
                if verified else None,
                "last_edited_by": {"name": edited[0], "at": edited[1]} if edited else None}

    # -- usage: every AI call is a row of its own -----------------------------------------------------
    def record_usage(self, **_operation) -> bool:
        return False                                      # the calls themselves are recorded

    def usage_events(self) -> list[dict]:
        return []

    def run_ledger(self) -> list[dict]:
        return []

    def datafeed_ledger(self) -> list[dict]:
        return []

    _CALLS_SQL = f"""
        SELECT u.usage_id, u.occurred_at, u.user_id::text, p.full_name, u.kind, u.reference, u.run_id::text,
               u.status, u.cost_usd::float8, coalesce(u.reserved_usd, 0)::float8, u.cost_basis,
               coalesce(u.input_tokens, 0) + coalesce(u.output_tokens, 0), r.status, r.trigger,
               r.parent_run_id IS NOT NULL, q.scope->>'mode', r.map_status
          FROM directory.usage u
          LEFT JOIN directory.app_user p ON p.user_id = u.user_id
          LEFT JOIN directory.run r ON r.run_id = u.run_id
          LEFT JOIN directory.request q ON q.request_id = r.request_id
         WHERE u.user_id IS NULL OR u.user_id NOT IN ({HIDDEN_ACCOUNTS})
         ORDER BY u.occurred_at, u.usage_id"""

    def operations(self) -> list[dict]:
        """Every paid operation: a run's calls together, a question or a check on its own."""
        from src.accounts.usage import FEATURES, NOT_RECORDED
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(self._CALLS_SQL)
            rows = cur.fetchall()
        grouped: dict[tuple, dict] = {}
        for (usage_id, at, uid, name, kind, reference, run, status, cost, reserved, priced_by, tokens, run_status,
             run_trigger, people_search, mode, map_status) in rows:
            alone = kind in ("Ask", "Record check") or not run
            key = (kind, str(usage_id) if alone else run)
            op = grouped.get(key)
            if op is None:
                feature, because = {
                    "Explore and Map": (FEATURES["people_search"], "started the search") if people_search
                    else (FEATURES["map"], "owns the map"),
                    "Update request": (FEATURES["discovery_request" if mode == "find" else "actor_update_request"],
                                       "owns the request" if run_trigger == "Scheduled" else "pressed Run now"),
                    "Record check": (FEATURES["actor_update"], "ran the check"),
                    "Data Feed": (FEATURES["datafeed"], "owns the import"), "Ask": (FEATURES["ask"], "asked"),
                }.get(kind, (kind, "started it"))
                op = grouped[key] = {
                    "source": "usage", "reference": (reference if alone else run) or str(usage_id),
                    "feature": feature, "user_id": uid, "user": (name if uid else None) or NOT_RECORDED,
                    "trigger": "scheduled" if run_trigger == "Scheduled" else "run_now" if kind == "Update request"
                    else "manual", "attributed_because": because if uid else None, "started_at": at,
                    "status": map_status or run_status or {"Ask": "answered"}.get(kind, "done"),
                    "cost_usd": 0.0, "tokens": 0, "open": False, "unknown": False, "priced": True,
                    "kind": kind, "run_status": run_status}
            op["cost_usd"] += (cost or 0.0) + (reserved if status == "pending" else 0.0)
            op["tokens"] += tokens
            op["open"] |= status == "pending"
            op["unknown"] |= status == "unknown" or priced_by == "unknown"
        out = []
        for op in grouped.values():
            still, unknown, kind, run_status = (op.pop(k) for k in ("open", "unknown", "kind", "run_status"))
            op.pop("priced")
            op["basis"] = ("estimate (calls still running)" if still else "in progress" if run_status == "Running"
                           else "not priced" if kind == "Ask" and unknown else "unknown" if unknown
                           else "priced from tokens" if kind == "Ask" else "recorded by the check"
                           if kind == "Record check" else "partial run" if run_status == "Failed" else "final")
            op["cost_usd"] = round(op["cost_usd"], 6)
            out.append(op)
        return out

    def ledger_total(self) -> float:
        """What the ``usage`` table itself adds up to, for the reconciliation."""
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT coalesce(sum(cost_usd + CASE WHEN status = 'pending' THEN coalesce(reserved_usd, 0) "
                        f"ELSE 0 END), 0)::float8 FROM directory.usage WHERE user_id IS NULL "
                        f"OR user_id NOT IN ({HIDDEN_ACCOUNTS})")
            return float(cur.fetchone()[0])

    def monthly_counts(self, user_id: str | None = None) -> dict[str, dict[str, int]]:
        month = "to_char({} AT TIME ZONE 'UTC', 'YYYY-MM')"
        mine = "(%(me)s::uuid IS NULL OR {} = %(me)s::uuid)"
        started = ("count(*) FILTER (WHERE kind = 'Explore and Map'), count(*) FILTER (WHERE kind = 'Data Feed import'), "
                   "count(*) FILTER (WHERE kind = 'Update request')")
        out: dict[str, dict[str, int]] = {}
        with self.connect() as conn, conn.cursor() as cur:
            for keys, query in (
                (("records_created",), f"SELECT {month.format('created_at')}, count(*) FROM directory.record WHERE "
                 f"owner_user_id IS NOT NULL AND {mine.format('owner_user_id')} GROUP BY 1"),
                (("maps_created", "imports", "requests_created"), f"SELECT {month.format('created_at')}, {started} "
                 f"FROM directory.request WHERE owner_user_id IS NOT NULL AND {mine.format('owner_user_id')} GROUP BY 1"),
                (("review_decisions",), f"SELECT {month.format('decided_at')}, count(*) FROM directory.decision "
                 f"WHERE review_item_id IS NOT NULL AND {mine.format('by_user_id')} GROUP BY 1")):
                cur.execute(query, {"me": user_id})
                for row in cur.fetchall():
                    out.setdefault(row[0], {}).update(zip(keys, row[1:]))
        keys = ("records_created", "maps_created", "imports", "requests_created", "review_decisions")
        return {m: {k: v.get(k, 0) for k in keys} for m, v in sorted(out.items())}

    def people(self) -> dict[str, str]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT user_id::text, coalesce(full_name, email) FROM directory.app_user WHERE status = 'Active'")
            return dict(cur.fetchall())

    def deactivated_ids(self) -> set[str]:
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT user_id::text FROM directory.app_user WHERE status = 'Deactivated'")
            return {row[0] for row in cur.fetchall()}

    # -- deleted records -----------------------------------------------------------------------------
    def hidden_ids(self, entity_type: str) -> set[str]:
        now, key = self._clock(), f"hidden:{entity_type}"
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > now:
                return hit[1]  # type: ignore[return-value]
        try:
            with self.connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT record_id::text FROM directory.record WHERE record_type = %s "
                            "AND deleted_at IS NOT NULL", (RECORD_TYPES.get(entity_type),))
                found = {r[0] for r in cur.fetchall()}
        except psycopg.Error:
            found = set()
        with self._lock:
            self._cache[key] = (now + self.HIDDEN_CACHE_SECONDS, found)  # type: ignore[assignment]
        return found
