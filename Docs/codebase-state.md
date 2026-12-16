# Codebase state

What is built and wired today, as opposed to what is planned. `verify` updates it when a Feature
changes it. Last updated at Feature #11 (F-02) Verify, on the F-02 branch.

## Built and live

Nothing is in production yet. Everything below runs in development only (API 8030, screens 5180).

## Built, merged into `develop` (F-01, Feature #2)

- **Foundation (F-01-T01, T02):** FastAPI, SQLAlchemy 2, Alembic, Pydantic 2 backend; React 19,
  Vite, Tailwind 4 screens; shared base columns and decimal column types; refuses to start without
  `SQLALCHEMY_DATABASE_URI`. Migrations `8327d793b8c0` (organisation and access) and
  `d741c2399f22` (stored files).
- **Sign-in (T03):** username or mobile and password, Argon2id hashes, lock-out after repeated
  failures, short access tokens with an httpOnly refresh cookie, idle lock.
- **Scoping and permissions (T04):** `scoped` queries; every route declares an access rule, and a
  test fails any route without one.
- **Audit (T05):** automatic before-and-after audit rows for every write, plus explicit events for
  sign-in, failed sign-in and lock-out.
- **Files (T06):** private storage, viewing copy without location data, signed expiring links.
- **Screens (T07):** sign-in, app shell with permission-filtered menu, home, not-found, and the
  shared UI parts with the gallery at `/dev/ui` (development only).
- **Test tools (T10, part):** pytest harness on `renew_test`, Vitest, Playwright at three widths;
  generator of invented organisations, branches and users.
- **CI (T08 a):** workflow `CI`, jobs `Backend` and `Frontend`, green on draft PR #7.
- **Containers (T08 b):** Docker compose with `api` and `web`; database outside Docker; no migration on start.
- **Backup and restore (T09):** `backup`, `restore`, `restore-check` commands; 14 sets kept by default (setting); daily Windows scheduled task documented for the development machine.
- **Checks at F-01:** 84 backend tests, 20 screen tests, 6 browser tests.

## Built, on the F-02 branch (not yet merged into `develop`)

- **Branches and departments (F-02-T01):** branches with code, address, GSTIN, phone, email and kind
  (`clinic`, `outside_location`; outside locations only while `locations.outside_enabled` is on);
  departments per branch; deactivate, never delete. Migration `b3f1c2a9d0e4`.
- **Users (T02):** several roles, branches (or all branches) with a default branch, departments;
  block and unblock (sessions stop); administrator's temporary password and the forced change;
  change of one's own password, counted toward lock-out.
- **Roles and permissions (T03):** six roles seeded per organisation with their default codes
  (`access/defaults.py`); roles can be added, renamed and deactivated; `PUT /admin/roles/matrix`
  saves the permission matrix with versions; the lock-out guard (`access/guard.py`) keeps one active
  administrator; permission changes apply at the next request.
- **Licence and branding (T04):** licence details and the over-limit warning (setting
  `licence.warn_over_limit`); organisation branding with branch overrides; `/auth/me` returns the
  resolved branding with a signed logo link. Edited through the API until F-03's Settings tabs.
- **Admin screens (T05):** Setup › Users & roles (with the permission editor) and Branches &
  locations (with departments); the change-password screen; the shell shows the branding name, logo
  and accent colour. Shared parts `DataTable`, `FilterBar`, `Checkbox`, `ChoiceGroup`, `Select`,
  `Dialog` in the gallery.
- **Isolation tests (T06):** AC-ACC-01 to 04 through the API; every admin route has an organisation
  isolation case, read from the route table.
- **Browser tests:** desktop width by default (`E2E_WIDTHS`); tablet in one later pass; mobile web
  paused (Product Owner decision, issue #11).
- **Checks at F-02:** 200 backend tests, 59 screen tests, 3 desktop browser tests (before the
  Verify repairs).

## Built, on the F-21 branch (not yet merged into `develop`; Product Owner–directed path, issue #29)

- **Notifications (F-21-T01):** table `notification` (organisation- and branch-scoped, one row per
  recipient, not audited); migration `c7e5a1f0b921`. The ten kinds of REQ-NTF-001 and §9 with their
  target roles and the features that raise them (`notifications/kinds.py`); `notify(...)` to users or to a role
  within a branch (only active, unblocked users who can see the branch). Bell API
  `/api/v1/notifications`: my list (unread first, paged), unread count with the refresh interval,
  mark read, mark all read; both marks are safe to repeat. No feature raises a notification yet:
  F-06/F-08, F-12, F-13, F-14, F-15, F-16, F-17 and F-20 call `notify` when they are built.
- **Settings switch `notifications.in_app_enabled`** (organisation, default on; Product Owner
  decision on #29): off, `notify` stores nothing, the bell API answers empty and the top bar hides
  the bell; the activity history is not affected.
- **Activity history (F-21-T02):** read-only `GET /api/v1/admin/activity` and `/options` with
  `audit.view` (Admin and Manager by default): search of `audit_log` by date range (the branch's
  calendar days), activity type (audit actions and the §10.2.4 types), user, record and branch,
  newest first, paged; branch-limited viewers see only their branches' rows. New index
  `ix_audit_log_org_user_time`. Screen Setup › Activity history with the values before and after.
- **Shared parts:** `NotificationList`, `CountDot`, `Pager`, `ValueChanges`, and a detail row in
  `DataTable`, in the gallery. The top bar's Bell (`layout/NotificationBell.tsx`).
- **Development data:** `Synthetic.notifications` adds invented notifications; `seed-synthetic`
  gives them to the administrator.

## Built, not wired

- `core/settings_stub.py`: settings return fixed defaults until the settings registry (F-03).
- Doctor and state links on users and branches wait for their masters (F-04).
- `notify` has no caller yet; the §10.2.4 types for bills, stock, items and purchase returns name
  the table and action their features will write (`audit/activity.py`) and show no rows until then.
- The F-21 settings (`notifications.*`, `activity.page_size`, `organisation.time_zone`) live in
  `settings_stub.py` until F-03's registry takes them over.
- Licence and branding are set through the API only; their Settings tabs come with F-03.
- The branch screen has no State field until the states list of F-04 (Product Owner waiver).
- Open rules from F-02 Verify (issue #26): links to deactivated branches, lock-out after a reset,
  case-insensitive code uniqueness in the database, branches created by a branch-limited
  administrator, editing users with inactive items, PNG logo transparency.
- Sign-in rate limit is per process; a shared store is needed if the API runs as several processes (F-23).
- File storage is local disk; the server's object-storage driver comes with F-23.
- Behind the `web` container the API sees nginx's address, so the per-address sign-in limit and the audit address are shared by all users there (as with the Vite proxy); proxy-header trust comes with F-23.
- The development database login is the `postgres` superuser; a limited application login comes with F-23.

## Known gaps

- Backups stay on the same machine; off-server copies and the server schedule come with F-23.
- HTTPS and the production environment come with F-23.
- Patient, bill and stock generators come with F-06, F-11, F-14.
