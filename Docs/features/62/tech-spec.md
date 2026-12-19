# Technical Specification — F-10 Treatment journeys (#62)

*Based on the PRD: `Docs/features/62/PRD.md` @ `b72d55a`.*

Canonical documents read at `develop` `f884a8a` (this worktree, branch
`feature/F-10-treatment-journeys` at `b72d55a`): `Docs/Architecture.summary.md` (*Components*:
Modules, Screens; *Request path*; *Data and integrations*: Settings, Master data, Patients and
visits, Concurrency of patients, Dates are the branch's, Appointments, Error shape and logging, Free
text; *Runtime owners*), `Docs/invariants.md`, `Docs/glossary.md`, `Docs/codebase-state.md`. Code
read on the same commit: `masters/catalogue.py`, `masters/system_values.py`, `masters/models/lists.py`
(`AppointmentType`), `masters/models/treatments.py` (`TreatmentCategory`, `ProcedureMaster` with
`is_clinical`), `masters/service.active_options`; `patients/service.py` (`clinic_patients`,
`get_visible`, `check_open`, `_doctor_at`, `active_clinic_branch`, `branch_zone`, `branch_today`,
`_text_condition`, `page_size`); `appointments/` (`models.py` with the empty `journey_id`,
`service.py`: `options`, `book`, `reschedule`, `_locked`, `_locked_patient`, `_take_slot`, the lock
helpers, `Cutoffs`, `visible_doctor_ids`; `schemas.py` with `extra="forbid"`; `routes.py`);
`core/` (permissions, scoping, versioning, idempotency, errors); `audit/service.py`
(`__audit_masked__`) and `audit/activity.py`; `settings/catalogue.py` and `registry.py` (areas);
`devdata/synthetic.py`; the F-08 migration `e8a4d2c6f1b3`; the F-08 tests that touch the journey
column (`test_appointments_booking.py` lines 93 and 132, `test_appointments_schedule.py` line 228);
`frontend/src/features/reception` (`PatientSummary.tsx`, `RegisterPage.tsx`, `PatientsPage.tsx`),
`frontend/src/features/appointments` (`BookingDialog.tsx`, `AppointmentDialog.tsx`,
`appointmentsApi.ts`), `frontend/src/components/ui`, `components/layout/menu.ts`, and the prototype
`Renew-Prototype.html` (the `.journey` and `.progress` styles, the patient profile's journey cards
and "All treatments" chips, `treatmentOptions` and `ACT.saveBook` in the booking dialog, the
consultation's Treatments card, the Reports "Treatments" card, the Follow-ups "Sessions not booked"
tab). Alembic head on `develop`: **`e8a4d2c6f1b3`** (F-08).
Applicable invariants: inv#1, inv#2, inv#3, inv#4, inv#5, inv#6, inv#8, inv#9, inv#11, inv#13,
inv#14, inv#16, inv#18, inv#19, inv#21, inv#22, inv#25 (inv#25 is unchanged: the journey check runs
before the doctor-day lock and adds no path that books a slot).

## Architecture

F-10 adds one back-end module, `backend/app/modules/journeys/`, in the existing pattern of one folder
per business area, and one screen folder, `frontend/src/features/journeys/`. It changes F-08 in one
place on purpose: booking and rescheduling call the journey link check (AC-APT-03). It changes the
F-04 appointment-types master by two flag columns, declared in the catalogue, so the generic master
form shows them with no screen code. F-01 to F-08 and F-21 keep their behaviour otherwise. F-10 adds
entries to their declaration points (permissions, settings catalogue, activity-history labels, menu,
gallery).

**Request path (unchanged).** Screen → `lib/api.ts` → route with its one declared rule (inv#3) →
`journeys/service.py` → `scoped(...)` query (inv#2) → PostgreSQL. Each write runs in one transaction
with its audit rows (session hook, inv#6). Creates and status actions go through
`core/idempotency.run_once`; changes to an existing journey carry `version`
(`core/versioning.check_version`) (inv#11).

**Module layout.**

| File | Responsibility |
|---|---|
| `journeys/models.py` | `TreatmentJourney`, `JourneyNote`, `JourneyEvent` (tables below) |
| `journeys/rules.py` | Pure functions, no database (inv#9, unit-tested directly): the statuses, their display order and the moves table `MOVES`; which move needs which permission; `progress(...)` (sessions done, planned, last and next visit); the start-date bound check; the timeline merge and order. One semantic authority for each |
| `journeys/link.py` | `check_link(...)`: the AC-APT-03 rule used by F-08's booking and reschedule. It imports only `journeys.models`, masters and settings, never `appointments.service`, so the two modules do not import each other in a loop |
| `journeys/service.py` | Reads (options, patient cards, the active-journey picker, the Treatments list, journey detail, timeline) and writes (start, edit, hold, resume, close, reopen, add note) |
| `journeys/routes.py` | The routes below, each with one declared access rule |
| `journeys/schemas.py` | Pydantic request and response shapes; free text refuses control characters (`patients/schemas.py` `PlainText`, `LinesText`) |

**The journey record (PRD req. 1, 6; REQ-TRT-001, REQ-TRT-002, BR-TRT-023, VR-032 to VR-034).**
A journey belongs to one patient and one branch (the actor's active clinic branch when it is started,
through `patients.service.active_clinic_branch`, so an outside location answers 409
`outside_location`). It holds the treatment category, the treatment, the doctor, the start date,
the planned sessions (empty or 1 to 999), the status, the origin and the close fields. Several
journeys of one patient may be Active at once, including two of the same treatment: there is no
uniqueness rule (BR-TRT-023).

**Start (PRD req. 6; VR-033).** `POST /journeys` (Idempotency-Key) runs these checks in one
transaction:
1. *Switch*: `journeys.enabled` must be on (409 `journeys_disabled`).
2. *Branch*: the actor's active clinic branch (`active_clinic_branch`; 409 `outside_location`).
3. *Patient*: visible (`patients.clinic_patients`), read afresh and locked `FOR UPDATE` (the F-08
   `_locked_patient` pattern), then `patients.service.check_open` (409 `patient_closed`,
   `patient_inactive`). So a close as duplicate racing a start is seen before the journey is saved
   (inv#22).
4. *Category*: always required: an active `treatment_category` of the organisation (inv#19; 422
   `invalid_value`, field `treatment_category_id`; missing: 422 `required`).
5. *Treatment*: read `journeys.require_treatment` (PRD req. 21). When on (the default), a missing
   treatment answers 422 `required`, field `treatment_id`. When off, the treatment may be empty.
   Where given, it is an active `procedure_master` of the organisation with `is_clinical` true (the
   F-04 column comment: "Off for entries that record money, not treatment: no journeys") and with
   `treatment_category_id` equal to the chosen category (422 `treatment_not_in_category`, field
   `treatment_id`). A treatment with no category cannot be chosen. The same rule runs on an edit (see
   *Edit*); `rules.treatment_required(setting_on, treatment_id)` is the one test.
6. *Doctor*: active and linked to the branch (`patients.service._doctor_at`, made public as
   `doctor_at_branch` with no behaviour change; 422 `doctor_not_at_branch`). The screen defaults to
   the doctor linked to the user (`app_user.doctor_id`).
7. *Start date*: required. It may be in the past without a lower bound. It may be after today on the
   branch clock (`branch_today`) by at most `journeys.max_future_start_days` days (422
   `start_date_too_far`, with `details.max_days`). `rules.start_date_ok(start, today, max_days)` is
   the one test.
8. *Planned sessions*: empty, or a whole number from 1 to 999 (999 is a technical cap against typing
   errors, like the masters' bounds, not a business limit). The screen pre-fills the treatment's
   `default_sessions`, else the category's.
9. *Write*: insert the journey with status `active`, origin `patient`, and a `started` event. The
   origin's check constraint already allows `consultation`, so F-09 calls the same service function
   `start(..., origin="consultation")` without a migration.

**Statuses and moves (PRD req. 2, 3, 3a, 4; REQ-TRT-002, REQ-TRT-006, VR-035, VR-036, D-11).**
`rules.STATUSES = (active, on_hold, completed, discontinued)` with labels, and `rules.MOVES`:

| From | To | Route | Permission | Needs |
|---|---|---|---|---|
| active | on_hold | `/hold` | `journeys.manage` | `version` |
| on_hold | active | `/resume` | `journeys.manage` | `version` |
| active, on_hold | completed, discontinued | `/close` | `journeys.close` | `version`, outcome notes (1 to 2000 characters) |
| completed, discontinued | active | `/reopen` | `journeys.close` | `version`, reason (1 to 500 characters) |

- Any other move answers 409 `journey_move_not_allowed`, naming the current status in `details`.
- Each move locks the journey row (`FOR UPDATE`, read afresh), checks `version` (409
  `stale_record`), checks the move, sets the status and writes a `journey_event` with the old and
  new status. The mapper's `version` column moves.
- **Close** writes the outcome notes as a `journey_note` of kind `outcome` and points the
  `completed` or `discontinued` event at it (`note_id`). It sets `closed_at` and `closed_by`. A
  missing note answers 422 `required` with field `notes`.
- **Close with Scheduled appointments** (PRD req. 12): the answer is `{journey, scheduled}`, where
  `scheduled` lists the linked appointments still Scheduled whose slot has not ended (id, date,
  time, doctor, type). Nothing is moved, cancelled or messaged. The close dialog shows the same list
  before the doctor confirms, from the journey detail read. This is F-08's holiday and leave
  pattern.
- **Hold** does not touch Scheduled appointments either. They stay in the day view and on the
  timeline. A booking or reschedule into an On hold journey is refused (below), so reception
  decides what to do with them.
- **Reopen** needs a reason (422 `required`, field `reason`). The reason is kept as a note of kind
  `reopen`, and a `reopened` event points at it. `closed_at` and `closed_by` are cleared. The
  earlier outcome note and the close event stay. The start date and the planned sessions are kept
  (PRD open item 4).
- **The server is the check** (inv#3). `journeys.close` is held by the Doctor role only. The
  administrator is refused unless an administrator grants the permission to a role.

**Edit (PRD req. 20; decided by the Product Owner, 2026-12-19).** `PATCH /journeys/{id}`
(`journeys.manage`, `version`) changes the doctor, the start date and the planned sessions of an
Active or On hold journey, with checks 6 to 8 above. A stale `version` answers 409 `stale_record`.
The body is `extra="forbid"` and has no category field, so one is refused. It may carry
`treatment_id`, with these rules: if the journey has no treatment, the value is set after check 5
(active, clinical, of the journey's category); if the journey already has one, a different value
answers 422 `treatment_change_not_allowed` (field `treatment_id`) and the same value is a no-op. While
`journeys.require_treatment` is on, an edit of a journey that has no treatment and gives none answers
422 `required`, field `treatment_id`, so a journey started with the setting off is completed by an
edit. The category and an existing treatment do not change: a different treatment is a new journey, because moving
items between journeys is out of scope (PRD Deferred). A closed journey is not edited (409
`journey_move_not_allowed` naming the status). An `edited` event records which fields changed
(names only).

**Notes (PRD req. 5).** `POST /journeys/{id}/notes` (`journeys.manage`, Idempotency-Key) adds a
note of kind `note` (1 to 2000 characters, line breaks allowed) to an Active or On hold journey,
with a `note_added` event. It locks the journey row `FOR SHARE`, so a close racing the note runs
after it or refuses it. There is no edit or delete route for notes or events (inv#5). A correction
is a new note.

**Journey events (PRD req. 10).** Every start, edit, hold, resume, completion, discontinuation,
reopening and note writes a `journey_event` row: the kind, the time, the user, the old and new
status where relevant, and the note id where relevant. Events are written in addition to the audit
rows (inv#6).

**The AC-APT-03 rule in F-08 (PRD req. 11, 12; REQ-APT-007, VR-020).** `journeys.link.check_link(db,
actor, *, patient_id, branch_id, type_id, journey_id, current_journey_id=None)` is the one
authority. F-08's `book` (including book and arrive, and the rebook of a missed appointment) and
`reschedule` call it. It runs in the booking's own transaction:

1. If `journeys.enabled` is off: a `journey_id` in the request answers 422 `journeys_disabled`
   (field `journey_id`), and no rule applies. F-08 then behaves exactly as it does today.
2. The type's flag `appointment_type.needs_journey` (read from the row the booking already
   validated) decides whether a journey is required. A required journey that is missing answers 422
   `journey_required` (field `journey_id`, message "Choose the patient's treatment journey for this
   appointment type.").
3. A given journey is read through `scoped(...)` and locked `FOR SHARE`. Another organisation's
   journey, or one at a branch the actor does not hold, answers 422 `invalid_value` (field
   `journey_id`, "Choose a journey from the list."), so ids cannot be probed.
4. A visible journey of another patient answers 422 `journey_other_patient`. One at another branch
   than the appointment's answers 422 `journey_other_branch`.
5. A journey that is not Active answers 409 `journey_not_active`, with `details.status`.
6. For an optional type, a journey may be given or left out. The same checks 3 to 5 apply when it is
   given.
7. A new patient booked in the same request has no journey yet. A type that needs a journey
   therefore answers `journey_required`, and the desk books a Consultation instead.

*Reschedule (PRD req. 12).* `RescheduleIn` gains an optional `journey_id`:
- If the appointment is already linked, the link stays. A different `journey_id` answers 422
  `journey_change_not_allowed`, because moving between journeys is out of scope. The linked journey
  must still be Active when its type needs a journey, so a move of an On hold or closed journey's
  appointment answers `journey_not_active`. Reception can cancel it, or the doctor resumes or
  reopens the journey.
- If it is not linked (saved before F-10) and its type needs a journey, a `journey_id` is required,
  as for a new booking. The link is set with the move.
- Cancel, arrival, mark-missed and close-missed never check a journey. Old unlinked appointments stay
  usable for those actions unchanged.

*Where it sits in the existing checks and lock order.*
- **Booking:** after check 4 (the type) and after `_locked_patient`, before the savepoint and
  `_take_slot`.
- **Reschedule:** after `_locked`, `check_version`, `_scheduled_only` and `_not_missed`, before
  `_take_slot`.
- The documented lock order becomes: appointment row → patient row → **journey row (shared)** →
  doctor-day → holiday date (shared) → doctor's leave (shared).
- Journey writes take only the journey row (`FOR UPDATE`; `FOR SHARE` for a note). A start takes
  the patient row and then inserts. No path takes a journey lock and then waits for a patient,
  appointment or doctor-day lock, so no cycle exists.
- Arrival still locks the appointment row only: progress is worked out on read, so arrival writes
  nothing to a journey.

*Concurrency (PRD req. 18).* A booking holds `FOR SHARE` on the journey until it commits, and a close
needs `FOR UPDATE`:
- If the close commits first, the booking reads the row afresh after the wait
  (`populate_existing`) and answers `journey_not_active`.
- If the booking takes the share lock first, the close waits and the booking succeeds against an
  Active journey.
- The check and the booking share one transaction. A test races the two with two sessions.

*Responses.* `GET /appointments/options` adds `needs_journey` and `counts_as_session` to each type
and `journeys_enabled` to the answer. Appointment answers (`_out`, day view rows) add `journey`
(`{id, label}`, where the label is the treatment name). These are additive fields.

**Progress (PRD req. 7; REQ-TRT-004, BR-TRT-025).** Progress is computed on read, never stored.
`rules.progress(planned, linked, counting_type_ids, now)` takes the journey's linked appointments as
plain values (id, type id, status, `starts_at`, `ends_at`) and returns:
- **done**: linked appointments with status `arrived` or `completed`, whose type has
  `counts_as_session`. `completed` is included because F-09 completes an arrived appointment.
- **planned**: the journey's value, or none. The card then shows "n sessions done" with no bar.
- **last visit**: the latest linked appointment with status `arrived` or `completed`, of any type.
- **next visit**: the earliest linked appointment with status `scheduled` whose slot end is after
  now. A slot that has not ended cannot be past its cut-off, whichever of the three modes is set,
  so `Cutoffs` is not needed.

The service reads the linked appointments of a page of journeys in one query (index on
`appointment.journey_id`) and calls the function once per journey. F-13 changes the input to its
executed procedures in this one place. Storing a counter was rejected: it would need a write on
every arrival, cancel and F-09 completion, and a recount on every flag change, which is a second
authority for the same number.

**Timeline (PRD req. 9; REQ-TRT-004, D-33, AC-TRT-03).** `GET /journeys/{id}/timeline?page=`
merges, newest first:
- the journey's own `journey_event` rows;
- the `appointment_status_event` rows of appointments whose `journey_id` is this journey (booked,
  rescheduled, cancelled, arrived, missed, missed_closed).

Each item holds `{source, kind, label, at, user, journey_event_id | appointment_id, note_id?,
appointment: {date, time, doctor, type}?}`. Only rows joined to this journey's id are read, so
another journey's items cannot appear (AC-TRT-03). Notes are listed in the journey view's Notes
section, not in timeline labels. The timeline never carries a reason or note text. `rules.merge_timeline`
orders by time, then by source and id, so the order is stable.

**Lists (PRD req. 13; REQ-TRT-005, AC-TRT-01).**
- *Patient cards:* `GET /patients/{patient_id}/journeys` returns every journey of the patient at
  the actor's branches, ordered by `rules.STATUS_ORDER` (Active, On hold, Completed, Discontinued),
  then by start date, newest first. Each card carries category, treatment, doctor, status, start
  date, closed date, progress, last visit and next visit.
- *Treatments list:* `POST /journeys/search` (body, so a patient search never travels in a URL, as
  F-06 does) takes status (default Active), category, doctor, `q` (F-06's name, number and mobile
  condition `_text_condition`, made public as `text_condition`) and page. The page size comes from
  `patients.page_size`, whose help text gains "and journeys on Reception › Treatments". It returns
  the journeys of the actor's branches, with the patient's name and number only for an actor with
  `patients.view`.

**Doctor visibility (PRD req. 16).** A user with `journeys.view` sees every journey at their
branches, whichever doctor it belongs to (Open architecture decision 5). The Treatments list's
doctor filter defaults to the doctor linked to the user, when there is one. The timeline lists the
linked appointments' events to `journeys.view`. Opening an appointment from the timeline still goes
through F-08's rules: without `appointments.view_all`, another doctor's appointment answers 404, and
the screen then shows no link.

**Settings switch (PRD req. 15).** `journeys.enabled` (organisation, default on). When it is off:
- every journey route answers 409 `journeys_disabled`;
- the menu entry, the Journeys section of the patient panel and the Journey field of the booking and
  reschedule dialogs are hidden;
- `check_link` applies no rule (step 1 above), so F-08's answers are exactly today's;
- links already saved stay on their appointments and are shown again when the switch is back on.

**Screens (PRD req. 19; prototype `.journey`, `.progress`, the patient profile cards, the booking
dialog).**
1. **Journeys section in the Reception patient details panel** (`PatientSummary`, under the
   details, before Documents; shown with `journeys.view` while the switch is on):
   - one `JourneyCard` per journey: treatment (category below it), status badge, progress bar with
     "3 of 6 sessions", doctor, "Since <start>", "Last visit <date>", and "Next <date time>" or, for
     an Active journey, "Next session not booked";
   - a **Start journey** button (`journeys.manage`, not on a closed patient);
   - each card opens the journey view;
   - loading, empty ("No treatment journeys yet") and error states.
2. **Journey view** `/reception/treatments/:journeyId`:
   - a header with patient (linked to Register / search), category, treatment, doctor, start date,
     status and progress;
   - the actions the user may take: Add note, Edit, Put on hold or Resume (`journeys.manage`); Close
     and Reopen (`journeys.close`). A button the user may not use is not rendered: there is no
     disabled Close button;
   - the Notes list (kind, author, time, text);
   - the Timeline, with Load more.
3. **Dialogs** (shared `Dialog`):
   - Start journey: category, treatment filtered by category (marked required, or optional when
     `journeys.require_treatment` is off, read from `GET /journeys/options`), doctor, start date,
     planned sessions;
   - Edit;
   - Put on hold and Resume (a confirmation);
   - Close: Completed or Discontinued, outcome notes required, and the list of Scheduled
     appointments with the warning "These appointments stay booked. Reschedule or cancel them on
     Appointments.";
   - Reopen: reason required;
   - Add note.
4. **Reception › Treatments** `/reception/treatments` (menu entry after Appointments,
   `journeys.view`): a `FilterBar` with status chips and counts, a category select, a doctor select
   and patient search; a `DataTable` with patient, treatment, doctor, status, progress, last and
   next visit; rows open the journey view; a `Pager`.
5. **F-08 dialogs:**
   - Booking dialog: a **Journey** select appears once a patient is chosen. It lists the patient's
     Active journeys at the booking's branch ("Treatment · Dr name · since date"). It is required
     when the type needs a journey; otherwise it offers "No journey". It is hidden for a new patient
     and while the switch is off. A refusal names the field.
   - Reschedule form: for a linked appointment it shows the journey as text; for an unlinked one
     whose type needs a journey, the same select, required.
   - The appointment dialog's details show the journey.
   - Rebook from the missed list pre-fills the missed appointment's journey.

New shared parts, added to the gallery `/dev/ui` and `look.test.ts` first (inv#13): `ProgressBar`
(`role="progressbar"` with `aria-valuenow`, `aria-valuemax` and a text label), `JourneyCard`
(keyboard-focusable button card), and `Timeline` (an ordered list with a time and a label per item).
The look goes into `theme.css` only: the card border, the selected state and the progress track and
fill, from the prototype's `.journey` and `.progress` styles.

Differences from the prototype, for the Product Owner's approval with this plan:

| # | Prototype | F-10 | Reason |
|---|---|---|---|
| P1 | Journey cards on the patient profile page and the consultation | A Journeys section in the Reception patient details panel; the profile is F-18 and the consultation F-09 | PRD req. 6, 13, 19 (definition decision) |
| P2 | A journey has a free-text name ("Acne") | The card shows the treatment, with its category below; no free-text name | PRD req. 1 (category and treatment from the masters, inv#19) |
| P3 | Journeys are created inside the consultation; planned sessions follow the recommended procedures | A Start journey dialog from the patient panel; planned sessions typed, pre-filled from the treatment | PRD req. 6 (definition decision); F-09 adds the consultation path |
| P4 | Card shows "n of m sessions · doctor" and "Next ..." or the outcome text | Also the status badge, start date and last visit; a closed card shows "Completed on <date>" or "Discontinued on <date>"; the outcome note is on the journey view; a journey with no plan shows "n sessions done" without a bar | PRD req. 7, 13; AC-TRT-01 |
| P5 | "All treatments" and per-journey chips filter the profile's tabs | Opening a card shows the journey view with its header, notes and timeline | PRD req. 14; AC-TRT-03 |
| P6 | No hold, resume, close, reopen, edit or notes controls | Dialogs for each, shown only to users with the permission | PRD req. 2 to 5, 3a; AC-TRT-02 |
| P7 | Booking "Treatment" lists Active and On hold journeys and "No treatment yet / new concern"; refused only for the type names Follow-up and Treatment session | "Journey" lists Active journeys only; required by the type's **needs a journey** flag; "No journey" offered only for an optional type | PRD req. 8, 11 (inv#9: not by name) |
| P8 | The reschedule menu has no treatment | Journey shown for a linked appointment; required select for an unlinked one whose type needs it | PRD req. 12 |
| P9 | No clinic-wide list; only a Reports card "Treatments" and the Follow-ups "Sessions not booked" tab | Reception › Treatments list with filters; Reports and Follow-ups stay with F-19 and F-16 | PRD req. 13, REQ-TRT-005 |
| P10 | Appointment types are a plain list | Two flags on the appointment-type form: "Needs a journey" and "Counts as a session" | PRD req. 8 |

All names, mobiles and numbers on screens, in tests and in screenshots are invented (inv#8).

## Reuse

| Need | Reused | Notes |
|---|---|---|
| Organisation and branch scoping | `core/scoping.scoped` | The three tables are `BranchScoped` (inv#2) |
| Access rules | `core/permissions.require`, `require_any`; `PERMISSIONS`, `DEFAULT_ROLES`, `MODULE_TITLES`; `sync-permissions` | Three new codes (decision 4) |
| Shared columns, legacy trace | `models/base.CoreColumns`, `BranchScoped`, `LegacyTrace` | inv#14; F-22 loads migrated journeys (D-35) into these tables |
| Repeated submissions, outdated copies | `core/idempotency.run_once`, `core/versioning.check_version` | inv#11 |
| Audit and the masking of note text | The session hook; `__audit_masked__ = ("text",)` on `journey_note` (the mechanism `app_user.password_hash` uses) | inv#6, inv#21; PRD req. 17 (no note text in the activity history); `audit/activity.TABLE_LABELS` extended |
| Categories, treatments, doctors at a branch | `masters/models/treatments` (`TreatmentCategory`, `ProcedureMaster.is_clinical`, `default_sessions`), `masters/service.active_options`, `patients/service._doctor_at` (made public as `doctor_at_branch`) | Read only; F-04 is unchanged apart from the two flags |
| Appointment-type flags on the master form | `masters/catalogue.py` `_simple(..., fields=(FieldDef(..., "bool", default=False), ...))`, as treatment categories declare theirs | The generic form, list, Excel template and import show them with no screen code |
| Patients | `patients/service.clinic_patients`, `check_open`, `active_clinic_branch`, `branch_today`, `_text_condition` (made public as `text_condition`), `page_size` | No rule copied |
| Appointments | `Appointment`, `AppointmentStatusEvent` (read for progress and timeline); the booking and reschedule service (one call added); the F-08 lock helpers and `_locked_patient` pattern | F-08's slot, overbooking, arrival, missed and visit rules are untouched (PRD Must not change) |
| Settings | `settings/catalogue.py`, `get_setting` | inv#16; three new entries |
| Invented data | `devdata/synthetic.Synthetic` | `Synthetic.journeys(...)`, two invented flagged appointment types |
| Screens | `Card`, `Badge`, `Button`, `Dialog`, `Select`, `TextField`, `TextArea`, `ChoiceGroup`, `DataTable`, `FilterBar`, `Pager`, `States`, `Detail`, `Note`; F-06's `receptionApi`, `idempotency.ts`; F-08's `BookingDialog`, `AppointmentDialog`, `appointmentsApi` | New shared parts `ProgressBar`, `JourneyCard`, `Timeline`, added to the gallery first (inv#13) |

Considered and not built:
- A stored session counter on the journey: rejected under *Progress*.
- A journey picker that also offers On hold journeys (the prototype): PRD req. 11 refuses them.
- Matching the type names "Follow-up" and "Treatment session" in code: refused by PRD req. 8 and
  inv#9.
- A separate journey status master: the four statuses and their moves are a fixed rule table, like
  F-08's `rules.MOVES`, because the Master PRD defines them and the moves carry permission rules.
- A notification when a journey changes: not required by the PRD.

**Build / Reuse / Buy.** Not applicable. F-10 introduces no nontrivial capability beyond the
project's own record keeping:
- a journey is a domain record with a fixed status table;
- progress is a count over rows the project already stores;
- the timeline is a merge of two event tables.

Every part is built from the project's existing modules (above). No library, service or product is
a credible candidate for a patient-specific clinical record inside this application. No external
source is relied on.

## Contracts / schema / data changes

**Migration** `f_10_treatment_journeys` (one Alembic revision, `down_revision = "e8a4d2c6f1b3"`,
inv#4). No data is written apart from the flag defaults. Table names follow Master PRD §12 (4.7:
`treatment_journey`, `journey_note`); F-10 adds `journey_event`, which the Master PRD version at
Verify records.

1. `appointment_type`: add `needs_journey` boolean not null server default `false` ("Appointments of
   this type must be linked to an Active treatment journey") and `counts_as_session` boolean not null
   server default `false` ("An arrived appointment of this type counts as a session of its
   journey").
   - Every existing row gets `false` for both. On `develop` the only system value is
     `consultation`. The clinic's own follow-up and session types come from the master load (F-05,
     value maps from the current application's distinct values). They are ticked by the
     administrator in Admin › Masters after that load (`EXT-62-1`), never matched by name.
   - `seed-synthetic` adds two invented types with the flags set.
2. `treatment_journey` (source: none; D-35 migrated journeys come with F-22):

| Column | Type | Rule |
|---|---|---|
| `patient_id` | FK `patient` not null | |
| `treatment_category_id` | FK `treatment_category` not null | Active value for a new journey (inv#19) |
| `treatment_id` | FK `procedure_master`, nullable | Active, clinical, of the chosen category. Required by the service while `journeys.require_treatment` is on; empty only when it is off (PRD req. 21) |
| `doctor_id` | FK `doctor` not null | Works at the branch |
| `start_date` | date not null | The branch's calendar date |
| `planned_sessions` | integer | Check `planned_sessions IS NULL OR planned_sessions BETWEEN 1 AND 999` |
| `status` | varchar(20) not null default `active` | Check in (`active`, `on_hold`, `completed`, `discontinued`) |
| `origin` | varchar(20) not null default `patient` | Check in (`patient`, `consultation`); F-10 writes only `patient` |
| `closed_at` | timestamptz | Set on close, cleared on reopen |
| `closed_by` | FK `app_user` | As `closed_at` |

   Plus the shared columns, `organisation_id`, `branch_id`, `version` and the legacy trace (inv#14).
   Check: `(status IN ('completed','discontinued')) = (closed_at IS NOT NULL)`. Indexes:
   `(patient_id, status)`; `(branch_id, status, start_date)`; `(doctor_id, status)`;
   `(treatment_category_id)`; the legacy unique index.
3. `journey_note` (append-only; no route edits or deactivates it): `journey_id` FK not null, `kind`
   varchar(20) not null check in (`note`, `outcome`, `reopen`), `text` text not null (the service
   caps it at 2000 characters for `note` and `outcome`, 500 for `reopen`), `author_id` FK `app_user`,
   `written_at` timestamptz not null. Index `(journey_id, written_at)`. `__audit_masked__ =
   ("text",)`.
4. `journey_event` (append-only): `journey_id` FK not null, `kind` varchar(20) not null check in
   (`started`, `edited`, `held`, `resumed`, `completed`, `discontinued`, `reopened`, `note_added`),
   `at` timestamptz not null, `user_id` FK `app_user`, `from_status`, `to_status` varchar(20),
   `note_id` FK `journey_note`, `fields` varchar(200) (the changed field names of `edited`). Index
   `(journey_id, at)`.
5. `appointment.journey_id`:
   - The migration first counts the rows where it is not empty. On `develop` the count is 0, because
     F-08 never writes it. If any are found, it stops with a message and changes nothing.
   - It then adds the foreign key `fk_appointment_journey_id_treatment_journey` (`ON DELETE
     RESTRICT`) and the partial index `ix_appointment_journey_id` (`WHERE journey_id IS NOT NULL`).
   - The model's `STUB(F-10)` comment is replaced.

`Docs/DATA_DICTIONARY.md` is regenerated (`backend/scripts/gen_data_dictionary.py`).

**Settings (catalogue, inv#16; area `consultation`, the doctor's clinical settings, because §11 has
no Treatments area).**
- `journeys.enabled`: organisation, bool, default on. Label "Treatment journeys"; help "Doctors
  start and close treatment journeys, reception links follow-up and session appointments to them,
  and Reception › Treatments lists them (the current application has no journeys). When off,
  journeys are hidden and appointments need no journey."
- `journeys.require_treatment`: organisation, bool, default **on**. Label "Treatment required for a
  journey"; help "On: starting or editing a journey needs a treatment category and a treatment. Off:
  the category is enough and the treatment may be left empty."
- `journeys.max_future_start_days`: organisation, int, default 30, 0 to 365. Label "Journey start
  date: days ahead"; help "How many days after today a new journey's start date may be. 0 allows
  today or earlier only."
- `patients.page_size`: help text extended only.

**Permissions (inv#3; module `journeys`, title "Treatment journeys").** See decision 4.

| Code | Meaning | Default roles |
|---|---|---|
| `journeys.view` | See journeys, their progress, notes and timeline, and the Treatments list | admin, manager, reception, doctor, procedure_staff |
| `journeys.manage` | Start a journey, edit it, put it on hold, resume it, add a note | doctor, admin (Product Owner decision 2026-12-19; Master PRD §3.2 gives the administrator view only) |
| `journeys.close` | Mark a journey Completed or Discontinued, and reopen it | doctor |

**Routes** (prefix `/api/v1`; each has an organisation and a branch isolation case; every error is
`{error: {code, message, field, request_id, details?}}`; every journey route answers 409
`journeys_disabled` while the switch is off).

| Method and path | Rule | Purpose and errors |
|---|---|---|
| `GET /journeys/options` | `require("journeys.view")` | Active categories, clinical treatments with their category and default sessions, doctors at the active branch, statuses with labels, `require_treatment`, `max_future_start_days`, today on the branch clock, `can_manage`, `can_close`, the user's linked doctor |
| `GET /patients/{patient_id}/journeys` | `require("journeys.view")` | The patient's cards with progress; 404 for a patient the actor may not see |
| `GET /journeys/active?patient_id=&branch_id=` | `require_any("journeys.view", "appointments.manage")` | The booking picker: the patient's Active journeys at the branch (id, label, doctor, start date); 404 for a patient the actor may not see |
| `POST /journeys/search` | `require("journeys.view")` | Treatments list `{items, total, page, page_size, counts}`; 422 `invalid_value` for an unknown status |
| `GET /journeys/{id}` | `require("journeys.view")` | Header, progress, notes, Scheduled linked appointments, allowed actions |
| `GET /journeys/{id}/timeline?page=` | `require("journeys.view")` | Merged timeline, newest first |
| `POST /journeys` | `require("journeys.manage")` + `Idempotency-Key` | 201 `{journey}`; 422 `required` (including `treatment_id` while `journeys.require_treatment` is on), `invalid_value`, `treatment_not_in_category`, `doctor_not_at_branch`, `start_date_too_far`; 409 `outside_location`, `patient_closed`, `patient_inactive` |
| `PATCH /journeys/{id}` | `require("journeys.manage")` | `{doctor_id?, start_date?, planned_sessions?, treatment_id? (only to fill an empty one), version}`; 200; 409 `stale_record`, `journey_move_not_allowed` (closed); 422 as start for the changed fields, `treatment_change_not_allowed`; writes an `edited` event |
| `POST /journeys/{id}/hold` | `require("journeys.manage")` + `Idempotency-Key` | `version`; 200; 409 `stale_record`, `journey_move_not_allowed` |
| `POST /journeys/{id}/resume` | `require("journeys.manage")` + `Idempotency-Key` | As hold |
| `POST /journeys/{id}/close` | `require("journeys.close")` + `Idempotency-Key` | `{outcome, notes, version}`; 200 `{journey, scheduled}`; 422 `required` (`notes`), `invalid_value` (`outcome`); 409 `stale_record`, `journey_move_not_allowed` |
| `POST /journeys/{id}/reopen` | `require("journeys.close")` + `Idempotency-Key` | `{reason, version}`; 200; 422 `required` (`reason`); 409 `stale_record`, `journey_move_not_allowed` |
| `POST /journeys/{id}/notes` | `require("journeys.manage")` + `Idempotency-Key` | `{text}`; 201; 422 `required` (`text`); 409 `journey_move_not_allowed` (closed journey) |

There is no `DELETE` route; a test reads the route table.

**Changes to F-08 routes (deliberate, AC-APT-03):**

| Route | Change |
|---|---|
| `GET /appointments/options` | Types gain `needs_journey`, `counts_as_session`; answer gains `journeys_enabled` |
| `POST /appointments` | Body gains optional `journey_id`; new answers 422 `journey_required`, `journey_other_patient`, `journey_other_branch`, `journeys_disabled`, `invalid_value` (field `journey_id`); 409 `journey_not_active` |
| `POST /appointments/{id}/reschedule` | Body gains optional `journey_id`; the same answers, plus 422 `journey_change_not_allowed` |
| `GET /appointments/{id}`, `GET /appointments/day` | Rows gain `journey` `{id, label}` |

**Changes to F-06 code (no behaviour change):** `_doctor_at` gets a public name
`doctor_at_branch`; `_text_condition` gets a public name `text_condition`. The F-06 tests run
unchanged as the proof.

**Changes to F-04:** two `FieldDef` entries on `appointment-types` in `masters/catalogue.py` and the
two model columns. `check_catalogue` and `tests/test_masters_framework.py` cover them.

## Security implications

- **Isolation.**
  - Every journey, note, event and timeline query is scoped to the organisation and the actor's
    branches (inv#2). A journey of another organisation or of a branch the actor does not hold
    answers 404 on journey routes, and 422 `invalid_value` in the booking picker check, so ids
    cannot be probed.
  - The patient behind a journey is read through `clinic_patients`. Patient name and number appear
    only for `patients.view`.
  - The timeline reads only rows joined to the journey's own id (AC-TRT-03).
- **Server-side permissions** on every route (inv#3).
  - The close and reopen routes require `journeys.close`, held only by the Doctor role by default.
    The administrator is not a bypass: `Actor.can` reads the role grants.
  - The screens hide Close and Reopen without the permission, but the server refuses anyway
    (AC-TRT-02).
  - `check_link` is enforced in the F-08 service, not only in the dialog (PRD req. 11).
- **Audit.**
  - All three tables are audited by the session hook, with before and after values (inv#6).
  - `journey_note.text` is masked in the audit row, so no note, outcome or reopen text reaches the
    activity history (PRD req. 17, inv#21). Events hold ids, codes and times only.
  - Audit rows are read only through Activity history with `audit.view` (inv#18).
- **No personal data in logs or URLs.** Only ids travel in query strings. The Treatments list's
  patient search goes in a POST body. Errors name the field and never repeat a value (inv#21).
- **Integrity.**
  - Row locks make status moves exclusive. The shared journey lock makes a booking and a close
    serialise.
  - `version` refuses outdated copies, and idempotency keys replay repeated submissions (inv#11).
  - Notes and events are never edited or deleted (inv#5).
  - Closing a duplicate patient leaves its journeys on it (inv#22).
- **No real data** in seeds, tests or screenshots (inv#8).

## Rollback

- **First line, no deployment:** switch `journeys.enabled` off. F-08 then behaves exactly as before
  F-10, the journey screens disappear, and nothing is lost.
- **Before real use** (no journeys typed by the clinic yet): revert the merge commit, then run
  `alembic downgrade e8a4d2c6f1b3`.
  - The downgrade drops the foreign key and the index on `appointment.journey_id`. It sets the
    column back to empty, because development rows would otherwise point at dropped journeys. It
    then drops `journey_event`, `journey_note` and `treatment_journey`, and the two flag columns.
    All of these hold only invented development and test rows.
  - The permission rows added by `sync-permissions` stay in `permission` without routes, the
    existing behaviour for unknown codes.
  - Values stored for the three new settings stay in `setting_value` and are ignored.
  - The two F-06 renames revert with the commit.
- **After the clinic has recorded journeys:** no downgrade, because journeys are clinical records
  (inv#5). Switch off if needed, and fix forward with a new migration (inv#4).

## Testing

The test plan is risk-proportionate. The high-risk parts get direct, adversarial tests: the
AC-APT-03 rule in booking and reschedule, the booking and close race, the doctor-only close and
reopen, the administrator's `journeys.manage` default, and isolation. Pure rules (moves, progress, start-date bound, timeline order) get unit tests
without a database. Screens get component tests and one desktop browser journey.

| Task | Focused tests (run while building) |
|---|---|
| T1 | `tests/test_journey_rules.py` (no database): the moves table (every allowed and refused pair, Completed and Discontinued reach Active only by reopen), status order, the start-date bound at 0, at the limit and one day past it. `tests/test_journeys.py`: start with every check of *Start* (inactive category or treatment refused, treatment of another category, non-clinical treatment, **`journeys.require_treatment` on (default): a start and an edit without a treatment refused 422 naming `treatment_id`; off: a start and an edit without a treatment accepted while the category stays required and a given treatment is still checked against the category**, doctor not at the branch, closed or inactive patient, outside location, future date past the setting, a past date accepted, planned sessions empty or 1 to 999); several Active journeys at once (BR-TRT-023); repeated start with one `Idempotency-Key` makes one journey; hold, resume, close and reopen with their events; close without notes 422 naming `notes`; reopen without a reason 422 naming `reason`; reopen keeps start date, planned sessions and the earlier outcome note; edit (`PATCH`) changes doctor, start date and planned sessions, writes an `edited` event naming the fields only, refuses a category in the body, fills an empty treatment (checked against the category, with the setting on it is required) and refuses changing an existing one with 422 `treatment_change_not_allowed`, refuses a closed journey, and answers 409 with a stale `version`; the administrator can start, edit, hold, resume and add a note by default and a role without `journeys.manage` is refused (403); two simultaneous status changes give one result and one conflict (two sessions); notes append only, refused on a closed journey; no `DELETE` route; the audit row of a note masks its text; migration up and down (two flags, three tables, the foreign key and its guard); data dictionary test; `tests/test_permissions_declared.py`, `tests/test_settings_registry.py` and `tests/test_masters_framework.py` green with the new codes, settings and fields; the close and reopen routes refused for reception, procedure staff, manager and the administrator by default (403), allowed for a role granted `journeys.close` |
| T2 | `tests/test_journey_link.py`: AC-APT-03. A type with `needs_journey` cannot be booked, booked and arrived, or rebooked without a journey (422 `journey_required` naming `journey_id`). It books with an Active journey of the patient. A journey of another patient, of another branch, of a branch not held, of another organisation, On hold, Completed or Discontinued is refused with its code. An optional type books with and without a journey. A new patient with a type that needs a journey answers `journey_required` and takes no patient number. Reschedule: an old unlinked appointment of a needs-journey type requires a journey and is then linked; a linked appointment keeps its link, refuses a different one, and refuses a move while its journey is On hold. Cancel, arrive and close-missed of an old unlinked appointment still work. A booking and a close racing (two sessions, both orders) give either a booked appointment against an Active journey or `journey_not_active`, never a booking on a closed journey. With `journeys.enabled` off, F-08's answers are unchanged and a `journey_id` is refused with `journeys_disabled`. **The F-08 suites** `test_appointments_booking.py`, `test_appointments_arrival.py`, `test_appointments_missed.py`, `test_appointments_schedule.py` and `test_isolation_appointments.py` run and stay green, with only the deliberate changes listed below |
| T3 | `tests/test_journey_rules.py` adds `progress` (no database): only `arrived` and `completed` of counting types count; cancelled, missed and scheduled do not; no plan gives the count only; last visit is the latest arrived of any type; next visit is the earliest Scheduled whose slot has not ended, and is empty when none. `tests/test_journey_reads.py`: AC-TRT-01 (two journeys of one patient give two cards, each with its own done count and next visit); card order Active, On hold, Completed, Discontinued; AC-TRT-03 (a journey's timeline holds its own events and its linked appointments' events, never another journey's, never a note text); the Treatments list filters and counts, the patient name only with `patients.view`, a doctor sees every journey at their branches; the picker lists Active journeys only. `tests/test_isolation_journeys.py`: every route of the module from the route table has an organisation case and a branch case; another organisation's and branch's journeys answer 404 |
| T4 | Vitest `features/journeys/*.test.tsx`: the panel cards (two cards with their own progress and next visit; empty, loading and error states); the journey view (notes, timeline, Load more); a receptionist sees no Close and no Reopen button; the doctor's Start, Edit, Hold, Resume, Close (outcome required, Scheduled appointments listed) and Reopen (reason required) dialogs; the Treatments list filters. `features/appointments/appointments.test.tsx`: the Journey field (required for a needs-journey type, "No journey" for an optional type, hidden for a new patient and with the switch off; a refusal named on the field); reschedule of an unlinked needs-journey appointment. `ProgressBar`, `JourneyCard` and `Timeline` in `components.test.tsx`, the gallery and `look.test.ts`. Playwright `e2e/journeys.spec.ts` at desktop width: a doctor starts two invented journeys; reception books a needs-journey type with the picker, is refused without it, marks arrival, and sees "1 of 6 sessions"; the doctor closes one journey with a Scheduled appointment listed, and reopens it; reception has no Close button. Screenshots with `E2E_SCREENSHOTS` beside the prototype's patient profile journey cards and booking dialog |

**Deliberate changes to F-08 tests (PRD Must include; the only ones):**
1. `test_appointments_schedule.py` line 228, which asserts that `journey_id` has no foreign key,
   becomes an assertion that the key to `treatment_journey` exists.
2. `test_appointments_booking.py::test_a_follow_up_type_without_a_journey_is_accepted` becomes "a
   type without the needs-journey flag books without a journey". Its new counterpart in
   `test_journey_link.py` books a flagged type and is refused without one.
3. `appointments.test.tsx` fixtures gain `journey: null`, `journeys_enabled` and the two type flags.
   The existing assertions are unchanged.

Every other F-08 test stays unchanged. Following the Product Owner's A6 decision, the full backend
suite runs once per Feature, after the last integration, not per task. Vitest and the desktop
browser tests run at Feature Verify and in CI.

## Material scope

- `backend/app/modules/journeys/` (new: `__init__.py`, `models.py`, `rules.py`, `link.py`,
  `service.py`, `routes.py`, `schemas.py`)
- `backend/alembic/versions/<date>_<rev>_f_10_treatment_journeys.py` (new)
- `backend/app/main.py` (router), `backend/app/models/registry.py` (models)
- `backend/app/core/permissions.py` (three codes, defaults, module title)
- `backend/app/modules/settings/catalogue.py` (three new entries; `patients.page_size` help text)
- `backend/app/modules/masters/models/lists.py` and `masters/catalogue.py` (the two flags)
- `backend/app/modules/appointments/models.py` (the foreign key, the index, the comment),
  `service.py` (`check_link` calls in `book` and `reschedule`; `journey` in answers; type flags and
  `journeys_enabled` in `options`), `schemas.py` (`journey_id` on `AppointmentIn` and `RescheduleIn`)
- `backend/app/modules/patients/service.py` (`doctor_at_branch`, `text_condition`; no behaviour
  change)
- `backend/app/modules/audit/activity.py` (table labels)
- `backend/app/devdata/synthetic.py` (invented journeys and two flagged appointment types)
- `backend/tests/` (the files above; the two deliberate F-08 test changes)
- `Docs/DATA_DICTIONARY.md` (regenerated)
- `frontend/src/features/journeys/` (new), `frontend/src/features/reception/PatientSummary.tsx`
  (the Journeys section), `frontend/src/features/appointments/` (`BookingDialog.tsx`,
  `AppointmentDialog.tsx`, `MissedTab.tsx` rebook pre-fill, `appointmentsApi.ts`,
  `appointments.test.tsx`), `frontend/src/app/App.tsx` (routes),
  `frontend/src/components/layout/menu.ts` (one entry), `frontend/src/components/ui/ProgressBar.tsx`,
  `JourneyCard.tsx`, `Timeline.tsx`, `frontend/src/features/dev/GalleryPage.tsx`,
  `frontend/src/components/components.test.tsx`, `frontend/src/styles/theme.css` (card and
  progress look only), `look.test.ts` if it lists parts
- `frontend/e2e/journeys.spec.ts` (new)
- At Verify: `Docs/codebase-state.md`, `Docs/Architecture.summary.md` (Modules, Treatment journeys
  data paragraph, the lock order with the journey row, Runtime owners), `Docs/glossary.md`
  (Treatment journey, Session, Progress, Needs a journey), `Docs/invariants.md` if a new rule is
  stated, `Docs/MASTER-PRD.md` (new version: F-10 task statuses, AC-APT-03 delivered here, the
  creation path from the patient now and from the consultation in F-09, the progress rule (Arrived
  appointments until F-13), table `journey_event`, the new permissions and settings),
  `Docs/features/62/ledger.md`

## Estimate

### Effort

Calibrated on measured actuals of **F-08 (#55)**, the newest High-Risk feature, from its ledger:
- Each of the four tasks took 43 to 45 min elapsed from lane start to integration, apart from T4's
  usage-limit wait. Agent compute was about 41, 41, 43 and 28 min, about 2.6 h in total, against an
  approved P50 of 4.75 h.
- One correction round, on T2, took about 5.5 min.
- The full backend suite took 37.8 min. Verify agents took about 82.5 min.

F-10 is smaller than F-08: no job, no slot engine, and no new concurrency primitive beyond a shared
row lock. It does change a merged feature's booking path and adds five screen parts. Its P50s sit at
F-08's actual per-task time plus a margin for one correction round, not at F-08's approved bands.
The Master PRD's five tasks are regrouped into four: T05 (tests) is carried by each task. The
AC-APT-03 change is a task of its own, because it is the high-risk change to merged code.

| | P50 | P90 |
|---|---|---|
| Critical path (excluding PO wait) | 4.75 h | 8.75 h |
| Agent compute | 3 h | 5.75 h |

| Task | Agent compute h P50 / P90 | Elapsed h P50 / P90 |
|---|---|---|
| T1 (F-10-T01, T02) Schema and migration (two appointment-type flags with the master fields, `treatment_journey`, `journey_note`, `journey_event`, the `appointment.journey_id` foreign key with its guard), permissions, the two settings, `rules.py` (statuses, moves, start-date bound), the journey service writes (start, edit, hold, resume, close with the Scheduled list, reopen, notes, events), audit masking, invented data | 0.75 / 1.5 | 1 / 2 |
| T2 (F-10-T02; AC-APT-03) `journeys.link.check_link` in F-08's booking, book and arrive, rebook and reschedule; the shared journey lock in the documented order; the error codes; the switch-off path; the booking and close race; the two deliberate F-08 test changes; the F-08 suites green | 0.75 / 1.5 | 1 / 2 |
| T3 (F-10-T03) `rules.progress` and the timeline merge; the reads (options, patient cards, picker, Treatments list, journey detail, timeline); journey and type labels in F-08 answers; route-table isolation tests; AC-TRT-01, AC-TRT-03 | 0.6 / 1.25 | 0.9 / 1.75 |
| T4 (F-10-T04) The Journeys section in the patient panel, the journey view, the five dialogs, Reception › Treatments, the Journey field in F-08's booking and reschedule dialogs; `ProgressBar`, `JourneyCard`, `Timeline` in the gallery; Vitest, desktop browser test and screenshots; AC-TRT-02 | 0.9 / 1.5 | 1.25 / 2.25 |

The critical path adds the full backend suite once (about 0.65 h) to the task sum. Feature Verify
and Release add about 1.5 / 2.5 h elapsed (F-08's Verify agents took about 82.5 min, with repairs).

### Proof and validation cardinality

- **Configuration:** one: Python 3.12 with PostgreSQL 15 (the CI service and the local machine),
  Node 22.
- **Focused local tests per task:** as in *Testing*. T2 also runs every F-08 appointment test file,
  because it changes F-08's booking path.
- **Concurrency tests:** two real sessions on `renew_test` (threads), not mocks, for two status
  changes and for a booking against a close, as in F-08.
- **Largest expensive node:** the full local backend suite, about 40 min (F-08: 37.8 min), once per
  Feature (A6). The CI `Backend` job takes about 5 min.
- **Intermediate remote proof:** no `dia-ci-full` run is needed.
- **Feature-close integration:**
  - the full backend suite once, with the F-06 and F-08 suites green apart from the two listed
    changes;
  - Vitest;
  - Playwright at desktop width, with screenshots beside the prototype's journey cards and booking
    dialog, shown to the Product Owner before merge (tablet in the later pass; mobile web paused).
- **Mandatory selected CI at PR readiness:** `CI` / `Backend` and `CI` / `Frontend` green at the
  exact head.

### Confidence and unknowns

MEDIUM-HIGH. Unknowns:
- the answers to the Open architecture decisions not yet decided, notably doctor visibility (5)
  (decisions 4 and 11 and the treatment setting were decided by the Product Owner);
- a journey saved without a treatment (setting off) and edited once the setting is on: the edit must
  fill the treatment (decided by the Product Owner), and an existing treatment is never changed;
- whether reviewers want the journey's branch rule (`journey_other_branch`) relaxed for patients
  treated at two branches; only one branch exists today;
- whether a later flag change on an appointment type should rewrite past progress. Computing on
  read makes it do so until F-13 switches the count to procedures;
- how many F-08 Vitest fixtures need the additive fields.

### Cheaper safe alternative

Journeys and the AC-APT-03 rule, without the clinic-wide Treatments list, the edit route and the
Reopen action; the timeline shows journey events only, without the linked appointments' events. P50
2.25 h / P90 4.25 h compute. It is not chosen:
- it leaves PRD requirements 3a, 9 and 13 (REQ-TRT-005) unmet;
- it goes against the Product Owner's reopen decision.

Buying is not applicable (see Build / Reuse / Buy).

### Actuals and forecast

Not applicable yet: no task is past Ready.

### External obligations

| Id | Obligation | Owner | Evidence / status | Blocks |
|---|---|---|---|---|
| `EXT-62-1` | After the master load brings the clinic's own appointment types (F-05 run, value maps reviewed), the clinic administrator ticks "Needs a journey" on the follow-up and treatment-session types and "Counts as a session" on the session type in Admin › Masters; until then no real type requires a journey | Product Owner, clinic administrator | open | deployment |

## Execution recommendation

Run the four tasks one at a time: T1 → T2 → T3 → T4.
- T2 needs T1's journey table, flags and status rules to check a link.
- T3 needs linked appointments (T2) for progress and the timeline, although its unit tests need
  none.
- T4 needs the whole API.

T2 is the high-risk task and gets the Opus reviewer. T1 also gets Opus, because of the doctor-only
close and the migration. T3 and T4 fit the Sonnet lane under the approved mixed-model rule.
Implementation can start once the planning package is approved: `EXT-62-1` blocks only deployment.

## Open architecture decisions

These are recommendations for the planning review. Items marked **PO** go beyond or settle a conflict
inside the PRD and need the Product Owner's explicit decision.

**Decided by the Product Owner at the tech spec (2026-12-19):**
- **Decision 4:** `journeys.manage` (start, edit, hold, resume, add note) is granted by default to the
  Doctor **and the Organisation admin**; `journeys.close` (complete, discontinue, reopen) stays
  Doctor only. This deliberately differs from Master PRD §3.2 (administrator view only); the Master
  PRD version at Verify records it.
- **Decision 11:** a minimal `PATCH /journeys/{id}` for the doctor, start date and planned sessions,
  with `version` (stale answers 409) and an `edited` event, needing `journeys.manage`.
- **Decision 13 (new):** a setting `journeys.require_treatment` (organisation, bool, default on): on,
  starting or editing a journey needs a category and a treatment; off, only the category.

The other decisions below remain recommendations.

| Question | Recommendation | Decision |
|---|---|---|
| 1. How a type is marked "needs a journey" and "counts as a session" (PRD open item 1) | Two boolean columns on `appointment_type`, `needs_journey` and `counts_as_session`, default `false`, declared as `bool` fields on the `appointment-types` master. The generic form, list, Excel template and import show them with no screen code: one migration and two catalogue lines. **Migration defaults:** every existing row gets `false`. `develop` has no "follow-up" or "treatment session" value: the only locked type is `consultation`, and the clinic's types arrive by the F-05 value maps. Nothing is matched by name (inv#9). The administrator ticks the real types after the master load (`EXT-62-1`), and invented data seeds two flagged types. Alternative: declare two new locked system values `follow_up` and `treatment_session` with the flags on. It works on day one without an administrator step, but it fixes two names in code and they could never be renamed or deactivated (inv#19). | |
| 2. The "link rule" of F-10-T01 and whether a linked appointment's treatment must match the journey (PRD open item 5) | The rule that an appointment needs a journey is the type flag of decision 1, not a journey column. Master PRD §12 4.7's "link rule" reads as D-35 / REQ-MIG-113's rule for linking **migrated** history (gap, same day, period, General care). F-22 adds it with its own migration, together with an origin `migration`; F-10 adds no `link_rule` column. There is no treatment match: an F-08 appointment carries no treatment, so the journey *is* the appointment's treatment (VR-020, AC-APT-03). | |
| 3. A Settings switch `journeys.enabled` (PRD req. 15) | Needed, under the CLAUDE.md rule, because the current application has no journeys. Default on, organisation scope, area Consultation. Off: journey routes answer 409 `journeys_disabled`, the screens hide journeys, and `check_link` applies no rule, so F-08 answers exactly as today; saved links stay. It is also the first-line rollback. | |
| 4. Permissions and role defaults (PRD req. 16) — **PO** | `journeys.view`: admin, manager, reception, doctor, procedure_staff. `journeys.manage` (start, edit, hold, resume, note): doctor and admin. `journeys.close` (complete, discontinue, reopen): doctor only. Every code is grantable by an administrator. Master PRD §3.2 gives the administrator **V** (view) only; req. 16 listed "Doctor, and Organisation admin". | **Decided by the Product Owner (2026-12-19):** `journeys.manage` to the Doctor and the Organisation admin; `journeys.close` doctor only. A deliberate difference from §3.2, recorded in the Master PRD version at Verify. |
| 5. Which journeys a doctor sees (PRD open item 3) | All journeys at their branches, through `journeys.view`, with no own-only limit and no `journeys.view_all` code. Reasons: a patient's cards must show every journey (AC-TRT-01); doctors already see every patient at their branches (F-06); and a doctor covering a colleague needs the course. F-08's `appointments.view_all` limits the diary columns only, and it still applies when an appointment is opened from the timeline. The Treatments list's doctor filter defaults to the user's own doctor. Alternative: a fourth code `journeys.view_all`, mirroring F-08. | |
| 6. Start-date bounds (PRD open item 2) | Past dates are allowed without a lower bound (care that began before the new system). Future dates are allowed up to `journeys.max_future_start_days` (organisation, default 30, 0 to 365) after today on the branch clock; beyond that, 422 `start_date_too_far`. The bound is one pure function. Alternative: no future start and no setting, which is simpler but stops a doctor planning a course that starts after a test result. | |
| 7. Closing with Scheduled linked appointments (PRD req. 12) | Warn and list, move nothing, as F-08 does for holidays and leave. The close dialog lists the Scheduled appointments (from the journey detail) before the doctor confirms, and the close answer repeats the list. The appointments stay and remain visible in the day view and the timeline. A later reschedule of one is refused with `journey_not_active` until the journey is reopened, so reception cancels or asks the doctor. Hold behaves the same. Reopen keeps the start date and planned sessions (PRD open item 4). | |
| 8. The data model | `treatment_journey` (status, origin, close fields, `version`), `journey_note` (append-only, kinds `note`, `outcome`, `reopen`, text masked in audit), `journey_event` (append-only timeline and status history), the foreign key and partial index on `appointment.journey_id` in a migration revising `e8a4d2c6f1b3`, guarded by a count of non-empty values. Progress is **computed on read** by one pure function, not stored: no second authority, no write on arrival, and F-13 changes it in one place. | |
| 9. The AC-APT-03 change to F-08's booking and reschedule | One function `journeys.link.check_link`, called after the type check and the patient lock and before `_take_slot`. It takes the journey row `FOR SHARE`, giving the order appointment → patient → journey → doctor-day → holiday → leave. Codes: 422 `journey_required`, `journey_other_patient`, `journey_other_branch`, `journey_change_not_allowed`, `journeys_disabled`, `invalid_value` (not visible); 409 `journey_not_active`. Reschedule keeps an existing link and requires one for an unlinked needs-journey appointment; cancel, arrival and the missed actions never check. Two F-08 tests change on purpose (listed under *Testing*); every other F-08 test stays green. | |
| 10. Screens and differences from the prototype (PRD open item 6) | Journeys section in the Reception patient panel; journey view at `/reception/treatments/:id`; Start, Edit, Hold/Resume, Close and Reopen, and Add note dialogs; **Reception › Treatments** as a menu entry after Appointments (`/reception/treatments`, `journeys.view`); the Journey field in F-08's booking and reschedule dialogs. New shared parts `ProgressBar`, `JourneyCard`, `Timeline`. Differences P1 to P10 above, for approval. | |
| 11. An edit route — **PO** | The PRD names no Edit action in req. 14, but req. 18 requires an edit from an outdated copy to answer 409, which presumes one. Recommend a minimal `PATCH /journeys/{id}` (`journeys.manage`, `version`) for doctor, start date and planned sessions of an Active or On hold journey, with an `edited` event. Category and treatment are fixed. Alternative: no edit; a wrong journey is discontinued and started again. Then the 409 rule of req. 18 applies to status changes only. | **Decided by the Product Owner (2026-12-19):** minimal edit, as recommended (PRD req. 20). |
| 13. Is the treatment required when starting a journey? (PRD req. 21) — **PO** | A setting `journeys.require_treatment` (organisation, bool, default on). On: category and treatment required on start and edit. Off: category only. Enforced in the service by one pure test. | **Decided by the Product Owner (2026-12-19):** configurable, default on. |
| 12. Branch of a linked journey — **PO** (minor) | The journey must be at the appointment's branch (`journey_other_branch`), reading PRD req. 11's "a journey of ... another branch ... is refused" literally. With one branch today this changes nothing. Alternative: allow any journey of the patient at a branch the user holds. | |

## Design preflight

| Item | Answer |
|---|---|
| **1. Authority** | Master PRD CAP-07: REQ-TRT-001 to 006, BR-TRT-023 to 025, VR-032 to 036, AC-TRT-01 to 03, D-11, D-33; REQ-APT-007, VR-020 and AC-APT-03 (moved from F-08); §3.2 Treatment journeys permissions; the five definition decisions in PRD #62. Hard boundaries: inv#2, inv#3, inv#4, inv#5, inv#6, inv#11, inv#14, inv#16, inv#19, inv#21, inv#22, inv#25. These are implementation preferences, not blockers: the 999 cap on planned sessions, the 30-day default of the start-date setting, the three new shared parts (inv#13 requires shared parts), and the edit route (decision 11, for the Product Owner). |
| **2. Current runtime owner(s)** | Journeys: none (no table, route or screen on `develop`). `appointment.journey_id`: built-but-unwired (a plain id, always empty, no foreign key; `STUB(F-10)`). The REQ-APT-007 rule: no owner; F-08 accepts any type without a journey (`test_a_follow_up_type_without_a_journey_is_accepted`). Appointment types: live in F-04, with no flags. Treatment categories and treatments: live in F-04, read by nobody for journeys. The patient panel: live in F-06, with a comment that treatments join it with F-10. The setting `migration.journey_gap_days`: declared, Later stage (F-22). The current application: reference only, not read (inv#8). |
| **3. Relevant historical evidence** | F-08 tech spec: AC-APT-03 deferred here, the lock order, the shared-lock pattern for holidays and leave, and "warn and list, move nothing" for clashes. F-06 Verify R1: lock the patient row before writes that depend on its open state. F-04: locked values cannot be renamed or deactivated (inv#19), which argues against locking follow-up and session types. D-35 / REQ-MIG-113: migrated journeys are formed by a linking rule, which explains §12's "link rule". |
| **4. Prior failure / superseded approach** | (a) The prototype refuses follow-ups and sessions by comparing the type's **name** with "Follow-up" and "Treatment session", and lets On hold journeys be picked: a renamed or migrated type silently escapes the rule. (b) The prototype stores `done` on the journey and increments it in the procedure screen: a second count that drifts from the records. (c) F-08 kept the journey link optional and accepted follow-ups without one, which this feature supersedes. |
| **5. Why this design does not repeat it** | The rule reads a master flag, so a renamed type keeps its rule and a migrated type gets it when the administrator ticks it. The picker and the server both refuse non-Active journeys. Progress is computed on read from the linked appointments by one function, so there is no stored counter to drift, and F-13 replaces the input in one place. F-08's optional link is replaced by `check_link` in the same transaction as the booking, under a shared row lock. |
| **6. Responsibility-boundary test** | There is no probabilistic component. Each user meaning has one authority: allowed moves and who may make them (`journeys.rules.MOVES`); whether an appointment needs and has a valid journey (`journeys.link.check_link`); progress, last and next visit (`journeys.rules.progress`); timeline order (`journeys.rules.merge_timeline`); the start-date bound (`journeys.rules.start_date_ok` with the setting); slots and booking (F-08, unchanged); access (`require` per route); visibility (`scoped`); change history (audit hook). The screens show and ask; they never recompute. |

**Responsibility classification**

| Responsibility | Class |
|---|---|
| Progress, last and next visit, cards, Treatments list, timeline | RECONSTRUCTION / MECHANICS |
| Starting a journey, choosing its treatment and plan, holding, closing with an outcome, reopening, writing notes, picking the journey for a booking | REASONING (the doctor's or receptionist's judgement) |
| Scoping, permissions (doctor-only close and reopen), the AC-APT-03 link rule, status moves, idempotency, stale copies, no deletion, note-text masking | HARD ENFORCEMENT |

**Displaced owners**

| Owner | Disposition |
|---|---|
| `appointment.journey_id` (plain id, `STUB(F-10)`) | REUSE / MODIFY: gains its foreign key and index; F-08 now writes it |
| F-08's "a follow-up type without a journey is accepted" behaviour | REPLACE: by the needs-journey flag; the test is renamed to the unflagged case |
| F-08's `book` and `reschedule` | REUSE / MODIFY: one call to `check_link`; slot, overbooking and arrival rules unchanged |
| `AppointmentType` master (no flags) | REUSE / MODIFY: two flag columns and fields |
| `patients/service._doctor_at`, `_text_condition` | REUSE: given public names, behaviour unchanged |
| The patient panel's "Treatments join this panel with F-10" comment | REPLACE: by the Journeys section |
| Prototype name-matched follow-up rule and stored `done` count | RETIRE |

**Historical mechanisms**

| Mechanism | Principle it protected | Protected now by | Disposition |
|---|---|---|---|
| Prototype rule "Follow-ups and sessions must be linked to a treatment" | No follow-up or session without a course of care | REQ-APT-007, AC-APT-03, `check_link` | REPLACE (flag-driven, server-enforced) |
| F-08's warn-and-list for holiday clashes | Staff, not the system, decide what happens to booked patients | PRD req. 12, the close answer's `scheduled` list | REUSE |
| D-35 linking rule for migrated history | Migrated sessions land in sensible journeys | REQ-MIG-113 (F-22) | DEFER: F-22 adds `link_rule` and the origin `migration` when it loads history; the evidence that promotes it is F-22's load design |

---

*Frozen revision: <commit SHA, filled in once the planning package that binds this spec is approved
by the one planning `dia-decision`>.*
