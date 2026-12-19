# PRD — F-10 Treatment journeys (#62)

Master PRD feature **F-10** (`Docs/MASTER-PRD.md` §17 and §6.7, CAP-07). Requirements REQ-TRT-001 to
REQ-TRT-006, REQ-APT-007 (moved here by F-08), BR-TRT-023 to BR-TRT-025, VR-032 to VR-036, AC-TRT-01
to AC-TRT-03, AC-APT-03, decisions D-11 and D-33. Tasks F-10-T01 to F-10-T05. Lane: **High-Risk**
(patient-linked clinical records, a doctor-only close rule, and a new rule on the booking of
appointments that F-08 delivered; no money is posted).

**Canonical documents.** Read at `develop` `f884a8abec09c2581f53b61becc0387233151a2d`:
`Docs/invariants.md`, `Docs/Architecture.summary.md`, `Docs/glossary.md`, `Docs/codebase-state.md`.
Architecture sections relied on: *Components* (Modules, Screens), *Request path*, *Data and
integrations* (Settings, Master data, Patients and visits, Appointments, Dates are the branch's),
*Runtime owners* (who may call an endpoint, which rows a user may see, change history, settings,
schema). Invariants that apply: inv#2, inv#3, inv#4, inv#5, inv#6, inv#8, inv#9, inv#11, inv#13,
inv#14, inv#16, inv#19, inv#21, inv#25.

## Problem

A patient's care is a course of treatment over many visits, but the new build has no record of that
course. Appointments exist (F-08) and each already carries a journey reference, but it is always
empty. Reception cannot tell which sessions belong to which concern, a patient with acne and hair
loss looks like one stream of visits, and nobody can say "3 of 6 sessions done, next visit on the
12th". The Master PRD also requires that follow-up and treatment-session appointments belong to a
journey (REQ-APT-007, AC-APT-03); F-08 moved that rule here. Consultation (F-09), procedures (F-13),
reports (F-15), photographs (F-17) and follow-ups (F-16) all need a journey to attach to.

## Who is affected

- Doctors, who start, put on hold, complete or discontinue a journey, and see its progress.
- Reception, who see journeys and their status, and pick a journey when they book follow-up or
  session appointments. Reception cannot close a journey.
- Procedure staff, the manager and the administrator, who view journeys.
- Later features: F-09 (create a journey from the consultation), F-13 (procedures count as sessions),
  F-15, F-16 and F-17 (items attached to a journey), F-18 (the full patient profile).

## Expected outcome

A doctor opens a patient in Reception (Register and Patients) and starts a journey: treatment
category, treatment, doctor, start date and planned sessions. The patient's details panel shows one
card per journey with a progress bar ("3 of 6 sessions"), the status, the last visit and the next
visit. Opening a card shows the journey's timeline: its own events and its linked appointments. A
patient with two journeys shows two cards, each with its own sessions and next visit. A doctor can
put a journey on hold, resume it, and close it as Completed or Discontinued with outcome notes.
Reception sees the status and has no Close button. When reception books a follow-up or a
treatment-session appointment, the booking dialog asks for one of the patient's active journeys and
refuses the booking without it. A clinic-wide Treatments list shows active and completed journeys
for the branch.

## Product requirements

1. **Journey record (T01; REQ-TRT-001, REQ-TRT-002, BR-TRT-023, VR-032 to VR-035).** A treatment
   journey belongs to one patient and one branch, and holds: treatment category and treatment (both
   from the F-04 masters, an inactive value refused for a new journey, inv#19; the treatment is
   required or optional by the setting of requirement 21), the doctor, the start
   date, the planned number of sessions (a whole number, 1 or more; may be left empty where a
   treatment has no session plan), a status, and an origin. The origin is `patient` in F-10; F-09
   adds `consultation`. A patient may have several journeys, and several may be Active at once.
2. **Statuses and moves (T02; REQ-TRT-002, VR-035, Master PRD §10 journey states).** Statuses are
   **Active, On hold, Completed and Discontinued**. Allowed moves: Active to On hold; On hold to
   Active; Active or On hold to Completed or Discontinued. A Completed or Discontinued journey can be
   reopened to Active by a doctor only (requirement 3a). The status list is data, not code (inv#9).
3. **Only doctors close (T02; REQ-TRT-006, D-11, AC-TRT-02).** Marking a journey Completed or
   Discontinued needs the permission `journeys.close`, held by the Doctor role only by default, and
   the server refuses anyone else, including the administrator, unless an administrator has granted
   the permission to a role. Reception, procedure staff and the manager see the status. The screen
   shows no Close button to a user without the permission, and the server refuses the call anyway
   (inv#3).
3a. **Reopen (T02; REQ-TRT-006, D-11; decided in definition).** A Completed or Discontinued journey
   can be reopened to Active with a reason, only by a user holding `journeys.close` (the Doctor role
   by default). A reopen without a reason is refused, naming the field. The reason is recorded as a
   `reopened` event on the timeline and kept as a note of kind `reopen`. The earlier outcome notes
   stay. Reception cannot reopen: the screen shows no Reopen button and the server refuses the call.
4. **Outcome notes when closing (T02; VR-036).** Closing needs outcome notes; a close without notes is
   refused, naming the field. Notes are free text that refuses control characters (inv#21).
5. **Journey notes (T01, T02; REQ-TRT-002).** Journey notes are kept in a `journey_note` table: each
   note has the journey, the text, its kind (`note`, `outcome` or `reopen`), the author and the time. A
   doctor may add a note to an Active or On hold journey. The outcome note written at close is a
   `outcome` note. Notes are never edited or deleted after saving; a correction is a new note
   (inv#5).
6. **Start a journey from the patient (T02; REQ-TRT-001, VR-033; decided in definition).** A user
   with `journeys.manage` starts a journey from the patient's details panel in Reception (Register
   and Patients). The form holds category, treatment (required unless requirement 21 relaxes it), doctor, start
   date (required) and planned sessions. The treatment must belong to the chosen category. The doctor must work at the journey's
   branch. The start date may not be in the future of the branch's local date by more than the
   limit the tech spec sets from a setting (see open items); it may be in the past. A closed
   or unavailable patient record refuses the call, as F-06 does. F-09 will later add "create from
   consultation" through the same service function, with the origin `consultation`.
7. **Progress until F-13 (T03; REQ-TRT-004, BR-TRT-025; decided in definition).** In F-10 a session
   counts as **done** when an appointment linked to the journey, of a treatment-session type, is
   marked **Arrived**. The progress is sessions done of planned (a journey with no plan shows the
   count only). The **last visit** is the latest Arrived linked appointment. The **next visit** is
   the earliest Scheduled linked appointment that is not in the past. One function works out
   progress, and it is unit-tested without a database (inv#9). F-13 later switches the count to
   executed procedures; the function is the single place that changes.
8. **Which appointment types count (T03; decided in definition).** Whether an appointment type is a
   "follow-up" or a "treatment session" is not hard-coded by name. The appointment-type master
   carries two flags, set in Admin › Masters: **needs a journey** (the type must be linked to a
   journey, REQ-APT-007) and **counts as a session** (an Arrived appointment of this type counts
   in progress). The tech spec fixes the exact columns and their migration defaults for the
   existing "follow-up" and "treatment session" values (inv#9, inv#19).
9. **Timeline (T03; REQ-TRT-004, BR-TRT-025, D-33, AC-TRT-03).** A journey's timeline lists, newest
   first, its own events (started, put on hold, resumed, completed, discontinued, reopened, a note added) and
   its linked appointments (booked, moved, cancelled, arrived, missed, from the F-08 events). It
   shows only items that belong to that journey (AC-TRT-03, limited to the items that exist in
   F-10). Consultations, procedures, prescriptions, reports, photographs and follow-ups join the
   timeline as F-09, F-13, F-15, F-17 and F-16 arrive; a visit or consultation covering several
   journeys will appear in each (D-33). The timeline holds ids, times and labels, never a free-text
   reason or note in the activity history (inv#8, inv#21); the journey screen itself may show notes
   to users who may view the journey.
10. **Journey events (T01, T02; REQ-TRT-004).** Every start, hold, resume, completion,
    discontinuation and note writes an event row with the time, the user, the old and new status
    where relevant, and the reason or notes id. Events are in addition to the audit history (inv#6).
11. **Journey picker in the booking dialog (T02; REQ-APT-007, AC-APT-03; decided in definition).**
    The F-08 booking dialog and the reschedule dialog gain a **Journey** field that lists the
    patient's Active journeys. For an appointment type flagged **needs a journey**, a journey is
    required and the booking or move is refused without one, naming the field. For other types the
    link is optional. A journey of another patient, another branch or another organisation, or one
    that is On hold, Completed or Discontinued, is refused. The rule is enforced on the server in
    the booking and reschedule service, not only in the dialog. Booking and arriving a walk-in in one
    step follows the same rule.
12. **Existing and later appointments (T02; decided in definition).** Appointments saved before F-10
    without a journey are not changed and stay readable and usable (arrive, cancel, mark missed).
    Rescheduling an old unlinked follow-up or treatment-session appointment needs the user to pick
    an Active journey of the patient, as a new booking does. A cancel never needs a journey. Closing or putting a journey on hold does not touch its
    Scheduled appointments; they appear in the journey's timeline and in the day view as before, and
    reception decides what to do with them. When the doctor closes a journey that still has
    Scheduled appointments, the screen warns and lists them (same approach as F-08 requirement 4);
    nothing is moved or cancelled automatically.
13. **Lists (T03, T04; REQ-TRT-005, AC-TRT-01).** The patient's details panel lists the patient's
    journeys as cards, Active first, then On hold, then Completed and Discontinued, each with
    category, treatment, doctor, status, progress, last visit and next visit. A patient with two
    journeys shows two cards with their own sessions and next visit (AC-TRT-01). A clinic-wide
    **Treatments** list in Reception shows journeys for the user's branches with filters for status,
    category, doctor and patient search, and opens the same journey view.
14. **Journey view (T04; REQ-TRT-004).** Opening a card shows the header (patient, category,
    treatment, doctor, start date, status, progress), the actions allowed to the user (add note,
    edit, hold, resume, close, reopen), the notes, and the timeline. Loading, empty and error states on every data
    view; labelled, keyboard-accessible controls (inv#13).
15. **Settings (T01; CLAUDE.md rule).** The current application has no treatment journeys. A Settings
    switch `journeys.enabled` (default on) turns the journey panel, the Treatments list, and the
    booking rule of requirement 11 off together. With it off, F-08 behaves as it does today. The tech
    spec may add a setting only where requirements 6, 12 and 21 need one; each is read only through
    `get_setting` (inv#16).
16. **Permissions and isolation (T01, T02; Master PRD §3, Treatment journeys row; inv#2, inv#3).**
    Codes, declared and synced: `journeys.view` (Organisation admin, Manager, Reception, Doctor,
    Procedure staff), `journeys.manage` (start a journey, edit it, put it on hold or resume it, add a
    note: **Doctor and Organisation admin**), `journeys.close` (Completed, Discontinued and reopen:
    **Doctor only**). This deliberately differs from Master PRD §3.2, where the administrator has
    view only on Treatment journeys: the Product Owner decided on 2026-12-19 that the administrator
    holds `journeys.manage` by default. The Master PRD version at Verify records the difference.
    The other defaults follow §3 (Manager V, Reception V, Doctor F with close, Procedure staff V).
    The administrator can change any role. Every route declares one rule. Every
    query is scoped to the organisation and the user's branches; a record of another organisation or
    branch answers not found. Reading the patient through a journey follows `patients.view`. A
    doctor sees the journeys of patients at their branches by the same rule F-06 gives them for
    patients; whether a doctor sees only their own journeys, or all, follows the F-06 and F-08 rule
    and is confirmed in the tech spec (see open items).
17. **Audit (T01, T02; inv#6, inv#18, inv#21).** Journeys, journey notes and journey events are audited
    models. Start, hold, resume, close and note changes show in Admin › Activity history with before
    and after values. Values written to the activity history hold ids, codes and times, never a
    patient's name, mobile or the free text of a note or reason.
18. **Idempotency and concurrency (T02; inv#11).** Start, status change and note creation honour an
    `Idempotency-Key`; an edit from an outdated copy answers 409 (the journey carries `version`).
    Two simultaneous status changes to a journey give one result and one conflict. A booking made
    while its journey is being closed either succeeds against an Active journey or is refused
    because it is no longer Active; the check and the booking use the same transaction.
19. **Screens (T04; UI standard).** Screens follow the approved prototype
    (`Renew-Prototype.html`): the journey cards (progress bar, "n of m sessions", status chip) and the
    Treatments list. Before building, the prototype's journey screens are compared with this PRD
    and any difference is shown to the Product Owner. The screens are: the Journeys section in the
    Reception patient details panel (with Start journey, journey view and close dialogs), the
    Treatments list, and the Journey field of the F-08 booking and reschedule dialogs. The
    consultation panel of the prototype is F-09 and is not built. The screens use the shared
    components and the theme only; any new component is added to the gallery first. Responsive at
    every width; browser tests and sign-off screenshots at desktop width only (Product Owner decision
    on #11).

20. **Edit a journey (T02; decided by the Product Owner, 2026-12-19).** A user with `journeys.manage`
    can change the doctor, the start date and the planned sessions of an Active or On hold journey
    through `PATCH /journeys/{id}`. The category never changes. The treatment can be set by an edit only
    when the journey has none (a journey started while `journeys.require_treatment` was off), and
    then it must belong to the journey's category; an existing treatment is never changed, and an
    attempt answers 422. While the setting is on, an edit of a journey without a treatment needs the
    treatment to be given. The call needs the
    journey's `version`: an outdated copy answers 409. It records an `edited` event on the timeline
    (the names of the changed fields, never their values or any text; filling the treatment shows as a
    changed field). The doctor, start date and
    planned-session rules of requirement 6 apply to the changed fields. A Completed or Discontinued
    journey is not edited.
21. **Treatment required or optional (T01, T02; Settings; decided by the Product Owner,
    2026-12-19).** A Settings entry `journeys.require_treatment` (organisation, on or off, default
    **on**). On: starting or editing a journey needs both a treatment category and a treatment. Off:
    only the category is needed and the treatment may be left empty; where a treatment is given, it
    must still belong to the category. The server enforces it, not only the form. A journey saved
    without a treatment shows its category alone on cards and lists.

## Must include

- Tests for requirements 1 to 21 (T05), including: edit of the doctor, start date and planned
  sessions with a stale `version` answering 409, an `edited` event, no change of category or
  treatment, and refusal for a user without `journeys.manage` (requirement 20); both values of
  `journeys.require_treatment` (a start and an edit without a treatment refused when on, accepted when
  off, the category always required) (requirement 21); the administrator can start and hold a journey
  by default but cannot close or reopen it (requirement 16); AC-TRT-01 (two journeys give two cards, each with
  its own sessions and next visit); AC-TRT-02 (a receptionist has no Close button, and the close
  call is refused by the server for a user without `journeys.close`); AC-TRT-03 (a journey shows only
  its own appointments and events, never another journey's, in the items F-10 has); AC-APT-03 (a
  follow-up or treatment-session appointment cannot be booked or moved without an Active journey
  of that patient; a journey of another patient, another branch, an On hold or closed journey is
  refused; an optional type books with and without a journey); several Active journeys at once;
  status moves; a doctor reopens a Completed or Discontinued journey with a reason and it is Active again with a `reopened` event; a reopen without a reason, or by a user without `journeys.close`, is refused and reception has no Reopen button; outcome notes required on
  close; progress counts only Arrived appointments of session-counting types; last and next visit;
  a booking and a close racing; stale `version` answers 409; repeated start with one
  `Idempotency-Key` makes one journey; an old unlinked appointment stays usable; another
  organisation's or branch's records answer not found; each route's permission; the switch off
  restores F-08 behaviour.
- Unit tests of the progress function and the status moves without a database (inv#9).
- The schema through Alembic migrations only (inv#4, inv#14): `treatment_journey`, `journey_note`,
  `journey_event`; the foreign key from `appointment.journey_id` (the F-08 column, empty today) to
  the journey; two flags on the appointment-type master; shared columns, `version` on editable
  tables, `branch_id`, legacy trace columns. Times in UTC; "today" in the branch's time zone.
- New permission codes declared and synced; every new route declares its access rule (inv#3);
  `tests/test_permissions_declared.py`, the isolation tests and the settings registry test extended
  (inv#16).
- The F-08 appointment tests updated only where requirement 11 changes the answer for follow-up and
  session types; every other F-08 test stays unchanged (inv#25 still holds).
- Loading, empty and error states on every data view; desktop browser test and sign-off screenshots
  beside the prototype screen.
- Development data: invented journeys added to `seed-synthetic` (inv#8).
- At Verify: the canonical documents updated, and a Master PRD version that marks the F-10 task
  statuses, records AC-APT-03 as delivered here, and records the creation path (from the patient
  now, from the consultation in F-09) and the progress rule (Arrived appointments until F-13).

## Must not change

- F-01 to F-08 and F-21 behaviour and tests, except the AC-APT-03 rule of requirement 11. F-08's
  slot, overbooking, arrival, missed-job and visit rules are reused, not copied or altered.
- Ports 8030 and 5180; the earlier app and its servers.
- `develop` and `main`: only the Product Owner merges or pushes them (inv#1).
- No real data: journeys in development and tests are invented; nothing is copied from the current
  application or its restored databases (inv#8).

## Decision log

Decided with the Product Owner in definition (2026-12-19) and folded into the requirements above.

| Question | Recommendation | Decision |
|---|---|---|
| Which feature starts first? | F-10 Treatment journeys, as F-07 and F-10 both feed F-09 | F-10 (Product Owner, 2026-12-19) |
| F-10-T02 says journeys are created from the consultation, but F-09 is not built. How are journeys created in F-10? | A doctor creates from the patient; F-09 adds the consultation path later through the same service | Doctor creates from the patient's details panel. Requirement 6 (Product Owner, 2026-12-19) |
| Progress is sessions completed of planned, but completed procedures come from F-13. What counts as a completed session in F-10? | Arrived session appointments; F-13 switches the count later | A linked treatment-session appointment marked Arrived. Requirement 7 (Product Owner, 2026-12-19) |
| F-08 left AC-APT-03 to F-10. Enforce it now, with a journey picker in the booking dialog? | Enforce now | Enforce now. Requirements 11 and 12 (Product Owner, 2026-12-19) |
| Once a doctor marks a journey Completed or Discontinued, can it be reopened? | Doctor can reopen | A doctor (`journeys.close`) can reopen with a reason, recorded on the timeline; reception cannot. Requirement 3a (Product Owner, 2026-12-19) |
| Who may start and edit a journey (`journeys.manage`)? The PRD lists the Doctor and the Organisation admin, but Master PRD §3.2 gives the administrator view only. | Follow §3.2: doctor only | `journeys.manage` (start, edit, hold, resume, add note) goes by default to the **Doctor and the Organisation admin**; `journeys.close` (complete, discontinue, reopen) stays **Doctor only**. A deliberate difference from Master PRD §3.2, recorded in the Master PRD version at Verify. Requirement 16 (Product Owner, 2026-12-19) |
| Should a doctor be able to edit a journey after starting it? The PRD names no Edit action. | Minimal edit | Yes: `PATCH /journeys/{id}` for the doctor, start date and planned sessions, with `version` (stale answers 409) and an `edited` event, needing `journeys.manage`. Requirement 20 (Product Owner, 2026-12-19) |
| When starting a journey, is the treatment required, or only the category? | Configurable, default required | A Settings entry `journeys.require_treatment` (organisation, default on): on needs category and treatment, off needs the category only. Requirements 1 and 21 (Product Owner, 2026-12-19) |
| An old follow-up or session appointment booked before F-10 has no journey. Must reception pick one on reschedule? | Yes on reschedule | Yes: an Active journey of the patient must be picked on reschedule; otherwise old appointments keep working unchanged. Requirement 12 (Product Owner, 2026-12-19) |

Inferred from the Master PRD and the repository, not asked, and open to correction at plan review:

- Only doctors mark a journey Completed or Discontinued (D-11, REQ-TRT-006); outcome notes are
  required when closing (VR-036). Reception and procedure staff see the status (requirements 3, 4).
- Statuses are Active, On hold, Completed and Discontinued (requirement 2).
- Several journeys can be active at once (BR-TRT-023, requirement 1).
- Progress shows sessions done of planned, last and next visit, and a timeline of the journey's own
  events and linked appointments; other item kinds join as their features arrive (requirements 7, 9).
- Lists per patient and clinic-wide (REQ-TRT-005, requirement 13).
- Notes go in a `journey_note` table (F-10-T01, requirement 5).
- Permissions `journeys.view`, `journeys.manage` and `journeys.close` (requirement 16; the defaults
  for `journeys.manage` are decided above).
- A Settings switch `journeys.enabled` because the current application lacks journeys (requirement 15).
- Desktop browser tests and screenshots only.

**Open items for the tech spec** (not decided here):

1. **How a type is "follow-up" or "session".** Two flags on the appointment-type master
   (requirement 8) are proposed. The tech spec confirms the columns, the migration defaults and the
   admin screen change.
2. **Start date limit.** Whether a future start date is allowed and how far (a setting or none).
3. **Doctor visibility.** Whether a doctor sees all journeys at their branches or only their own
   (requirement 16).
4. **Reopen details.** Whether a reopened journey keeps its original start date and planned sessions
   (assumed yes).
5. **Treatment and journey link rule.** F-10-T01 names a "link rule" column. The tech spec decides
   whether it is the appointment-type flag of requirement 8 or a per-journey field, and whether the
   treatment of a journey must match the one on a linked appointment.
6. **Where the Treatments list lives** in the Reception menu.

## Dependencies

- **F-04 (#25, merged):** treatment categories and treatments, doctors and their branches,
  appointment types.
- **F-06 (#44, merged):** patients, the patient details panel, branch time zones.
- **F-08 (#55, merged):** appointments, their events, booking and reschedule, Arrived, and the empty
  `journey_id` column.
- **F-03 (merged):** the settings registry. **F-21 (merged):** the activity history.

## Deferred / out of scope

- Creating a journey from the consultation: **F-09**, through the same service.
- Counting executed procedures as sessions: **F-13**.
- Consultations, procedures, prescriptions, reports, photographs and follow-ups on the timeline:
  **F-09, F-13, F-15, F-17, F-16** as each is built.
- The consultation panel and the full patient profile with its journey tab: **F-09** and **F-18**.
- Follow-up due dates, lead time and overdue follow-ups: **F-16**.
- Merging or moving appointments between journeys: not built; a PRD change if wanted.
- Migration of historical journeys: **F-22**.
- WhatsApp or other messages about journeys: **F-24**.

---

*Frozen revision: <commit SHA, filled in once the PRD is approved>.*
