# SportMemo — Project Rules

> **This file is kept in sync with [`KODA.md`](KODA.md).** Both contain the same set of rules:
> `KODA.md` in Russian (for Koda CLI sessions), `AGENTS.md` in English (for external agents and
> contributors). When changing the rules, update **both** files.

## What this project is

SportMemo is a public archive of sports photographs. It starts with baseball in Russia: youth,
junior and veteran teams, and the personal paper archives of players, coaches and fans. Users
digitize their archives and publish them to a shared archive with attribution: who is in the photo,
team, event, year, source.

- Domain: sportmemo.ru
- Repository: github.com/Onoiro/sportmemo
- Owner: Andrey Bogatyrev (former professional baseball player, personal paper archive)

## Architectural rules (invariants)

Violating any of these is a defect, not a stylistic difference.

1. **Multi-sport schema, single-sport product.** The schema has `Sport`; the UI has no sport
   selector. It will appear when an advocate for another sport shows up.
2. **No baseball specifics in table structure.** Generic entities (Team/Event/Person); sport
   specifics go into `attributes` (JSONB). A pitcher's fielding position is free text in
   `TeamMembership.position`, not a dedicated baseball column.
3. **`Person` ≠ `User`.** A person in a photo is a public entity that needs no account. A user is a
   private account, optionally linked to a `Person` ("this is me").
4. **A photo original is never overwritten.** The processed version is a derivative stored in a
   separate field.
5. **Duplicates are merged, never deleted.** `merged_into` + `merge_into(target)`: move relations,
   mark the source. The operation is idempotent.
6. **Everything significant is logged.** `django-simple-history` on all meaningful models plus a
   moderator decision log (`ModerationAction`).
7. **Slug uniqueness is scoped to the sport** for `Team`/`Event`. For `Person` it is global, with a
   numeric suffix on collision.
8. **Minors' last names are not published.** Controlled by `Person.name_visibility`; public context
   uses `Person.public_name`, never `display_name`.
9. **Soft delete, not physical deletion.** An object with `deleted_at` disappears from public
   queries but keeps its relations and history.
10. **A team is created by a user in `draft` status** and published only by a moderator.

## Stack

Python 3.12, Django 5.2 LTS, Django templates + Bootstrap 5 + htmx + Alpine.js, PostgreSQL 17,
S3-compatible storage via `django-storages` (MinIO in development, Russian S3 in production),
`django-imagekit` (thumbnails), `django-simple-history` (audit),
`django-allauth` (email + password with mandatory email confirmation), Celery + Redis, `uv`
(packages), `ruff` (linter), `pytest` + `pytest-django` + `factory_boy` (tests), Docker Compose +
Nginx (infrastructure).

The public UI is server-rendered (Django templates) for SEO. No SPA and no API until there is more
than one client.

## Structure

Apps live in the `apps/` package (`INSTALLED_APPS` lists `apps.catalog` etc.) so the repository root
stays tidy.

| App | Contents |
|---|---|
| `apps/core` | abstract models (`TimeStampedModel`, `SlugModel`, `StatusModel`, `SoftDeleteModel`, `MergeableModel`), `Sport`, admin mixins (`ModerationActionsMixin`, `MergeActionsMixin`, `BaseHistoryAdmin`), `/healthz/`, the `seed_demo` command, public query helpers (`shortcuts.py`), public views (home page, years, `robots.txt`), the `uslug` URL converter (`converters.py`), the pagination tag, `core/urls.py`, shared form helpers (`forms.py`: `BootstrapFormMixin`), SEO meta tags (`seo.py`), sitemap (`sitemaps.py`), Schema.org markup (`schema.py`) |
| `apps/accounts` | custom `User` (email as `USERNAME_FIELD`), consents, roles, link to `Person` |
| `apps/catalog` | `Team`, `TeamMembership` (with `years_label`), `Person`, `PersonName`, `Event`, `EventTeam`, `Event.date_label`, `person_rules.py` (person card rights and gaps), `person_forms.py`, `person_names.py` (name variants), `person_teams.py` (teams and roles), `roster.py` (roster filter by year), `forms.py` (`TeamForm`), `emails.py` (moderator notification), list views and team, event and person detail pages, team create and edit views |
| `apps/photos` | `Source`, `Photo`, `PhotoPerson`, EXIF parsing (`exif.py`), pure processing functions (`processing.py`), the pipeline (`services.py`), similar photo search by hash (`similar.py`), people on photos (`people.py`), the Celery task (`tasks.py`), public views (`photo_detail`, the `grid` fragment), `photos/urls.py` |
| `apps/search` | search: the `pg_trgm` extension, search text and query building (`indexing.py`), results and suggestions (`services.py`), the results page (`views.py`, `urls.py`), signals, the `search_reindex` command; it has no models of its own — the index fields live in `catalog` and `photos` |
| `apps/comments` | `Comment` (generic FK, replies, statuses), `CommentSettings` (premoderation), target allow-list (`targets.py`), form, add view, visible query (`services.py`) |
| `apps/moderation` | `Report`, `ModerationAction` (moderator decision log), `PersonClaim` ("this is me" claim), `services.py` (status rule for new objects, decision rights, decisions on objects, reports and claims, `log_action()`), `queue.py` (draft queue rule), `reports.py` (open report rule, scope, cards), `people.py` (people draft queue), `claims.py` (claim rules and queue), `users.py` (rules and data of the moderator account page), report form and page, queue and report handling, claim queue, account page |

## Development conventions

- **Packages are managed with `uv` only.** `uv sync`, `uv run`, `uv lock` after dependency changes.
  Do not add poetry/pip requirements.
- **The project version lives in `pyproject.toml`** (`[project] version`). After changing it, run
  `uv lock` (the project version is recorded in `uv.lock`).
- **Semver.** Before committing, apply the `semver-checker` skill
  (`.agents/skills/semver-checker/SKILL.md`): determine the bump type from `git diff`, update the
  version, add a `Bump version: X → Y (type)` line to the commit message.
  Rules: minor — new features and schema migrations; patch — fixes, UX, translations;
  none — docs, tests, CI.
- **Linter is `ruff`** (`make lint`). Configuration lives in `pyproject.toml`; migrations are
  excluded. `make lint` runs both the linter and the format check (`ruff format --check`).
- **Line length:** 88 characters for code, 79 for comments and docstrings. This follows Django's
  style (88, same as black) while keeping PEP 8 limits for documentation. Enforced by the `E501`
  and `W505` rules; do not bypass them. Run `make format` to reformat.
- **Run `make lint` and `make test` before every commit.** This is mandatory for any change,
  including Makefile and config files.
- **Tests use `pytest`** (`make test`), live in `tests/`, factories in `tests/factories.py`.
  `make test` runs in parallel (`pytest-xdist`) and reuses the test database; after new
  migrations run `make test-fresh`, or the schema stays old. Do not start two full runs at
  the same time: xdist creates databases `test_sportmemo_gw0…gwN`, and the sessions fight
  over them. Test settings live in `tests/settings.py` (fast password hasher); production
  settings stay in `config/settings.py`.
- **A test does not share state with the repository root.** xdist spreads tests over
  workers, and a shared path (`media/`, `backups/`) causes a race: one worker removes
  the directory while another reads it. That broke `test_dry_run_prints_plan…` in CI:
  three backup tests shared `media/`, and a clean clone has no such directory, so the
  race only appeared there. A test passes its directory as a parameter
  (`BACKUP_MEDIA_DIR`) instead of using the project one.
- **Migrations:** `make migrations` / `make migrate`. Tests run against PostgreSQL (CI) or SQLite,
  with local file storage instead of MinIO.
- **Settings come from the environment only** (`django-environ`); defaults must work for dev.
  Never commit secrets.
- **Comments** are rare and explain "why", not "what". Code and identifiers are in English; UI
  strings go through i18n.
- **Localization:** UI strings use `gettext`, catalogs live in `locale/` (ru, en).
  `make i18n` extracts and compiles them.

## Language

The project owner is a Russian speaker. Documentation, discussion and agent replies are **in
Russian**. Code identifiers, file names and technical terms follow common English usage.

**Commit messages are written in simple English.** Rule: write so that a person who is not a native
English speaker can understand it.

- Short sentences. One idea per sentence.
- Simple, common words. No idioms, no slang, no word play.
- The subject line is at most 72 characters and uses the imperative: `add`, `fix`, `remove`.
- The commit body explains **why**, not **what**: the reason matters more than the list of changes.
- The version line follows the semver-checker skill: `Bump version: 0.1.0 → 0.2.0 (minor)`.

Good subject: `feat: add photo model and admin page`.
Bad subject: `feat: flesh out the photo bits` — it is not clear what was done.

## Workflow

1. A task comes from `.koda/backlog.md` → branch `feature/<short-name>` → commits →
   `make lint && make test` → squash-merge into `master` → delete the branch.
   Pull requests and GitHub issues are not used: one person runs the project, and the backlog
   and the plans live in the repository, versioned together with the code. Issues make sense
   once a second contributor appears.
2. Stage plans live in `.koda/plans/`. Plan steps are marked `[ ]` → `[x]` as they are completed.
3. Significant work starts with a plan approved by the owner.

Small changes — documentation, texts, comments, config files — may be committed straight
to `master`, without a branch. A branch is needed when code or the data schema changes.

After a squash-merge, `git branch -d` will refuse to delete the branch: git does not treat
such a branch as merged. Check `git diff --stat <branch> master` first (empty means the trees
match), then delete with `git branch -D`.

## Roadmap

| Stage | Content | Status |
|---|---|---|
| 1 | Foundation: data schema, admin, tests, CI | complete |
| 2 | Public archive: layout, pages, galleries, search, comments, sign-up UI | complete |
| 3 | Photo processing: user upload, frame correction, server pipeline, Celery, perceptual hash, duplicate merge | complete (0.23.0) |
| 4 | Moderation in the public UI and trusted authors: moderator scope by sport, draft queue, reports | complete (0.28.0) |
| 5 | Mobile PWA, legal layer, deployment, backups, monitoring | in progress (master plan [`plans/mobile-legal-deploy.md`](.koda/plans/mobile-legal-deploy.md)) |
| 6 | Community contributions: filling empty fields, people on photos, corrections, "help identify" | in progress (master plan [`plans/community-contribution.md`](.koda/plans/community-contribution.md)) |

Details in `.koda/plans/foundation-and-data-model.md` (stage 1),
`.koda/plans/public-archive.md` (stage 2 master plan),
`.koda/plans/photo-processing.md` (stage 3 master plan),
`.koda/plans/moderation-ui.md` (stage 4 master plan),
`.koda/plans/mobile-legal-deploy.md` (stage 5 master plan),
`.koda/plans/community-contribution.md` (stage 6 master plan) and `.koda/backlog.md`.

**Stage 2 is split into 16 sub-stages**, one session each (sub-stage 2.8 is split in two parts:
2.8a — sign-up, login and password; 2.8b — user profile and menu). A sub-stage plan is created
as a separate file when work on it starts (`plans/public-archive-2.N-<name>.md`). The order and
the list of sub-stages are in the master plan. Sub-stages 2.1 (demo data), 2.2 (public UI
skeleton), 2.3 (public queries and lists), 2.4 (gallery component), 2.5 (team and event pages),
2.6 (person and photo pages), 2.7 (team roster filter by year), 2.8a (sign-up, login and
password), 2.8b (user profile and menu), 2.9 (user-created team), 2.10 (meta tags and
Open Graph), 2.11 (sitemap, robots and Schema.org), 2.12 (search: infrastructure),
2.13 (search: interface), 2.14 (comments and reports in the UI) and 2.15 (catalog filters)
are complete. Stage 2 (public archive) is closed.

**Stage 3 is split into six sub-stages** plus a deferred batch upload. The master plan is
[`plans/photo-processing.md`](.koda/plans/photo-processing.md); it also records the decisions
agreed before work started. Order: 3.1 processing foundation → 3.2 photo upload → 3.3 Celery
pipeline → 3.4 in-browser crop → 3.5 perceptual hash → 3.6 duplicate merge. A sub-stage plan
is created as a separate file when work on it starts
(`plans/photo-processing-3.N-<name>.md`). Sub-stages 3.1–3.6 are complete and stage 3 is
closed; 3.7 (batch upload) is deferred and taken by a separate decision.

**Stage 4 (moderation in the public UI and trusted authors) is complete.** The master plan
is [`plans/moderation-ui.md`](.koda/plans/moderation-ui.md); the decisions were agreed with
the owner on 2026-10-31. The moderators are baseball veterans and many of them have only a
phone, so routine decisions happen in the public site and the admin stays the superuser's
place for hard cases. Sub-stages 4.0 (numbering shift), 4.1 (moderator scope by sport),
4.2 (status rule and post-moderation for trusted authors), 4.3 (decision service, one place
for the log), 4.4 and 4.5 (draft queue) and 4.6 (report handling) are done.
A sub-stage plan is created as a separate file when work on it
starts (`plans/moderation-ui-4.N-<name>.md`).

**Stage 5 (mobile PWA, legal layer, operations) is in progress.** The master plan is
[`plans/mobile-legal-deploy.md`](.koda/plans/mobile-legal-deploy.md); the decisions were
agreed with the owner on 2026-11-02. The stage moved from number 4 to number 5 by the
owner's decision on 2026-10-31. **The order of sub-stages is a condition, not a
convenience:** PWA cannot be tested without HTTPS, backups cannot wait until after the
first real data, and the staging server is needed before production so that the deploy is
rehearsed on a machine that does not matter. Order: 5.0 docs → 5.1 mail and domain →
5.2 storage → 5.3 staging → 5.4 backups → 5.5 legal pages → 5.6 account deletion →
5.7 production, then improvements 5.8–5.12. State on 2027-01-02: 5.0–5.6 are closed,
5.7 is ready in code (branch `feature/prod-deploy`), the owner's actions and the first
deploy are still ahead. A sub-stage plan is created as a separate file
when work on it starts (`plans/mobile-legal-deploy-5.N-<name>.md`). Gates: after 5.3 —
check if the staging server and the current VPS are good enough; after 5.4 — check that a
restore works; before 5.5 — the data-protection notice is filed and sign-up is closed on
production; after 5.7 — the neighbouring projects are alive.

**Stage 6 (community contributions) started on 2026-12-03 and runs before production.**
The master plan is [`plans/community-contribution.md`](.koda/plans/community-contribution.md).
The principle is asymmetry: **any signed-in user can fill an empty field of a published photo
right away; changing a filled field stays with the author, a moderator or a trusted author.**
There are no edit suggestions (`EditSuggestion`) at the start: nobody would approve them,
and the queue would bring moderators back. A new person created by a regular user is saved
as `draft` with `first_name_only`, so a minor's last name is not published without a
moderator's decision. Sub-stages 6.1–6.4 do not change the schema, are tested on the
staging server and should reach production from day one; 6.5–6.8 follow the first real
data. A sub-stage plan is created as a separate file when work on it starts
(`plans/community-contribution-6.N-<name>.md`). Former sub-stage 3.11 ("Do you know who
this is?") moved into 6.2–6.3.

**Stage 3 decisions that must not be broken:**

- **Photo rights — "simplified UGC".** There are no declared-rights fields and no licence
  choice: responsibility for content moves into the Terms of Service, and the upload button
  is followed by a note about the service rules. The moderator checks relevance and
  readability of the shot only, not rights: a thin caption is not a reason to reject.
  `rights_confirmed` no longer takes part in the visibility
  condition — it is a historical flag for the admin. Rights-holder claims and "this is me"
  reports go through the existing report flow (`COPYRIGHT` and `PRIVACY`).
- **The original is untouchable.** A crop is `crop_data` (versioned JSON), not a new file.
  Public versions (`thumbnail`, `preview`) are built from `display`, not from `original`.
  The original never appears in public markup or in `og:image`.
- **Processing order:** `exif_transpose` → user rotation (0/90/180/270 only) → crop →
  `display` preparation. Breaking the order shifts the frame on phone photos.
- **A merged photo returns 301 to the canonical one** if the canonical is public, otherwise
  404. Merge chains are forbidden: the merge target is always canonical
  (`merged_into__isnull=True`), resolved by `get_canonical()`; a broken chain gives 404
  and never hangs.
- **A merge moves relations, not the image.** `PhotoPerson` (one by one, or the
  `UniqueConstraint` breaks a bulk `update()`), comments, reports, views and
  `Person.avatar` move; empty `source`/`year`/`team`/`event`/`taken_date` of the canonical
  are filled in. `Report` moves, `ModerationAction` does not: a report is an open case
  about a photo, while the log is a decision already made about an object. Derived fields
  (`display`, `phash`, sizes, `crop_data`, `exif`) never move: they describe their own
  original, and a canonical without `display` is fixed by the moderator with "Process
  again".
- **EXIF is stored by allow-list**, GPS is never stored. `Artist` and `Copyright` stay as
  hints for the moderator. A year from `DateTimeOriginal` only pre-fills the form, it is not
  written to the database.
- **`Photo.uploaded_by` is `SET_NULL`:** the archive matters more than the account, photos
  stay anonymous. Account deletion is anonymisation, not `DELETE`.

## Deliberately deferred

Not doing until needed: API (DRF/django-ninja), SPA, k8s, microservices, multi-sport UI, a "sport
constructor". Legal pages and SMTP are stage 5.

## Current state

- Version: 0.68.2; 3382 tests; branch `master`; tests
  pass on 3.12 and 3.13 (`make test`); linter clean (`make lint`).
  Portrait crop (plan
  [`plans/person-avatar-crop.md`](.koda/plans/person-avatar-crop.md)):
  `Person.avatar_crop` (a square in the `display` coordinates of the main
  photo) and the derived `Person.avatar_preview` (600×600 JPEG in the public
  storage); the service `apps/catalog/avatars.py` (`build_avatar_preview`,
  `save_avatar_crop`, `reset_avatar_crop`, `set_avatar_photo`,
  `refresh_avatars_for_photo`); the page `/people/<slug>/avatar/` with
  Cropper.js (`aspectRatio: 1`, source is `display`, the original is never
  served) and the "Change main photo" button on the person page; the main
  photo fallback lives in `apps/catalog/person_hero.py` (visible `avatar` →
  first visible photo with a single mark → first visible photo); the preview
  is shown on the person page, in the `/people/` list card
  (`card_images()` in one batch) and in `og:image`; `Photo.merge_into` resets
  the crop and rebuilds previews, `Person.merge_into` moves the crop with
  `avatar`, `process_photo` refreshes previews, and `manage.py people_avatars`
  rebuilds them.
  Main photo choice (plan
  [`plans/person-avatar-choose-photo.md`](.koda/plans/person-avatar-choose-photo.md))
  is done: above the cropper on the crop page there is a thumbnail strip of
  the person's visible photos (`photo_options`, `thumbnail`), the current main
  photo is marked, and choosing another is a POST to `catalog:person_avatar_set`
  with `next` back to the crop page; the cropper shows the new photo at once.
  The home scoreboard shows four counters (teams, photos, people, years), and
  its labels are pluralized by number via `ngettext` in `archive_stats()`;
  "в архиве" is dropped from the years label. Plan
  [`plans/scoreboard-people-plurals.md`](.koda/plans/scoreboard-people-plurals.md)
  is done.
  Sub-stage 6.12 (plan
  [`plans/community-contribution-6.12-people-filters.md`](.koda/plans/community-contribution-6.12-people-filters.md))
  is closed: the `/people/` list has filters by team, event and year and sorting
  by the number of visible photos; the selection rule lives in `person_list.py`,
  option lookups and `person_filters()` live in `filters.py`. The choice is
  single, as for teams and events. Next is 6.13 (multiple choice in list
  filters, deferred) or a sub-stage by the owner's decision.
  Sub-stage P6-17 (plan
  [`plans/people-list-search-sort.md`](.koda/plans/people-list-search-sort.md))
  is closed in 0.68.0: `public_name` with `first_name_only` is "Alexey S."
  (first name and the first letter of the last name), a person has `initials`
  and `avatar_tone`, the middle name and last name stay out of the search index
  with `first_name_only`, the list sorting is one select with seven options, the
  card shows the number of visible photos, the list search is `?q=` through
  `search_vector` (`build_search_query()`), `q` gives `noindex, follow` without
  `canonical`, the mobile filter bar hides team, event and year in a `<details>`
  "Filters (N)", initials replace an empty square, and a person page with no
  photos asks the reader to upload one.
  Sub-stage 6.11 (plan
  [`plans/community-contribution-6.11-people-list.md`](.koda/plans/community-contribution-6.11-people-list.md))
  was closed earlier: the public `/people/` list sorted by the public name with
  24 per page, creating a person without a photo at `/people/new/` (the same form,
  policy and service as on a photo), entries in the navbar, footer, home page tile
  and `StaticSitemap`, and the daily limit of 20 for ordinary accounts.
  The person card rework is closed (plan
  [`plans/person-card-unified.md`](.koda/plans/person-card-unified.md)):
  step 1 (0.55.0) merged "Career" from memberships and photo facts without
  duplicates; step 2 (0.56.3) made one edit page with one Save button instead
  of `/edit/` and `/contribute/`, one field for name variants and the card
  owner (`is_person_owner`); step 3 (0.57.0, plan
  [`plans/person-card-unified-3-claim.md`](.koda/plans/person-card-unified-3-claim.md))
  added the "This is me" claim (P2-7b): the button on the person page, claim
  states, the owner label, the `/moderation/claims/` queue, the service
  decision with a log entry and a letter, closing claims on anonymization,
  moving them on merge and a digest section; step 4 (0.58.0, plan
  [`plans/person-card-unified-4-claim-verification.md`](.koda/plans/person-card-unified-4-claim-verification.md))
  added claim verification: the applicant message (required in the form),
  the confirmation page `GET/POST /people/<slug>/claim/` behind a link button,
  applicant data and message on the queue card, the moderator account page
  `/moderation/users/<pk>/` and links to it in queues, on public pages
  (moderator only) and in the admin; step 5 (0.59.0, plan
  [`plans/person-card-unified-5-claim-draft.md`](.koda/plans/person-card-unified-5-claim-draft.md))
  allowed the "This is me" claim on a draft card: approval publishes the draft through
  `publish_object()` in the same transaction, the queue shows a draft note and the
  confirmation page shows a notice. The
  `feature/person-card-polish` branch is merged into `master` (0.54.3) but
  is not deployed until the single form is ready. In 0.55.0 (step 1 of the
  person card rework) the person page has one "Career" block: confirmed
  memberships and photo facts without duplicates. Photo years are merged into
  ranges or lists, and a photo outside a membership range is shown separately.
  The header shows unique positions from memberships, and "What is missing"
  does not ask for teams when a photo already has a team. The "From archive
  photos" block is removed from the biography. Version 0.54.1 brings the
  home stage to the sepia theme as well: an old photo of a view from the stands
  lies behind the hero, the search, the scoreboard and the tiles, the same way
  the stadium photo does in baseball. The stage mechanics are now shared by both
  themes, and the collage of separate photos is gone — the owner rejected it as
  a separate block. Version 0.53.0 (sub-stage
  5.13) gives a moderator one letter a day with a summary: new in the last 24
  hours, waiting longer than a day, and open reports. Instant letters about new
  teams, events and resubmitted photos are off — there is one queue, and a
  letter per object only duplicated it; letters about reports stay instant.
  The selection comes from the same functions as the pages, so the letter and
  the queue cannot diverge; the schedule is a `moderation_digest` systemd timer
  at 06:00 UTC. Version 0.52.0 pages
  every gallery: 24 photos per page and `{% pagination %}`, the page number
  lives in the address, and the htmx "show more" and the `photos:grid` fragment
  are gone. The empty cell after the 24th photo was a layout defect: the button
  container sat inside the grid and took a cell. The "You have viewed recently"
  block moved below the feed. The lightbox got working gestures: zoom to the
  cursor point, panning up to the image edges, pinch around the midpoint between
  fingers, and the native image drag is disabled — it broke panning after a few
  pixels. Version 0.51.0 makes
  a photo readable: the public `display` version grew to 2048 px (the working
  copy in the pipeline is 2500 px, so nothing is upscaled), and the photo page
  has a lightbox on a native `<dialog>`: wheel, pinch, drag, double click and
  keys; without JavaScript the link opens the 2048 px file. There is no
  separate `large` spec on purpose: at 2048 px it equalled `display` and cost
  a second file per photo. Two ways to find a photo were added: the home page
  now pages by the same portion as other galleries (`PHOTO_PAGE_SIZE`), and
  a "You have viewed recently" block is built by the browser from
  `localStorage` (12 last public photos; the server keeps no history).
  Version 0.49.1 (sub-stage
  6.8) brings the texts in line with behaviour: `/rules/` explains that the
  archive grows through community contribution and that a thin caption is
  normal, and the two feedback links have different addressees: "Fix the
  details" goes to the author, "Report a violation" goes to moderators. The
  Terms gained a clause about contribution to captions, the reject form gained
  the hint "a thin caption is not a reason to reject", and the old "Report an
  error" and "is the caption filled" wording is gone. Version 0.49.0 (sub-stage
  6.7) makes community contribution visible and adds a guard for ordinary
  accounts: the photo page shows a "Caption added by" block (who added fields
  and marked people, except the author, without an email), and an ordinary
  account can add 30 fields and 20 people per rolling 24 hours on someone
  else's photos. The photo author, a trusted author and a moderator have no
  limit. The rule lives in `apps/photos/contributions.py` and counts history
  and `PhotoPerson` rows, with no new table; the public user label is built by
  `user_label()` in `apps/core/authors.py`.
  Version 0.48.0 (sub-stage
  6.6) closes two gaps in feedback: the author of a photo, team or event learns
  about a new comment, and the reporter of a correction learns that an edit
  closed it.
  A background task queues the letter after the transaction commits, and a mail
  or broker error does not break the action; the commenter label in the letter
  and on the page is built by `Comment.author_label` and never prints an email.
  The rules live in `apps/comments/emails.py` and `apps/comments/tasks.py`, the
  shared points are `apps/core/authors.py` and `apps/core/emails.py`.
  Version 0.47.0 (sub-stage 6.5)
  sends a data correction to the author: "Add details" and "Report a violation"
  are now two links, the author gets an email and fixes the data in the familiar
  form, and a moderator sees the note after seven days if the author did not
  answer. The rules live in `apps/moderation/reports.py`; escalation starts on
  opening `/moderation/reports/` and from the `reports_escalate` command.
  Version 0.46.0 (sub-stage 6.4)
  puts the photo actions on the photo page: "Edit" for the author and a moderator of
  the sport area, "Send for review" for a rejected processed photo, "Share" for
  a public photo, and "Use as caption" under a published comment. Version 0.45.0
  adds the "About" page with a request to support the project, and 0.45.1 translates
  it to English. Version 0.44.1 adds a note under
  the people list: a moderator publishes a person draft, and a moderator does not
  publish their own draft — another moderator checks it. Version 0.44.0 (sub-stage 6.3)
  shows what an incomplete photo is missing, puts a "Help identify" badge on gallery
  cards, and adds `/photos/identify/` with published incomplete photos and a team
  filter. Version 0.43.0 makes the birth
  year in the new-person form decide the name visibility: a provably adult contributor
  opens the surname at once, everyone else stays "first name only", and the status is
  a draft. Version 0.29.1 fixed
  `collectstatic` (the `sourceMappingURL` lines of the vendor Bootstrap files are gone),
  and 0.29.2 removed the word "archive" from the cabinet: the tabs now read "Published"
  and "Not published". In 0.30.0 the author states where the photo comes from
  (sub-stage 3.8), in 0.31.0 tags people on the photo (sub-stage 3.9), and in 0.32.0
  a moderator publishes them from the queue (sub-stage 3.10). Version 0.33.0
  (sub-stage 5.1) sets mail up on the real domain, and a report author now gets
  a letter with the decision text. Version 0.34.0 (sub-stage 5.2) splits storage into
  private originals and public derivatives, moves the cache to Redis, and switches
  the preview strategy to `Optimistic`. Version 0.34.1 (sub-stage 5.3) adds the stage
  setup: `docker-compose.stage.yml`, an nginx reference with basic auth,
  `make stage-deploy`, closed signup and noindex. Versions 0.34.6–0.34.8 (2026-11-22)
  close sub-stage 5.3: a browser test on a phone found six defects, and
  [`plans/stage-fixes.md`](.koda/plans/stage-fixes.md) fixes them — `gzip_static`
  and explicit `http2` in nginx (static files 232 KB → 31 KB), one password reset
  link, the demo moderator gets all sports, and the disk is freed to 3.0 GB.
  The 5.3 gate is passed.
- Stage 1 (foundation and data model) is complete. Stage 2 (public archive) is complete:
  sub-stages 2.1–2.15 are done. Stage 3 (photo processing) is complete: sub-stages 3.1–3.6
  are done, 3.7 (batch upload) is deferred. Sub-stage 3.1 (processing foundation) — EXIF by
  allow-list, orientation, rotation, crop, `display`, perceptual hash, backfill; previews
  come from `display`; `rights_confirmed` is out of the visibility rule. Sub-stage 3.2
  (user photo upload) — the `/photos/upload/` form, the `/photos/mine/` cabinet with seven
  badges, the `/rules/` page, the EXIF year hint. Sub-stage 3.3 (Celery pipeline and
  two-step upload) — step 1 saves the file, step 2 `/photos/<pk>/edit/` holds the photo
  details and the edit page (author and moderator), `process_photo_task` retries only on
  `StorageUnavailable`, `enqueue_photo_processing` is the only place that queues the task,
  the admin action "Process again", and EXIF is read on the server. Sub-stage 3.4 (frame
  correction in the browser) — Cropper.js on step 1, `crop_data` in the "as a person sees
  it" system scaled to the working copy, and the crop frame in the admin. Sub-stage 3.5
  (perceptual hash and similar photo search) — the hash is 256 bits, the "Similar photos"
  page in the admin lists candidates with a distance, the thresholds are 32/48, and old
  hashes are recomputed with `photos_backfill --rehash`. Sub-stage 3.6 (duplicate merge) —
  `Photo` inherits `MergeableModel`, `duplicate_of` became `merged_into` through two
  migrations, a merge moves relations and views, an old link returns 301 to the canonical
  photo, and the "Merge into this photo" button sits in the candidate row. Sub-stage 3.8
  (simplified source) — `source_origin` and `source_note` on a photo, the display rule
  `source_display()`, the `recent_source()` hint from the author's latest photo, the fields
  in the admin and their transfer on merge; `Source` is never created from typed text.
  Sub-stage 3.9 (people on a photo) — the block on the edit page: person search with
  context, `Person` creation with a duplicate check and a name variant in `PersonName`,
  and tag removal; the rules live in `apps/photos/people.py`. Sub-stage 3.10 (draft queue
  for people) — the separate page `/moderation/people/` with its rules in
  `apps/moderation/people.py`, plus the "Publish and people on the photo" checkbox on the
  photo card in the draft queue.
- Stage 4 is complete: sub-stages 4.0–4.6 are done, master plan
  [`plans/moderation-ui.md`](.koda/plans/moderation-ui.md). Decisions are made by
  `apps/moderation/services.py`: five functions change the object state, three change the
  report state; the right is checked through `can_moderate(obj)` and the log is written
  through `log_action()`, so the admin and the public interface must go through the service.
  The draft queue lives at `/moderation/queue/` with its rules in
  `apps/moderation/queue.py`; report handling lives at `/moderation/reports/` with its rules
  in `apps/moderation/reports.py`. Known leftovers that move into stage 5: the account
  deletion policy (P5-12) and the S3 storage decision (R-1, Russian S3 chosen) — P5-13.
  Re-cropping an uploaded photo (P3-18) stays a stage 3 task.
- Stage 5 is in progress: sub-stages 5.0 (master plan and documentation), 5.1
  (mail and domain), 5.2 (storage), 5.3 (staging) and 5.4 (backups and alert) are closed,
  the next one is 5.5 (legal layer).
  The master plan
  [`plans/mobile-legal-deploy.md`](.koda/plans/mobile-legal-deploy.md) records the owner's
  decisions of 2026-11-02: mail is VK WorkSpace for receiving and Yandex Cloud Postbox for
  sending, `From: info@sportmemo.ru`, production stays on the current VPS (port 8005),
  staging is a second VPS in the Netherlands with synthetic data only, S3 is Yandex Object
  Storage, watermarks and the download log (P5-4) are cancelled, and legal texts are
  Russian only. Sub-stage 5.1: mail leaves from `SportMemo <info@sportmemo.ru>` through
  Postbox, incoming mail arrives in VK WorkSpace, a report author gets a letter with the
  decision text, `manage.py mail_check` checks mail with one command, and report decisions
  in the admin go through the service. Sub-stage 5.2: `STORAGES` got the `originals` alias
  (a private bucket with a one-hour signed link), `Photo.original` and `Photo.processed`
  moved there, while `display` and the previews stayed in the public `default`;
  `MINIO_*` variables were renamed to `S3_*`, `CACHES` uses Redis when `DEBUG=False`,
  the preview strategy is `Optimistic`, and `manage.py photos_previews` rebuilds
  lost previews. Sub-stage 5.3: the stage is up and checked, a browser test on a phone
  found six defects, and [`plans/stage-fixes.md`](.koda/plans/stage-fixes.md) fixed them
  in 0.34.6–0.34.8. Sub-stage 5.4 (0.34.10): `scripts/backup.sh` runs `pg_dump -Fc`
  in the `db` container, checks the dump with `pg_restore --list`, copies it and the
  media to a Cloud.ru bucket (`rclone copy`), rotates dumps by local count and by
  `--min-age` in the bucket, and sends a Telegram alert on any failure. The restore is
  checked by `scripts/restore-check.sh`: a dump from the bucket goes into a temporary
  `<name>_restore_check` database and row counts are compared with the live one; the
  disaster checklist is [`scripts/restore.md`](scripts/restore.md). A systemd timer runs
  the backup at 03:30 with `Persistent=true`. **The 5.4 gate passed on 2026-11-24:**
  a dump was downloaded from the bucket, restored into `<name>_restore_check`, and row
  counts matched (42 photos, 5 teams, 30 people, 53 migrations); media is 168 objects;
  the alert arrived. The gate found two defects: `pg_restore` without `-U` picked the
  `root` role, and `TELEGRAM_PROXY` on staging broke delivery (tinyproxy allows the
  production IP only). Details are in
  [`plans/mobile-legal-deploy-5.4-backups.md`](.koda/plans/mobile-legal-deploy-5.4-backups.md).
  Sub-stage 5.5 (0.35.0) is closed: `/privacy/`, `/terms/` and `/data-deletion/`
  show the operator details from the environment, the three signup consents link
  to the texts, and every document version is stored at signup and shown in the
  profile. While `LEGAL_DRAFT=True` the pages carry a draft banner and are hidden
  from search, and the `accounts.E001` check stops signup from opening. Sub-stage
  5.6 (account deletion) is closed: `/accounts/delete/` with password and checkbox
  confirmation, `anonymize_user()` as the only place that erases data, a letter to
  the old address queued as a background task, `User.__str__` for an anonymised
  account returns "Удалённый пользователь" (P5-19), and the admin forbids physical
  deletion in favour of the "Анонимизировать аккаунт" action.
- Sub-stage 5.7 (production) is ready in code; branch `feature/prod-deploy`, plan
  [`plans/mobile-legal-deploy-5.7-prod.md`](.koda/plans/mobile-legal-deploy-5.7-prod.md).
  It adds:
  `docker-compose.prod.yml` with `gunicorn -w 2 --max-requests 500`, memory limits
  and its own PostgreSQL without published ports, `CELERY_WORKER_CONCURRENCY` read
  from env, the production nginx reference with HSTS `max-age=86400` and `www` → 301,
  `scripts/deploy-prod.sh` with `check --deploy` and a `staticfiles.json` check,
  `Makefile` targets (`deploy`, `prod-*`), `collectstatic` in `Dockerfile` (P5-14),
  `tests/test_prod_config.py`, the "Прод" section in README and the checklist
  [`scripts/deploy.md`](scripts/deploy.md). Next are the owner's actions: DNS, Yandex
  Object Storage buckets, `.env`, swap, certificate, first deploy, backups and timers.
  The "after 5.7" gate is not passed yet; the site stays closed (stage A) until the
  lawyer approves the texts and the data-protection notice is filed.
- Stage 6 (0.40.0, 2026-12-03) is approved and starts before production: the
  master plan is [`plans/community-contribution.md`](.koda/plans/community-contribution.md),
  sub-stages 6.0–6.8. The core is 6.1 "Add details" (any signed-in user fills
  empty fields of a published photo) and 6.2 "People on photos" (a new person is
  saved as `draft` with `first_name_only`). Sub-stages 6.1–6.4 do not change the
  schema, are tested on the staging server and go before 5.7; 6.5–6.8 follow the
  first real data. Former sub-stage 3.11 moved into 6.2–6.3. Sub-stage 6.1
  (0.41.0) is closed: `/photos/<pk>/contribute/` shows and accepts only empty
  fields, and a filled field is not overwritten even by a forged POST; the
  "what is empty" rule is in `apps/photos/completeness.py`, the right is
  `can_contribute_photo()`, and the "Add details" link sits on an incomplete
  published photo. Sub-stage 6.2 (0.42.0) is closed: the same page shows a
  "People on photos" block, any signed-in user adds an existing person to
  someone else's published photo, and a new person from an ordinary contributor
  is saved as `draft` with `first_name_only`; the policy is decided by
  `person_creation_policy()`, removal is a separate right `can_remove_person()`.
  Version 0.42.1 shows the surname on the queue card on a separate line and
  offers a visibility select on publish: a new person from a contributor comes
  as "first name only", and only a moderator can open the surname.
  The staging check is step 11 of the sub-stage plan, after the merge into
  `master`. Sub-stage 6.3 (0.44.0) is closed: the public photo page has a
  "What is missing" block (including "People on the photo"), gallery cards carry
  a "Help identify" badge, and `/photos/identify/` collects incomplete photos with
  a team filter; the incompleteness rule lives in `completeness.py`, and the
  `has_people` annotation comes from `with_people_flag()`. Sub-stage 6.4 (0.46.0)
  is closed: actions on the photo page. Sub-stage 6.5 (0.47.0) is closed: a data
  correction goes to the author, not to a moderator; after seven days it escalates
  when `/moderation/reports/` is opened and from the `reports_escalate` command;
  editing or completing an object closes the correction. Sub-stage 6.6 (0.48.0)
  is closed: the target author gets a letter about a new comment, and the
  reporter of a correction gets one when an edit closes it. Sub-stage 6.7
  (0.49.0) is closed: a "Caption added by" block on the photo page and daily
  contribution limits for ordinary accounts. Sub-stage 6.8 (0.49.1) is closed:
  the rules and moderation texts caught up with behaviour — `/rules/` explains
  community contribution and the two feedback links, a thin caption is named
  normal, and the Terms gained a clause about contribution. Stage 6 is closed.
- Sub-stage 6.10 (0.54.0) is closed: a person card is edited and extended in the
  interface, not only in the admin. One page `/people/<slug>/edit/` serves a
  contributor, the owner, the author, a moderator and a trusted user with one
  POST and one "Save" button; `/people/<slug>/contribute/` redirects to it and
  keeps the query. The owner (`is_person_owner`) and a trusted user on a
  published person get full editing; only a moderator changes visibility. The
  page holds teams and roles (`TeamMembership` formset with deduplication,
  positions and a limit), one field for other names (limit 10) and the bio. The
  main photo is set by the author, a moderator or a trusted user from a marked
  photo; the role and position of a mark are edited by those allowed to.
  `display_name` is recalculated when a name changes, and `Person` is in the
  comment and report targets. Details are in
  [`plans/community-contribution-6.10-person-details.md`](.koda/plans/community-contribution-6.10-person-details.md).
- Teams from photos and biography (0.54.3): the `<datalist>` hint and team
  resolution use **one** set (`membership_team_queryset`) — published teams,
  your own drafts, and teams confirmed by the person's photos. Before, the hint
  offered someone else's draft from a photo while resolution could not find it:
  a person picked "Москвич (Москва)" from the list and got "could not find".
  A form error is rendered next to the field (400 on the same page), not as a
  message at the top: the error summary sits at the top of the page. The person
  page has one "Career" block
  (`career_entries`): confirmed memberships and published photo facts in one
  row per team, without duplicates. Photo years are merged (`years_summary`):
  consecutive years become a range, gaps become a list. Memberships of one team
  with the same role, position and number are also shown as one row
  (`membership_rows`): two single years become a range, while an open period or
  an existing range keeps its label. A photo outside a
  membership range does not stretch it and is shown separately; a team from a
  membership keeps photo years and roles. Teams from photos that are not in
  memberships are shown in the edit form as a "From archive photos" block
  (`photo_career_facts`): the person sees where the page row comes from. In the
  form the confirmed memberships come first, and the "From archive photos"
  block sits below them (owner's decision, 2026-12-19); a name variant value
  is larger than its label (`name-variants__value`, like a team name in the
  teams block).
  Header positions are unique non-empty
  `TeamMembership.position` values from memberships. It is not written into
  `bio`: a derived line is recalculated after every new photo, while free text
  belongs to the person. `person_missing_items()` does not ask for teams when
  a photo already has a team. A name variant with `kind=ALT_SPELLING` is shown
  as "other name or nickname" (`PersonName.public_kind_label`): the form field
  promises names and nicknames, not spelling.
- Baseball theme, step 4A (0.38.0): the seam divider is cut from a real photo of
  a baseball (14 px) and the home page is denser, so the tiles stay on the first
  screen. The seam was later removed from markup (2026-12-04), see below.
  Step 4C (0.39.0): the top of the home page is a "stage" with a stadium
  photo behind the hero and the tiles; day and night are separate
  frames, and the home `og:image` is a crop of the day frame. The owner confirmed
  the photo rights (it is not a RIA Novosti shot). Step B (ball spinner) is
  postponed by the owner. Step 4D (0.40.0): a language switch in the navbar —
  `POST /i18n/setlang/` with a hidden `next`, and language names are never
  translated; dev uses its own language cookie (`sportmemo_language`). See
  [`plans/baseball-theme-4-hero-language.md`](.koda/plans/baseball-theme-4-hero-language.md).

### Public UI

Components and pages. The rules for visibility, privacy and their reasoning live in
"Code rules".

- Skeleton: `templates/base.html` and the partials (`navbar`, `footer`, `breadcrumbs`,
  `messages`), error pages `templates/404.html` and `templates/500.html`. Theme —
  `static/css/sportmemo.css` and `static/js/theme.js`: warm sepia by default and a dark variant,
  choice kept in `localStorage`; an inline script in `<head>` applies the theme before paint,
  so there is no flash. Frontend libraries are vendored in `static/vendor/` (Bootstrap 5,
  Bootstrap Icons, htmx, Alpine.js). No CDN: versions, licences and checksums are in
  `static/vendor/README.md`.
- The language switches in the navbar: `<form method="post" action="{% url 'set_language' %}">`
  with `bi-translate` and a hidden `next` that carries the current address. It is a form,
  not a link, because `set_language` sets a cookie and redirects. Language names are never
  translated ("Русский" / "English"): a person looks for their own language in their own
  language. URLs have no language prefix, so only `path("i18n/", include(...))` is mounted,
  not `i18n_patterns`. On phones the menu is aligned to the button's left edge
  (`data-bs-display="static"` plus a rule in `sportmemo.css`), because Popper pushed it off
  screen.
- A third theme is "Baseball" (`theme-baseball`, `static/css/theme-baseball.css`). Two
  independent axes: `theme-sepia` / `theme-baseball` on `<html>` plus `data-bs-theme`;
  the "Style: archive / baseball" switch lives in the menu. All theme styling sits under
  `.theme-baseball`, the markup is shared, so switching rebuilds nothing. The seam divider
  `<hr class="stitch-divider">` is a tile cut from a real photo of a baseball
  (`static/img/seam-tile{,-night}.png`, 2x, six periods); its height comes from
  `--sm-seam-height: 14px` and the width is recalculated. Drawn masks were rejected by
  the owner. **Since 2026-12-04 the seam is not rendered in markup:** on the stadium
  photo it read as a foreign stripe. The rule and tiles stay in the code for another
  place. **Home page density and the scoreboard animation are shared by both themes**
  (`sportmemo.css`: `.home-stage`, `.home-hero`, `.entry-tiles`,
  `.archive-stats--armed/--rolled`): switching the style no longer moves elements, and
  the scoreboard digits "roll into place" in any theme. Earlier the density and
  `@keyframes scoreboard-roll` lived only in baseball — the owner saw the layout shift
  on a style switch and no effect in sepia. The home lead is two paragraphs (`<p>`
  inside `.home-hero__lead`): "An archive of sports photos…" and, in a separate
  paragraph, "Baseball in Russia…".
  The scoreboard shows four counters (teams, photos, people, years), and its
  labels are pluralized by number via `ngettext` in `archive_stats()`.
- The light baseball theme differs from sepia by its background, not only by accents:
  sepia has warm paper `#f6f1e7`, baseball has cool grass `#eef2e6` with green
  surfaces and borders. Without this the style switch was almost invisible
  (found by the owner on 2026-12-04). AA contrasts: text 13.1, secondary 5.8,
  link 8.4, button text 5.9.
- The top of the home page is a "stage" (`.home-stage`), and it exists in **both**
  themes. The mechanics are shared (`sportmemo.css`): `.home-stage__media` is an
  absolute background layer, everything else sits above it, and the photo covers the
  hero, the search, the scoreboard and the tiles; content still sets the height. The
  theme decides which frame to show and how to darken it.
  **Baseball:** the MSU stadium photo; day and night are two `<picture>` elements, and
  visibility is decided by `html[data-bs-theme="light"].theme-baseball` with a
  **joined** selector: `theme-baseball` sits on the same `<html>`, so the variant with
  a space matches nothing (day and night showed at once — the bug already happened and
  a test guards it). Derived files live in
  `static/img/hero/hero-{day,night}-{640…1576}.{avif,webp}`.
  **Sepia:** the background is an old photo of a view from the stands, one frame for
  both axes (`static/img/hero/tribune-{640…1576}.{avif,webp}`, 2498×1794 after cutting
  the scan border). There is no night frame: the dark axis only deepens the overlay.
  The overlay is warm (`#3a2f24`, `0.74/0.58/0.42/0.55` on the light axis,
  `0.84/0.72/0.60/0.72` on the dark one): the source sky is lighter than the MSU
  frame, and with the baseball gradient white text fell below AA. Inside the stage
  only the heading, the lead and the "Find" button are inverted: the photo is dark on
  both axes, so the text on it must be light. The search field, the scoreboard and the
  tiles follow the theme axis, like in baseball: light paper on the dark frame in the
  light sepia, dark surfaces in the dark one. While the whole palette was inverted,
  switching the mode inside the stage was not visible (found by the owner
  2026-12-13). The owner's file is `tribune-view.png`, a 1910s
  photo; source
  <https://blogforlife.org/sport/istoricheskie-fotografii-iz-mira-sporta.html>, rights
  not stated. The home `og:image` is the same for both themes —
  `static/img/hero-og.jpg` set through `page_meta(image_path=...)`: the theme lives in
  `localStorage`, so the server does not know it.
- Progressive enhancement: `static/js/comments.js` adds `aria-busy` and live-region
  messages, and the comment form without JavaScript is a plain POST with a redirect back.
- The photo grid is one component (`templates/photos/partials/grid.html`): the grid wrapper
  and the card loop. Pages render pagination with `{% pagination page_obj %}`
  (`templates/partials/pagination.html`; `{% querystring page=N %}` keeps the filters).
  There is no htmx "show more" any more: the page number lives in the address, and the
  server builds the queryset again on every request. Appending cards to the end of the
  grid also caused empty cells — a layout defect, not a feature.
- **The home page pages by the same portion as other galleries** (`HOME_PHOTO_LIMIT =
  PHOTO_PAGE_SIZE`): the ordering and the page size are shared, otherwise the second page
  would mix in photos that were not on the first. This answers the owner's complaint: a photo
  left the twelve latest, and the only way back was years, teams or search.
- **The "You have viewed recently" block comes after the gallery and pagination.** It is
  navigation by memory, and above the feed it broke the main content: the reader saw
  "recent" first and the latest photos second.
- **"You have viewed recently" is built by the browser from `localStorage`**
  (`static/js/recent-photos.js`, key `sportmemo:recent`, 12 entries, no repeats). The server
  keeps no view history: it is personal data, and the benefit is the same. The photo page
  carries a hidden `data-recent-photo` marker **for public photos only**; the home block is
  empty in the markup and stays hidden while the list is empty, so without JavaScript it
  does not exist.
- **The public photo version is `display` up to 2048 px** (`DISPLAY_MAX_SIDE`). The working
  copy in the pipeline is at most 2500 px, so 2048 comes from real pixels, and a small photo
  keeps its own size: nothing is upscaled. There is no separate `large` spec on purpose: at
  the same limit it equalled `display` and cost a second file per photo. `preview` (1280)
  stays the page image and `og:image`.
- **The lightbox is a native `<dialog>`** (`static/js/photo-lightbox.js`). The browser gives
  focus, Esc and the backdrop; the script adds zoom by wheel, pinch, drag, double click, keys
  `+`/`-`/`0` and buttons. **Zoom goes to the point** under the cursor or finger, and panning
  stops at the image edges: beyond them there would be empty bands. The native HTML5 drag is
  disabled on the image (`draggable="false"`, `-webkit-user-drag: none`) — otherwise the
  browser dragged the file and sent `pointercancel`, and panning broke after a few pixels.
  Dragging starts only above 1× and only with the primary pointer: the second finger is a
  pinch. The zoom limit is 4×; the natural size does not cap it: zooming a small photo
  looks blurry, but a button that does nothing is worse and less clear to a person
  (owner's decision, 2026-12-19). The link around the photo points to `display`, so without
  JavaScript a click opens the file in a new tab. The original is never served.
- Pages: `/teams/` (24 per page) and `/events/` (20) are lists; `/years/` and `/years/<year>/`
  (24 photos) are by year, plus a "Events of the year" block; `/photos/<pk>/` is a photo;
  `/teams/<slug>/` and `/events/<slug>/` are "visiting cards" (facts header, description,
  attributes, gallery, links); `/people/` (24 per page) is the people list, `/people/new/`
  creates a person without a photo (6.11), and `/people/<slug>/` is a person (main photo,
  public name, life years, biography, attributes, "Career", "Photos", "Also known as").
  The list is sorted by the public name (`_sort_name`), not by the hidden last name;
  with `first_name_only` the order is by the first letter of the last name and the
  first name. Hidden names go last by `pk` for any sorting. Sorting (P6-17) is one
  select with seven options: `surname_asc` (default), `surname_desc`, `birth_asc`,
  `birth_desc`, `photos_desc`, `photos_asc`, `recent`; the old `name` and `photos`
  are aliases and never reach the URL or `canonical`, and an empty `birth_year` goes
  last in both directions. The list search is `?q=` through `search_vector` and
  `build_search_query()` (case, "е/ё", word order, partial words), `hidden` is
  excluded; with a non-empty `q` the page gets `noindex, follow` and
  `include_canonical=False` (no canonical), and an empty screen offers a filter reset
  and a link to `/search/?q=…`. The mobile filter bar shows search and sorting
  always, and hides team, event and year in a `<details>` "Filters (N)"; on desktop
  the fields are open via CSS. List filters (6.12) are by team, event and year; the
  panel is the shared `catalog/partials/filters.html`, and the choice is single
  (multiple is P6-13). The card shows the number of visible photos (`photos_total`,
  "No photos yet" at zero) and initials (`Person.initials`, `avatar_tone`) instead
  of an empty square.
  A team counts membership and a mark on a visible photo where the team is primary
  or extra; an event counts only a mark on a visible photo of that event (not
  `EventTeam`); a year counts memberships by the `roster.py` rule and `Photo.year`
  of visible photos. Option lookups use published data only, an invalid parameter
  is not applied, and the second page is `noindex, follow`.
  Entries: navbar, footer, the home page tile and
  `StaticSitemap`. The page holds the "Edit" and "Add details" actions (6.10), the "What is missing"
  block, comments and both feedback links. A signed-in user without a link sees the
  "This is me" link to the confirmation page `/people/<slug>/claim/` (GET: explanation, a
  short card and a "Tell about yourself" field; POST: send the claim) on a free card they
  can see, including a draft: a random click creates no claim, and the message is required and visible to a
  moderator only. A moderator checks the claim, and after approval the owner edits their
  own card. While a claim is open the button is replaced by "Claim under review"; after a
  rejection the page shows the reason and the button again. A card with an owner
  shows a label in the header: "The person runs this card" for a reader and
  "This is me — confirmed by a moderator" for the owner.
- `/people/<slug>/edit/` (6.10) is the single person card page: one form with main fields,
  career rows, other names and bio. Full editing is for the author, a moderator, the owner
  and a trusted user on a published person; any signed-in user on a published person fills
  only empty fields. `/people/<slug>/contribute/` redirects there and keeps the query;
  `noindex`, `never_cache`.
- `/people/new/` (6.11) creates a person without a photo: the same form, visibility policy
  and service as on a photo (`PersonCreateForm(photo=None)`, `person_creation_policy()`,
  `create_person()`). It is open to signed-in users and is `noindex, nofollow`; an ordinary
  account gets `draft` and `first_name_only` without a provably adult birth year, a trusted
  author gets `published` and chooses visibility, a moderator gets `draft` and chooses
  visibility. The daily limit `DAILY_PEOPLE_LIMIT` (20 per rolling 24 hours) applies to
  ordinary accounts; a trusted author and a moderator have no limit. The "This is me" button
  creates the card and goes to `/people/<slug>/claim/`; it never creates a claim silently.
- `/people/<slug>/avatar/` — the main photo of the card: first a strip of thumbnails
  of the person's visible photos, then the crop of the chosen one (Cropper.js).
  The view builds the strip from the same query as the card gallery
  (`visible_photos().filter(photo_persons__person=person)` in `PHOTO_ORDERING`);
  drafts, hidden, deleted, merged photos and photos without a mark of the person
  are not listed. The current main photo is marked and has no button; the rest
  are thumbnail buttons: POST to `catalog:person_avatar_set` with a hidden `next`
  pointing back to this page. Picking a photo sets `avatar`, resets the crop, and the
  cropper shows the new photo. Thumbnails are `thumbnail` only; the original
  and `display` are not served in the strip. The right is the same as the page:
  `get_avatar_person_or_404`, strangers get 404.
- Attributes (`Team.attributes`, `Event.attributes`) are rendered as "label, value" pairs via
  `attribute_items()` (`apps/catalog/views.py`): the service key `demo` is hidden, known keys
  are translated, unknown keys are shown as is, lists are joined with commas.
- `Event.date_label` is the event date caption built from months and years ("July 1980",
  "June — July 1988", "July 1988 — August 1989", "1980", "date not specified"): the month name
  comes from the active locale via `date_format`, there are no separate month strings.
- `/search/` (`search:index`, the `apps/search` app): infrastructure is sub-stage 2.12,
  the interface is 2.13.
- `/photos/upload/`, `/photos/<pk>/edit/`, `/photos/mine/` (3.2, 3.3) and `/rules/`
  (`core:rules`) are the two upload steps, the author cabinet and the service rules. Both
  step forms and the cabinet are `noindex`; `/rules/` is indexed.
- `/about/` (`core:about`) is "About the project": the only place where the project
  describes itself and asks for support. It has three blocks — who and why, how to help
  with material and time, and money. The "Support the project" button appears only when
  `SPORTMEMO_DONATE_URL` (`DONATE_URL` in env) is set; otherwise the page shows the
  `info@` contact. The link sits in the footer, there are no banners on the home page,
  and the page is indexed and listed in `StaticSitemap`.
- `/photos/mine/` with tabs (0.29.0, P3-23; labels fixed in 0.29.2) has five tabs via
  `?tab=`: "All", "Published", "Under review", "Not published", "Removed". "Not published"
  covers `rejected`, `hidden`, `deleted` and `failed` at once: a photo hidden by a moderator
  and a broken file are what a person looks for first, and "Failed" would be wrong for them.
  "All" shows everything except what the author removed, otherwise the tab would become a
  dump again; the other three tabs add up to "All", and a parity test holds that, not
  discipline. The actions `POST /photos/<pk>/remove/` and `POST /photos/<pk>/restore/`
  remove a photo from the list and put it back; removal is reversible, publication does not
  change, and the "Removed" tab carries a note that the photo can be put back.
- `/moderation/queue/` and `/moderation/queue/<kind>/<pk>/` (4.4, 4.5) are the draft queue
  and the decision on one object (POST only). They require a login and the moderator role,
  they are `noindex`, and `robots.txt` has `Disallow: /moderation/`. Twelve cards per page,
  oldest first; the link sits in the user menu for moderators only.
- `/moderation/people/` and `/moderation/people/<pk>/` (3.10) are the draft queue for people
  and the decision on one person (POST only). The queue is shared by all moderators: `Person`
  has no sport, so the page has no scope notice. Twelve cards per page, oldest first,
  `noindex, nofollow`, `never_cache`. The photo card in the draft queue carries the
  "Publish and people on the photo (N)" checkbox — checked by default and shown only when
  there are drafts.
- `/moderation/claims/` and `/moderation/claims/<pk>/` (steps 3 and 4) are the "this is me"
  claim queue and the decision on one claim (POST only). The queue is shared by all
  moderators: `Person` has no sport, so there is no scope notice. Open claims (`new`),
  oldest first, twelve per page; a moderator's own claim is hidden from the list and gives
  404 in the action. A non-moderator gets 403, the page is `noindex, nofollow`,
  `never_cache`. The claim card shows applicant data: email as a `mailto:` link, a link to
  the account page, join date, email confirmation, photo and comment counters, and the
  applicant message; data is loaded in batches per page. The actions are "Approve" and
  "Reject" with a required reason (`<details>`). The link sits in the moderator menu next
  to "People", and claims go to the daily digest.
- `/moderation/users/<pk>/` (step 4) is the moderator account page: main facts (email,
  join date, email status, role, trusted author, scope, linked person card), claims,
  photos, comments, teams and events, and reports of the user (last 10 in each list). It
  is closed by role, not by scope (a user has no sport): a non-moderator gets 403, a
  missing number gets 404, the page is `noindex, nofollow` and `never_cache`. Photos and
  objects follow the moderator scope: a foreign draft is neither shown nor counted. Besides
  reading, the page changes the trusted author status: the button form "Make trusted" /
  "Remove trust" sends a POST to `moderation:user_trust` with an explicit `trusted=1|0` and
  a return via `next`; the right is decided by `can_change_trust()` — a moderator and a
  superuser change trust for another user, never for themselves, and an anonymized account
  is not touched (404). The change is written to `LogEntry`. Email is visible to a moderator,
  and an anonymized account is shown without `mailto`.
- `/moderation/reports/` and `/moderation/reports/<pk>/` (4.6) are report handling and the
  decision on one report (POST only). They show open reports (`new`, `in_review`) of the
  moderator's sports, newest first, twenty per page; resolved and rejected reports stay in
  the admin. A non-moderator gets 403, the page is `noindex, nofollow` and `never_cache`
  because another moderator may already have handled a report. An empty scope shows the
  "no sports are assigned to you" notice, but the list is still built: reports without a
  sport are visible to everyone. The actions are "Take in work", "Resolved" and "Rejected"
  with a required text, because a person reads the decision and not only the log. The form
  opens through `<details>`, not a modal window. The letter about a new report leads to this
  page, not to the admin.
- `/photos/identify/` (6.3) is "Help identify": published incomplete photos, a team filter and
  pagination. Selection and filter options are built in `apps/photos/identify.py`, the template
  prints ready labels; an invalid `?team=` is not applied. The page is indexed, listed in
  `StaticSitemap` and linked in the footer ("Sections" block); it is not in the navbar. On the
  photo page the "What is missing" block lists empty details and people (public photos only),
  and the "Add details" link sits inside the block and only with the right. In a gallery card
  the "Help identify" badge means "no tagged people".
- The photo page (6.4) holds the actions of a photo: "Edit" for the author and a moderator of
  the sport area, "Send for review" for a rejected processed photo, "Share" for a public photo
  and "Use as caption" under a published comment. Moderation buttons are still absent here:
  the decision lives in the queue.
- Feedback on photo, team, event and person pages (6.5, 6.10) is two links: "Add details"
  (`?reason=wrong_data`) and "Report a violation" (`?reason=copyright`). Both lead to
  `/reports/add/` and pass `target`, `object_id`, `reason` and `next`. A signed-in person's
  correction goes to the author by email, a violation goes to moderators at once; the report
  page changes its title, lead and breadcrumb by the reason group. A person was added to the
  report target allowlist in 6.10: `target=person` and `wrong_person` work like other objects.
- Public queries: `SoftDeleteQuerySet.published()` (filters by `status=Status.PUBLISHED`).
  The `.visible()` method was **removed** in 3.1: after decision 2.1 it filtered nothing, and
  an empty wrapper would lie to the reader. Shared entry points live in
  `apps/core/shortcuts.py`: `visible_photos()`, `archive_stats()`, `paginate()`,
  `photos_count()` and `get_visible_or_404(model, *, request=None, **lookup)`. The helper takes
  the model as a parameter and does not import app models — otherwise a cycle
  `core` ↔ `catalog`/`photos` is easy to create. `get_visible_or_404`: the object comes from
  `public`; an unpublished object is returned only to the author (`created_by` / `uploaded_by`)
  and a moderator, everyone else gets 404; a deleted or merged object gives 404 to everyone;
  the author and moderator see the "not published" notice
  (`templates/partials/moderation_notice.html`).
- Batch size (24) and card ordering are shared by all pages with a gallery
  (`PHOTO_PAGE_SIZE`, `PHOTO_ORDERING` in `apps/core/shortcuts.py`): if they diverge,
  the second page starts skipping or repeating photos.
- Catalog filters live in `apps/catalog/filters.py`: option lookups, parameter parsing and the
  `canonical` address are built there, and the template gets a ready panel
  (`FilterPanel` → `SelectField`) and never compares anything with `request.GET`. Option
  lookups use the whole public queryset, not the filtered one: otherwise a selected city
  would disappear from the list after a decade is chosen. An invalid parameter value counts
  as "filter not applied" — a typo in a link must not look like "nothing found".
  `canonical` is built from normalized parameters (`page_meta(..., canonical_query=)`):
  junk and the page number never get into it.
- The year list on `/years/` is computed from visible photos — the same source as the
  "years in the archive" counter on the home page.
- Infrastructure: `Dockerfile` + `docker-compose.yml` (db, redis, minio, web, worker), CI
  (`.github/workflows/ci.yml`: ruff, migration check, pytest on 3.12 and 3.13 against
  PostgreSQL 17), and the `.agents/skills/semver-checker/` skill.
- The `django.contrib.sites` domain is set by the data migration
  `apps/core/migrations/0003_site_domain.py` (`sportmemo.ru`): otherwise absolute links in
  emails and the sitemap would point to `example.com`.

### Accounts, teams, comments

**Accounts (2.8a).** Login, sign-up, email confirmation and password work go through
`django-allauth` inside the shared site skeleton. The stock templates of the package are
**not copied**: the layout (`templates/allauth/layouts/base.html`) and the elements
(`templates/allauth/elements/*`) are overridden, so both our templates and the package pages
we do not override get the styling. The wrapper for account pages is the `main_inner` block in
`base.html`, not `content`: allauth child templates override `content` and would wipe the
wrapper. Bootstrap classes are added to fields by `BootstrapFormMixin`
(`apps/accounts/forms.py`); the forms are wired through `ACCOUNT_FORMS`, and the mixin calls
`super().__init__()` first because allauth adds and removes fields in its own `__init__`.
`non_field_errors` are rendered as the first line of the form (that is how "Wrong email or
password" arrives). Email texts live in `templates/account/email/` (skeleton, email
confirmation, password reset); in dev emails are printed by the console backend, and the
subject gets the `[SportMemo]` prefix from the site name. The msgid of our templates are
**Russian**: our catalogs and the package catalogs share no strings, and English msgid from
allauth templates must not overwrite the package translations. Email confirmation is mandatory
(`ACCOUNT_EMAIL_VERIFICATION = "mandatory"`), and after confirming the user is logged in right
away (`ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION`). The sign-up form has three mandatory consents
with dates and a version — that is the legal protection of the project, so the checkboxes are
mandatory and have no defaults. The "this is me" claim (`User.person` through moderation) is
deferred: without moderation anyone could "claim" someone else's page.

**Profile (2.8b).** `/accounts/profile/` is our page (`apps/accounts/views.py`,
`accounts:profile`); it extends `base.html` and gets breadcrumbs. Extending the allauth layout
is not an option — it gives the narrow `.auth-shell` column meant for a single form. The route
is wired **before** `allauth.urls` (the addresses do not overlap, but the order makes the
priority of our pages explicit). Only `display_name` ("what to call you") can be changed; email
and password are edited on their allauth pages, with links next to them — two places for one
value would diverge. Saving is POST-redirect-GET with `messages.success`: without the redirect,
refreshing the page would repeat the submission. The role is shown only to a moderator and an
administrator (`user.is_moderator`). The "Trusted author" row appears only when
`user.is_trusted`, with a note that materials are published at once: for a plain user "no"
says nothing. The "My profile in the archive" block shows a link only
when the `User.person` link exists; there is deliberately no "This is me" button in the
profile — the claim lives on the person page, not in the profile. The user menu in the navbar is built only from existing routes (otherwise
`NoReverseMatch` would break every page), and the name is truncated by CSS
(`.account-menu__name`). The `account_email` and `account_reauthenticate` pages are **not
overridden**: the 2.8a skeleton styles them, and the scripts arrive via `extra_body` →
`extra_js`; re-check them after a package upgrade — without those scripts the address
management buttons do not work.

**Team create and edit (2.9).** A team is created as a **draft** (`status=draft`) with
`created_by`, and a moderator publishes it; before publication only the author and a moderator
see the team, everyone else gets 404. The author and a moderator can edit it, everyone else gets
**404, not 403**: we do not reveal that someone else's draft exists; the check lives in
`can_edit_team()` and is applied the same way to GET and POST, and the object is taken from
`Team.public` (not even the author can edit a deleted team). Editing a published team does
**not reset the status** — the author's changes should not wait for a moderator, but everything
is written to history. **The sport field is not shown in the form** — the product is
single-sport (invariant #1), and the value comes from `default_sport()`; when there are no
active sports the form is unavailable with a message, not a 500 error. **Duplicate names are
not blocked** ("Sokoly" exist in different cities, and a human decides): `TeamForm.find_duplicates()`
looks for teams with the same name (`iexact`) in the same sport **including other people's
drafts** — otherwise three identical teams would appear while moderation is pending; when a
match is found a "I checked, this is a different team" checkbox is required, and someone else's
draft is shown by name and status only, without a link. **The team slug is unique within a
sport** (`_unique_slug()` with a numeric suffix), and the lookup area is `Team.objects`, not
`public`: `UniqueConstraint` knows nothing about `deleted_at`. Editing the name does not change
the existing slug — URLs must not break. **A club with several teams** is created as separate
records ("Russtar", "Russtar-2", "Russtar (junior team, born 1992)"), and the hint about it is
the help text of the name field; a separate "club" entity with a `parent` field is deferred
(idea I-9). There is no instant moderator email for a new team: the object appears in the daily
digest (`apps/moderation/digest.py`), so an SMTP error cannot affect team creation. The routes
`teams/new/` and `teams/mine/` are declared **before** `teams/<uslug:slug>/`: the `uslug`
converter accepts any letters and hyphens and would otherwise capture both addresses.
`BootstrapFormMixin` lives in `apps/core/forms.py`, not in `accounts`: team forms need styled
fields too, and importing from `accounts` into `catalog` would be an extra link between apps.

**Creating and editing events (0.19.0).** Built the same way as teams: `EventForm`,
`events/new/`, `events/mine/`, `events/<slug>/edit/`, `draft` status, and the object goes to
the daily moderator digest.
**Why it exists:** the event field in the photo upload form needs an existing record, and a
user could not create one — only a moderator in the admin. The asymmetry with teams is
closed by a form, not by a hint. **The event slug is unique within a sport** and now gets a
numeric suffix through `_unique_slug()`: the Russian Cup runs every year, and without the
suffix a second such tournament would fail on the `UniqueConstraint` (before 0.19.0 the slug
was generated unchecked — it worked only because events were created in the admin, where
the slug was edited by hand). **A duplicate is the same name and the same year**, not the
name alone: a yearly tournament is a set of normal separate records. The year comes from its
field, or from `date_from`/`date_to` by the same rule as in `Event.save()`. **Editing after
publication does not reset the status** — the same decision as for teams. **The permission
check is shared:** `can_edit()` and `get_editable_or_404()` take a model instead of knowing
about `Team`, so the rules for teams and events cannot diverge. `next_with_param()` adds
`?team=` or `?event=` to the return URL — the photo form accepts both and prefills the name
of the created record. `initial_name()` reads `?name=` for both forms.

**Person details (6.10, one form).** A person card is edited and extended on one page
`/people/<slug>/edit/`: one POST and one "Save" button. The same URL serves a contributor,
the owner, the author, a moderator and a trusted user; the role decides the fields and
rights. `/people/<slug>/contribute/` redirects 302 to `/edit/` and keeps the query
(`?photo=`, `?next=`), so old links keep working. Access is checked by
`get_contributable_person_or_404()`: a published person opens for any signed-in user, a
draft only for the author, a moderator and the owner; strangers get 404. Full fields are
for `can_edit_person()`: the author (`created_by`), a moderator, the owner
(`is_person_owner` — `user.person_id == person.pk`) and a trusted user on a published
person. Others get `PersonContributeForm`: only empty fields, a `clean()` check against
the database, and the "Already listed" block (`filled_items`) instead of filled fields.
The owner and a trusted user do not get `can_change_visibility()`: only a moderator
changes name visibility, and the field is removed from the form rather than hidden.
With `name_visibility=first_name_only` a contributor does not see the last name, middle
name or birth year; that is the protection of minors. `Person.save()` recalculates
`display_name` when it is empty or equals the previous full name: a last name added later
appears on the site, while a manual value from the admin is not overwritten. The form
saves the main fields, the career formset, other names in one field and the bio. An error
in any part saves nothing: POST returns 400 with the entered values, a field error and
the "Check the errors in the form" summary at the top. On success everything is written in
`transaction.atomic()`, then `resolve_author_reports(person, user)`, a message and a
redirect to `safe_next(request, person.get_absolute_url())`; a contributor sees "Thanks!
Details added." or "Someone already added these details. Thank you!" by `has_changes`.
The owner sees first-person bio labels ("About yourself", question hints), others see the
neutral text. Hidden `next` and `photo` live inside the single form, there are no nested
forms; the "Add a team" button (`static/js/person-form.js`) clones a `<template>` empty
formset row, and without JavaScript the same button submits the form with
`add_membership_row`, so the server adds the row (`extra_rows` only for the `?team=`
return).

**Career, position and other names.** Teams and roles are `TeamMembership` via
`TeamMembershipFormSet` (`extra=0`, `can_delete=True`): rows "Team | from | to | role |
position", removed by a checkbox. There are no empty rows in advance: the "Add a team"
button adds a row (template `person_membership_row.html`). Role has an empty "—" option,
while position is checkboxes with no empty item: "nothing checked" is empty, so an empty
row without JavaScript does not ask for a team and does not block saving the rest of
the form. A team is typed into text with a `<datalist>`
and a hidden `team_id`; server resolution by the typed text is mandatory (iOS `datalist`
is picky). The hint and resolution use **one** set (`membership_team_queryset`):
published teams, your own drafts and teams confirmed by the person's photos; for a
contributor only teams from photos. Before, the hint offered someone else's draft from
a photo while resolution could not find it: a person picked "Москвич (Москва)" from the
list and got "could not find". For a team missing from the list a full editor gets a
"Create team «…»" link with `?name=` and a return to `/edit/` (keeping `?photo=`),
while a contributor sees a clear text; returning from `team_create` prefills the team
via `?team=<pk>` into the only new row (`extra_rows=1`). A full editor edits all rows
and removes them by `can_remove_membership`; a contributor adds only teams from photos
and removes only their own (rows with a checkbox, fields not editable). The formset
checks the `MAX_PERSON_MEMBERSHIPS` limit and duplicates, counting removed rows.
Position is a multiple checkbox choice from `POSITION_CHOICES` (`positions.py`) plus
"other" with text; values are written in English as in baseball (`pitcher`, `catcher`,
`1st base`, `shortstop`, `DH`), and migration `catalog/0004` translates old Russian
values. Several positions are stored in one comma-separated string in
`TeamMembership.position`: `pitcher, 3rd base`. Normalization lives in
`apps/catalog/positions.py`: known positions get their canonical spelling
(`casefold`), go in `POSITION_CHOICES` order without duplicates, unknown ones go last
in input order. A comma in "other" is a position separator. Old data is not migrated,
it is normalized on read (`positions_label()`, `person_positions()`) and on save
(`add_membership()`, `update_membership()`). Baseball specifics stay as text in
`TeamMembership.position` (invariant 2).
`add_membership()` deduplicates,
including memberships without a year (in PostgreSQL `NULL` does not equal `NULL`, and the
`UniqueConstraint` does not hold them), the year defaults to the photo's year, and only
a player and a coach mark become a membership; `update_membership()` does not touch
`number`/`note` of an existing row. Name variants are one field "Other names or nicknames,
separated by commas" (`PersonNamesForm`, `person_names.py`): `split_other_names()` splits
by comma, the `MAX_PERSON_NAMES = 10` limit counts existing and new together, new ones
get `kind=ALT_SPELLING` and do not overwrite `kind`/`note` of existing ones; removal is by
checkboxes per pk only with `can_remove_name()`. The main photo is set by the author, a
moderator or a trusted user (`can_set_avatar`) from a photo where the person is marked.
Comments and both feedback links work as on a photo: `person` is in `TARGET_MODELS`, a
correction goes to the author (`created_by`), and editing or contributing closes it
through `resolve_author_reports()`.

**Comments and reports (2.14).** A comment is **published immediately**: premoderation is off
by default — the archive grows from other people's albums, and a correction like "this is not
Ivanov but Petrov" must appear at once, not after a moderator. It is enabled by a switch, not by
a code change: `CommentSettings` is a singleton setting in the admin (one row, created by a data
migration; adding and deleting rows is forbidden, and the changelist leads to the edit form). It
is read through the cache and resets it on save — the switch takes effect at once. **Comment
visibility lives in `apps/comments/services.py`** (`comments_context()`, `visible_comments_q()`),
not in templates: the three pages live in different apps, and a separate query in each would
give different rules. Who sees what: anonymous and logged-in users see published comments; the
author additionally sees their own comment in `draft` with a "pending review" badge; hidden,
rejected and deleted comments are seen by nobody, including the author (that is a moderator's
decision, not a draft), and a reply to a hidden root comment is not shown. **Replies are flat**:
a reply to a reply is raised by the form to the root comment — a tree needs recursion in the
template and reads worse in markup. **The target allow-list is `apps/comments/targets.py`**
(photo, team, event, person): a generic FK does not restrict the target itself, and without the list the
form could create a comment on a user or on a report; the object is fetched with
`get_visible_or_404`. **Duplicate protection** — the same author, the same target and the same
text within 10 minutes; IP throttling is deferred (P2-17), and so are editing and deleting your
own comment (P2-16). The form works without JavaScript; with htmx the block is re-rendered
entirely (`hx-swap="outerHTML"`), and `next` is checked against an open redirect. **A report is
a separate page** `/reports/add/`, reachable anonymously: a modal window needs JavaScript, and a
report link should be easy to forward. **There are no moderation buttons on public pages**: the
admin is the single place for decisions, and each one is written to `ModerationAction` and to
history. **Instant moderator emails are sent about reports only** (new teams, events and
resubmitted photos go to the daily digest; new comments would be a flood of emails with
premoderation off); the shared part lives in `apps/core/emails.py`
(`moderator_emails()`, `notify_moderators()`), and the wrappers with the text are in
`moderation`; `notify_moderators()` never raises. **Report form protection** — a `website`
honeypot field: when filled we show thanks and record nothing (answering a bot with a refusal
would tell it that it was caught). A repeated report by the same logged-in user on the same
object with the same reason within a day is not created; anonymous users are not checked.
`/reports/add/` is closed to indexing (`noindex`) and added to `robots.txt`.

**Photo upload (3.2, 3.3).** Two steps: `/photos/upload/` (logged-in only) saves the file,
`/photos/<pk>/edit/` holds the photo details and doubles as the edit page. Two forms instead
of one exist because a chosen file does not survive a page transition: an error in the team
name or a detour to create a team used to lose the shot. **The status rule has one place:**
`initial_status_for(user)` in `apps/moderation/services.py` returns `published` for a
trusted author and `draft` for everyone else; the function is shared by photos,
teams and events (4.2). **Team and event are typed as text** with a native
`<datalist>` hint, and the server resolves the value through `resolve_by_name()`:
without JavaScript the field works as plain text. An ambiguous name (two "Соколы" in
different cities) is not guessed but asks for a city — a photo on the wrong team is
worse than an empty field; the resolution queryset includes the user's own draft
(a team is created right before uploading photos into it).
**The daily limit is a rolling 24 hours** (`uploads_today()`, the default manager rather than
`public`: a deleted photo does not give the quota back). **Badge states are
`Photo.upload_state`** (seven keys: `deleted`, `failed`, `processing`, `published`, `hidden`,
`rejected`, `review`) and `upload_state_label` in the model: the template prints a ready label
and does not compare statuses. Checks go from the strongest sign — a deleted photo with
`published` reads as "Deleted". **Processing runs in the background:** the step 1 view saves
the photo and queues the task through `enqueue_photo_processing()`, and `process_photo_task`
runs the pipeline (retries only on `StorageUnavailable`). **`/rules/`** (`core:rules`) is open
anonymously and indexed; the link sits under the upload button and in the footer; the text
covers copyright (`COPYRIGHT`) and the right to one's image (`PRIVACY`) as separate items.
**Returning to step 2 after creating a team or an event** — `next` in `team_create` checked
with `url_has_allowed_host_and_scheme`, and step 2 accepts `?team=<pk>` and `?event=<pk>`.
**A chosen file can be removed** with the "Remove photo" button under the preview: the file
field has no native clear control, and without it someone who picked the wrong shot has to
find the right one again. The button lives in `photo-crop.js` together with the cropper and
clears the field and the `objectURL`. **The EXIF year hint comes from the server** —
`extract_exif()` runs in `PhotoFileForm` on the already opened file, and step 2 takes
`taken_year(photo.exif)` as `initial`; there is no EXIF parser in the browser (`exifr` was
removed from the vendor directory). A failed name resolution leads to the "Create team “…”"
link (`?name=` in `team_create` prefills the form): the error text is escaped, so a link
cannot go inside it, and `PhotoDetailsForm.unresolved` hands the unresolved names to the
template. **A photo has one text field for people — the caption** (2026-12-06): "Title"
(`title`) and "Date taken" (`taken_date`) stay in the model and the admin, but are gone
from user forms. Two text fields about the same thing confused people, and the exact date
affected neither filters nor navigation. The public text is built by
`Photo.display_caption`: the caption, or the old title when the caption is empty, so old
photos keep their description. One rule covers the page, the card, SEO and structured data;
templates print it ready. `Photo.alt_text` builds the image `alt`. "Date taken" is still
shown on the photo page when a moderator enters it in the admin. In the completeness rule
"Caption" counts as filled when either text is present. **A thin caption is normal, not a
reason to reject.** A photo is published when it is about sport and readable; an empty year,
team, event, caption or people list is filled in by the community. The check is relevance and
readability, not completeness, and the reject form says so directly: "A thin caption is not a
reason to reject." **Rules texts name buttons the way they are labelled:** "Add details", "Do
you know who this is?", "Help identify", "Fix the details", "Report a violation". The rules
describe community contribution, not moderation, and do not promise that a new person appears
at once: a moderator publishes them. **The author is asked about the photo source** (3.8): two fields at the end of the
step 2 form — "Where the photo comes from" (`source_origin`, five choices plus the empty
"not specified") and "Clarification" (`source_note`). The source sits last: it is an extra
question, not the main one, and it never becomes required — the form gains no new required
fields. `source_note` is always shown, not only when "not my archive" is chosen: hiding it by
choice needs JavaScript, and without it the hint would change for some people only. The hint
for an album of sixty shots comes from `recent_source()` — the latest photo of the same author
with a filled origin; a filled field is never overwritten.
**People on a photo** (3.9): below the details form on `/photos/<pk>/edit/` sits the
"People on the photo" block — the list of tagged people and the add form. The block lives
**after** `</form>`: editing details and editing people are two independent POSTs, and nested
forms are not allowed. A person is typed as text with a `<datalist>` hint, and the server
resolves it through `resolve_person()`; an ambiguous name (two "Иванов Сергей") is not
guessed but asks for a clarification. Candidates come from the team roster of that year
first and from the rest after; the label "Иванов Сергей, 1971, Русстар" is built in
`apps/photos/people.py` and the template prints it ready. A person can be created on a
separate page `/photos/<pk>/people/new/` with a duplicate check, a `name_visibility` choice
and a name variant from the typed text. **A moderator publishes the draft:** the people
queue `/moderation/people/` shows the drafts, and the photo card in `/moderation/queue/`
carries the "Publish and people on the photo (N)" checkbox — checked by default, because
the names on the photo are part of the same check. A rejected person is shown to the author
in the people block with the status and the reason.
**Adding details** (6.1): `/photos/<pk>/contribute/` is a page for any signed-in
user that shows only the **empty** fields of someone else's published photo
(year, date, team, event, title, caption, origin). The clarification
(`source_note`) is not in the contribution form: only the author knows where
the photo comes from, and "Clarification" means nothing to a contributor
(owner's decision, 2026-12-19). Filled fields are never
overwritten, even by a forged POST; only the author, a moderator or a trusted
author can change them through `/photos/<pk>/edit/`. The page is closed by
`login_required`, `noindex` and `never_cache`, and the "Add details" link sits on
the page of an incomplete published photo. Team and event are resolved by the
same `resolve_by_name()`, `Source` is never created from typed text, and the
EXIF year is a hint, not a write.
**People on photos by the community** (6.2): the people block moved from
`/edit/` alone to both pages — the full edit and `/photos/<pk>/contribute/`.
Any signed-in user adds an existing person to someone else's published photo,
and a new person is saved as a draft with no last name: `name_visibility` is
hidden for them, and `full` from a forged POST is overwritten by the policy.
Removal is allowed for the author, a moderator of the sport and a trusted
author (on a published photo); everyone else gets 404. The "Know who is here?"
link sits on the photo page for signed-in users: this is a contribution, not
moderation.
**Several teams on a photo** (6.9): the main team stays in `Photo.team` — the one
whose album the photo belongs to; extra teams live in the `PhotoTeam` link
(`Photo.extra_teams`), because the second team on a game photo is often known to
another person and must be found by filters. There are at most four teams
(`MAX_PHOTO_TEAMS`), the main team is never one of the extra teams, and extra
teams without a main team are not allowed. The "Teams on the photo" block sits on
both pages — `/photos/<pk>/edit/` and `/photos/<pk>/contribute/`, after the
details form and before the people block. When the main team is already set, a
short note under the team list says the photo may show players from other teams:
otherwise a contributor does not guess that the team is not the only one. The
team name is larger than the note (`people-list--teams`). Any
signed-in user adds a team
(`can_add_team()`); only the author, a moderator of the sport or a trusted author
removes one or makes it main on a published photo (`can_change_teams()`). A card
prints `teams_summary` ("Соколы, ещё 1"), the photo page prints the full list
under `teams_heading`. The team page, the gallery, "Help identify" and the
counter use both links; search indexes team and event names. A merge moves the
links and may exceed the limit on purpose: data matters more, and a moderator
sorts it out by hand.

**Admin.** Moderation (publish / hide / reject / soft-delete / restore) is a list action; every
decision is written to `ModerationAction`. Merging duplicates is the "Merge duplicates into one
object" action, which opens a separate target selection page (`admin/core/merge_form.html`)
because the target must not be one of the sources. `ModerationAction` is read-only: the log is
filled by actions, not by hand.

**Moderator scope (4.1).** The moderators are baseball veterans, and one person must not decide
about another sport. The scope is the `User.moderated_sports` field (M2M to `core.Sport`) and is
checked by `User.can_moderate(obj)`; `User.is_moderator` stayed a "role without scope" and is not
used for access. An empty list means the moderator sees nothing of other authors; their own
objects they see as the author. An object without a sport (`Person`) is open to every moderator —
invariant 1. `User.is_trusted` ("trusted author") is added here as a field only; its status rule
comes in 4.2 (below). The `accounts/0004` backfill gives every existing moderator and
administrator **all** sports: before this sub-stage they saw everything, and after the deploy the
behaviour stays the same until a superuser narrows the scope on purpose; the migration depends on
`core/0002_seed_sports`, otherwise on a fresh database it would assign an empty list.
`Report.sport` is denormalised (a generic FK cannot be filtered by sport otherwise) and is filled
from the target when a report is submitted. Moderator emails go by the sport of the object;
admins and superusers always get them, and `sport=None` means everyone. The user section of the
admin is open to superusers only (`role` and `moderated_sports` are permissions: otherwise a
moderator with `is_staff` would grant themselves a scope).

**Post-moderation of a trusted author (4.2).** A trusted author publishes their
own objects right away: `initial_status_for(user)` in
`apps/moderation/services.py` returns `published` when `is_trusted` is set and
`draft` in every other case. Three creation points call it — `_create_photo`
(`apps/photos/views.py`), `team_create` and `event_create`
(`apps/catalog/views.py`); the views no longer write `Status.DRAFT`,
otherwise one path would publish at once and another would not. The function
lives in `moderation`, not in `photos`: the rule is shared by three models,
and 4.3 adds the decision service next to it. **An object published this way
has empty `moderated_by` and `moderated_at`** — no moderator decided, and
`publish()` is not called: it would set a "decision date" without a decision.
The sign is read from the `StatusModel.is_auto_published` property
(`status=published` and an empty `moderated_by`); the moderator letters and the
future queue filter (4.4) branch on it. **The moderator letter is sent in both
cases**, but the text is honest: "published right away: the author is trusted"
instead of "waits for review", otherwise the moderator would look in the queue
for an object that is not there. **The interface texts do not branch on
`is_trusted`:** the cabinets, the forms and `/rules/` talk about selective
review — true for a trusted and a regular author alike. **`is_trusted` gives no
moderator rights and the other way round:** a trusted author gets 404 on
someone else's draft and on editing it, while a moderator or admin without the
flag creates a draft. The two abilities are independent, and the tests keep
them apart so that the rule is not later "simplified" into one check.

**Decision service (4.3).** A moderator decision is `publish_object` /
`hide_object` / `reject_object` / `soft_delete_object` / `restore_object` in
`apps/moderation/services.py`, and the log is written by `log_action()` there.
The four former write points in `apps/core/admin_mixins.py` (`_apply_status`,
`action_soft_delete`, `action_restore`, `merge_view`) now call the service:
the mixin only turns a list action into a call, because its own log write
would become a second rule next to the first one. The service checks the
right through `can_moderate(obj)` and the caller picks the reaction to a
refusal: a batch admin action skips the object and reports the count, while
the rejection page and the queue views return 403. Rejection in the
admin goes through a page with a reason (`admin/.../reject/`) instead of a
silent list action: the author sees the reason, and it is required in both
interfaces. `seed_demo` writes no log — the demo archive holds no moderator
decisions, and entries with a demo moderator would litter the admin.

**Draft queue (4.4).** `/moderation/queue/` is the moderator's working page
from a phone: drafts of their sports, oldest first, 12 per page, two buttons
— "Publish" and "Reject" with a reason. The queue rules live in
`apps/moderation/queue.py`: the model registry holds strings
(`"catalog.Team"`), `pending_queryset()` serves the list and `is_pending()`
serves one object — one rule for both paths, otherwise a draft is visible in
the list but cannot be decided. "Waits for a decision" means `status=draft`,
not deleted, not merged, and for photos also `processing_status=processed`:
a placeholder is not enough to judge, while `failed` and stuck rows are the
superadmin's work in the admin. **A moderator does not decide their own
draft:** `is_own()` keeps it out of the list and returns 404 in
`queue_decide`. A check in the list alone is not enough — the decide address
is guessable by number, and a direct POST would bypass the hidden link.
Someone else publishes it, exactly as for a regular author. **A decision
locks the row** (`select_for_update` inside `transaction.atomic()`): two
moderators may press buttons at the same time, and without the lock the
second would override the first. "Still a draft" is checked by the view, not
by the service: `reject_object` on a published object would return `True`
and reject it again. A `False` answer from the service gives the same
"Already handled" message — a very narrow race must not look like success.
**An empty scope shows a notice,** not an empty page: "No sports are
assigned to you" is more honest than "all handled". The forms work without
JavaScript: "Reject" opens a `<details>` element instead of a modal. The
queue link sits in the user menu for moderators only, without a counter
(a count on every page is an extra query).

**Reports (4.6).** `/moderation/reports/` handles reports from a phone: a
report about rights or privacy must not wait until the moderator reaches a
computer. The rules live in `apps/moderation/reports.py`: `open_reports()`
for the list and `is_open()` for one object — one rule for both paths,
otherwise a report is visible in the list but cannot be decided. Open means
`new` and `in_review`, newest first (unlike the draft queue, where the oldest
matters more), 20 per page. **A report without a sport is visible to every
moderator:** `Q(sport__isnull=True) | Q(sport_id__in=...)`, because
`can_moderate` answers "yes" for an object without a sport and the list
filter must match it; otherwise such a report would open by a direct link
but get lost in the list. **A moderator does not handle their own report:**
`is_own_report()` keeps it out of the list (`Q(reporter__isnull=True) |
~Q(reporter=user)`, or an anonymous report would vanish because a comparison
with `NULL` is never true) and returns 404 in `report_decide`; the check runs
**before** `is_open`, or their own resolved report would answer "Already
handled" and hint that the address exists. **A report decision goes into the
log for the report**, with two types (`report_resolved`, `report_rejected`),
not for the object: handling a report does not change the object — the
moderator decides whether the claim is fair, while hiding and editing the
object stay separate actions. `take_report` writes no log: "taken in work" is
a service step, and its trace stays in the report history. The decision text
is required and checked in the service (`ValueError` on a blank text), and the
form checks the same in advance. A decision locks the row
(`select_for_update` inside `transaction.atomic()`), "still open" is checked
by the view, and a `False` answer from the service gives "Already handled" —
the same three layers as in the queue. The card is the `ReportCard` dataclass
with ready fields, and targets are loaded in batches by `content_type_id`, so
the query count does not grow with the page. There is one POST address with an
`action` field (`take` / `resolve` / `reject`): a report decision is one event
with three outcomes.

**Mail (5.1).** Receiving and sending are split: VK WorkSpace takes incoming
mail (MX on `emx.mail.ru`, mailbox `info@sportmemo.ru`), Yandex Cloud Postbox
sends it (`postbox.cloud.yandex.net:465`, `EMAIL_USE_SSL=True`). Postbox takes
no incoming mail at all — its instructions have no MX records. So
`DEFAULT_FROM_EMAIL` and the reply address are the same: `SportMemo
<info@sportmemo.ru>`; the `noreply@` mailbox does not exist, and a reply to any
letter reaches a live mailbox. **A report author learns the decision by
letter:** `notify_reporter_decision()` (`apps/moderation/emails.py`) takes the
decision text and the object title, `enqueue_report_decision_email()` queues the
task, and the call from `resolve_report` / `reject_report` goes through
`transaction.on_commit` — `report_decide` holds `select_for_update`, and an SMTP
connection must not hold the row lock. An anonymous report and an inactive
account get no letter: after anonymisation (5.6) the address becomes
`deleted-…@invalid`. **A line for anonymous users** sits on the report form and
in the message after sending: they can only be answered at
`settings.SPORTMEMO_CONTACT_EMAIL` (`CONTACT_EMAIL` in env). **Mail check is
`manage.py mail_check`:** it prints the settings (the password is never printed)
and sends a test letter to a given address; an error becomes `CommandError`, not
a traceback. **A live send in dev needs an explicit `EMAIL_BACKEND`:** with
`DEBUG=True` the default backend is console, so `mail_check` prints console and
the letter goes to the terminal. The line
`EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` in `.env` turns on
real SMTP; staging and production do not need it — with `DEBUG=False` SMTP is
chosen automatically. The DNS zone and its gotchas are in the README section
"Mail and domain". **allauth letters cannot break a request.**
`AccountAdapter.send_mail()` (`apps/accounts/adapters.py`) catches a send error
and logs it: the native allauth `send_mail()` calls `msg.send()` without any
handling, and with `ACCOUNT_EMAIL_VERIFICATION="mandatory"` a login with an
unverified address sends a letter synchronously, so an unreachable SMTP gave a
500 on the login POST (P5-17, found on staging). The rule covers allauth letters
only: project letters go through `apps/core/emails.py`, where error handling
differs on purpose.

### Code rules

- **A trusted author cannot edit a person card with a live owner.**
  `can_edit_person()` (`apps/catalog/person_rules.py`) gives a trusted author
  editing rights only on a published card whose `owner_user` is empty; an
  anonymised or inactive account does not count as an owner. Contributing empty
  fields of a published card stays in `can_contribute_person()` and does not
  depend on this rule. `can_set_avatar()` stays a call to `can_edit_person()`;
  a second copy of the rule would drift.
- **The portrait crop is the separate field `Person.avatar_crop`, not
  `Photo.crop_data`.** `Photo.crop_data` crops the photo itself for the
  gallery, `display` and `og:image`; the card display is a square cut from
  the `display` of the main photo in `display` coordinates (the `crop_data`
  version 1 format, an empty dict means a centered square). The derived
  `Person.avatar_preview` (600×600 JPEG, `AVATAR_PREVIEW_SIZE`) lives in the
  public `default` storage and is rebuilt by `apps/catalog/avatars.py`. The
  crop page `/people/<slug>/avatar/` (Cropper.js, `aspectRatio: 1`) serves
  only `display`; the original is never shown. Saving the crop pins the
  fallback photo as `Person.avatar`, changing the main photo and
  `Photo.merge_into` reset the crop, and `process_photo` plus the
  `people_avatars` command rebuild previews. The view builds the photo
  choice list from `visible_photos()` in `PHOTO_ORDERING`; the template
  prints ready data (`photo_options`: `photo`, `is_current`, `caption`),
  and thumbnails are `thumbnail` only, not `display` and not the original.
- **The main photo fallback lives in `apps/catalog/person_hero.py`:**
  a visible `avatar` → the first visible photo with a single mark of the
  person → the first visible photo. A single photo is preferred because the
  center of a group shot is often another person and the card cuts a square
  from the center; the portrait crop does not replace this preference. The
  person page, the "this is me" claim and the crop page call the same function.
- Models with `deleted_at` must have both `objects` (everything, including deleted rows) and `public`
  (deleted excluded). Public queries go through `public` only.
- Fields with `auto_now_add` cannot be populated from JSON fixtures — seed data belongs in a data
  migration.
- New FK fields pointing at `User` in `catalog`/`photos` create no cycle: `accounts` migrates
  first, and reverse links into `catalog` go into a separate migration (`accounts/0002_...`).
- Demo data is created by the `seed_demo` command (`make seed-demo`) and marked with
  `attributes={"demo": true}`; `make seed-demo-flush` removes it. This is a development tool:
  demo data is never moved to production, and the deploy checklist includes "do not move demo
  data".
- Public pages return published, non-deleted objects only: `Model.public.published()`.
  Drafts never appear on any public page.
- A new public page takes its queryset from `apps/core/shortcuts.py` instead of building the
  `public.published()` chain by hand: the filtering rule must live in one place.
- **The `/about/` page is the only place that asks for support.** The link sits in the
  footer, there are no banners on the home page. A contribution is voluntary, not
  refundable, does not affect moderation and gives no rights to photos. The word
  "sponsor" is not used; acknowledgements are added by hand in the template, only with
  written consent, and anonymity is an equal option. No `Supporter` model is created
  while there are fewer than ten acknowledgements.
- **Pure photo-processing functions live in `apps/photos/processing.py`** and do not import
  models, storage settings or Celery: PIL in → PIL out. The pipeline and field writes live in
  `apps/photos/services.py`. There must be no second implementation: the backfill command and
  the worker call the same `process_photo()`.
- **The order of operations is fixed:** `exif_transpose` → user rotation → crop → `display`
  preparation. Crop coordinates arrive in the "what the user sees" system (after EXIF
  orientation); applied to raw pixels they would cut the wrong area.
- **`display` is the only source of previews.** `thumbnail` and `preview` are `ImageSpecField`
  with `source="display"`. Falling back to `original` is forbidden in previews, in `og:image`
  and in JSON-LD: the original keeps EXIF and GPS. A photo without `display` shows a
  placeholder.
- **`Photo.rights_confirmed` does not affect visibility.** The author is responsible for
  rights, not the server (decision 2.1); the field is a historical flag for the admin. A photo
  is visible by `published` status and the absence of `deleted_at`.
- **The photo source is asked from the author with two simple fields.**
  `Photo.source_origin` (five choices; an empty string means "not specified", which is a
  separate state from `unknown`) and `Photo.source_note` (a clarification). `Source` is the
  moderator's reference list: it is **never created automatically** from the text the author
  typed. Otherwise the list would become a dump with one record per photo, and "Советский
  спорт" and "советский спорт 1994" would be two records. The display rule is
  `source_display()` in `apps/photos/source.py`: the template prints ready strings, and a
  linked `Source` gives `None` (the detailed block is printed by the template itself).
- **The personal archive owner's name is not copied into text.** With
  `source_origin=personal` the caption comes from `photo.uploaded_by.display_name`; after
  account anonymisation (P5-12) `uploaded_by` is empty and the neutral "From the author's
  personal archive" is shown. A name stored in `source_note` would outlive the account, and
  that would be a leak. The hint for a new photo comes from `recent_source()` — the latest
  photo of the same author, not of the current user: a moderator edits someone else's photo
  and must not get their own source.
- **The people block lives both on `/photos/<pk>/edit/` and on
  `/photos/<pk>/contribute/`.** The full details edit stays with the author and a
  moderator, while the contribution is open to any signed-in user for a published photo.
  The public photo page keeps the plain list of people and a "Know who is here?" link for
  signed-in users; there are no decision buttons there, so the invariant "no moderation
  buttons on public pages" holds.
- **Any signed-in user can add an existing person to a published photo; removal is
  allowed for the author, a moderator or a trusted author.** The rights differ on purpose:
  the knowledge "this is Petrov" often belongs to another person, while a wrong tag is
  fixed by someone trusted. The object for adding comes from
  `_get_contributable_photo_or_404()` (`can_contribute_photo`), for removal from
  `_get_removable_photo_or_404()`. Strangers get **404, not 403**: we do not reveal the
  existence of someone else's draft, the same rule as for editing.
- **Removal is checked by `can_remove_person()` next to `can_edit_photo()`**
  (`apps/photos/services.py`): a trusted author removes a tag from a published photo but
  does not get the full edit of someone else's details. `can_edit_photo()` must not be
  widened: the two abilities are independent, like `is_trusted` and `is_moderator`, and a
  shared right would open the details form to a trusted author.
- **A new person from an ordinary user is saved as `draft`; the birth year decides the
  name visibility; the policy is decided by `person_creation_policy()` in `people.py`,
  not by the form.** A privileged user (author, moderator of the sport, trusted author)
  takes the status from `initial_status_for()` and the visibility from the form; everyone
  else gets a draft, and `full` from a forged POST is overwritten. For a contributor, a
  provably adult birth year (`is_adult_birth_year()`) opens the surname at once; otherwise
  the name stays "first name only". The status is `draft` in both cases: the year is the
  contributor's claim, not a document, and the moderator publishes with one click
  (option A, 2026-12-05). The form, the creation service and the template ask one
  function: a second copy of the rule would drift.
- **Adulthood by birth year has a one-year margin.** `is_adult_birth_year()` treats a
  person as adult only when `birth_year <= current year − 18 − 1`: there is no birth date,
  so "turned 18" is provable only from the age of nineteen. The birth year is optional;
  an empty or future year gives "first name only". The threshold and the margin are the
  `ADULT_AGE` and `ADULT_BIRTH_YEAR_MARGIN` constants next to `MAX_PHOTO_PEOPLE`.
- **People forms return to the source page, and `return_page` is a hint, not a right.**
  `_people_return_page()` (`apps/photos/views.py`) checks the right again: a contributor
  with a forged `return_page=edit` gets `contribute.html`, not someone else's details
  form. An invalid form answers 400 on the same page the person came from, so an error in
  a name does not look like a lost photo.
- **Person search for tagging goes by `first_name` always, and by last name, middle name and
  name variants only with `name_visibility=full`.** `display_name` is never searched and a
  hidden name is excluded from the queryset entirely. The rule lives in `_visible_persons()`
  and `_match_q()` (`apps/photos/people.py`) and is shared by the `<datalist>` hint and the
  resolution: if they diverged, the hint would offer a person the resolution cannot find.
  Comparison is `icontains`, not trigrams: the form must work on SQLite too.
- **`PersonName` is filled when a person is created from the form.** The "as written in the
  album" field (`alias`) becomes an `alt_spelling` name variant, otherwise "Алеша Петров"
  and "Алексей Петров" never find each other in search or in trigrams. An empty value and a
  value equal to the full name are not written: a junk variant would block merging.
- **A created person gets the status and visibility from
  `person_creation_policy()` and `created_by=user`.** A trusted author publishes at once,
  everyone else waits for a moderator: the people queue is `/moderation/people/` (3.10).
  In the interface a draft is labelled with its status (`get_status_display`) and printed
  without a link; a rejected person shows the reason next to the name.
- **A photo tag is not a content entity.** `PhotoPerson` is removed physically: it has no
  `deleted_at`, and soft delete in this project covers objects with `deleted_at`
  (invariant 9). "Who removed it and when" stays in `HistoricalRecords`.
- **A photo tag has a team — `PhotoPerson.team`.** Empty means the main team of the photo
  (`Photo.team`), an explicit value means a team chosen from the photo teams. The main
  team is always stored as `NULL`: the read rule is `effective_team` / `effective_team_id`,
  and writing normalizes through `normalize_person_team()` (`apps/photos/people.py`),
  where a foreign team raises `ValueError`; `PhotoPerson.clean()` repeats the check for
  the admin. The invariant "the effective team of a tag is always among the photo teams"
  is held by `remove_team()` (tags of the removed team become `NULL`),
  `set_primary_team()` / `replace_primary()` (old `NULL` tags are pinned to the previous
  main team, tags of the new main team become `NULL`), photo merges and
  `merge_team_links()`. The reset uses `update()` without a history record: it is service
  normalization. A person merge moves the duplicate's team when the target tag has none.
- **A photo confirms a team only by the effective team of the tag.** `person_photo_teams()`,
  `_photo_team_data()` and the `filter_by_team()` filter use `effective_team`, not every
  team on the photo; a role outside `PHOTO_ROLE_TO_MEMBERSHIP_ROLE` (not `player`/`coach`)
  gives no team to the career or to confirmation. The filter directory
  `person_team_choices()` does not walk `PhotoTeam`: an extra team that nobody selected
  is not in it.
- **Person card rights live in `apps/catalog/person_rules.py`.** `can_edit_person()`
  covers the author, a moderator, the owner (`is_person_owner`, `user.person_id ==
  person.pk`) and a trusted user on a published person; `can_contribute_person()` opens
  contribution to any signed-in user on a published person, `can_change_visibility()` is
  for a moderator only, and `can_set_avatar()` is for the author, a moderator and a
  trusted user. The owner and a trusted user do not get moderator rights or visibility.
  The shared `get_editable_or_404()` does not fit `Person`: it calls
  `select_related("sport")` and raises `FieldError`; therefore
  `get_editable_person_or_404()`, `get_contributable_person_or_404()` and
  `get_avatar_person_or_404()` stand next to it. Strangers get **404, not 403**, the same
  rule as for a team and a photo.
- **`Person.save()` recalculates `display_name` only when it is empty or equals the
  previous full name.** Otherwise a last name added later would not appear on the site,
  and a manual value from the admin would be overwritten on every save. Public markup
  still uses `public_name`, not `display_name`.
- **Person memberships are deduplicated by `add_membership()` (`person_teams.py`), not by
  the database.** In PostgreSQL `NULL` does not equal `NULL`, and the `UniqueConstraint`
  does not hold memberships without a year; a second copy of the rule in a view would
  diverge from the first. `MAX_PERSON_MEMBERSHIPS` is checked by the service, and the form
  shows the limit in advance. "Another team" (not on the person's photos) is full editing
  only: a photo does not confirm it. Only `player` and `coach` marks become memberships:
  an umpire, a spectator and a photographer are not team members.
- **`TeamMembership.years_label` for one year returns "in 1994"**, not "1994 — 1994":
  a person reads the caption, and a repeated year looks like an error.
- **The position normalization rule lives in one place: `apps/catalog/positions.py`.**
  The model, membership services, form and admin take it from there; templates and the
  model do not split the string themselves. The model returns a ready label
  `TeamMembership.positions_label`, and the team roster prints
  `membership.positions_label`. `MAX_POSITION_LENGTH = 200` (migration `catalog/0005`,
  metadata and length only) lives there too: the model takes it for `max_length`, and
  `positions_label()` drops positions from the end until the string fits, so no
  `DataError` comes from the database. The module imports only `gettext`, otherwise the
  model would get a cycle with `person_teams`.
- **Editing a mark's role and position is `can_edit_photo_person()` next to
  `can_remove_person()`** (`apps/photos/services.py`): the person who added it, the photo
  author, a moderator of the sport area and a trusted user on a published photo.
  `can_edit_photo()` is not extended: a trusted user gets a narrow action, not someone
  else's metadata form.
- **A person's main photo must be a `Photo.public` record where the person is marked.**
  The view checks this after the `can_set_avatar()` right: a deleted or merged photo does
  not enter the showcase, and a stranger's face on the card would be an error. An
  unpublished draft is allowed to the author — the page falls back to the first visible
  photo.
- **Contributing to a card does not change the publication status and does not reset
  `moderated_*`.** It is a contribution, not a moderator decision; `simple_history` writes
  the history, the existing signal recalculates the search index, and an open correction is
  closed by `resolve_author_reports()`.
- **The main team lives in `Photo.team`, extra teams live in `PhotoTeam` through
  `Photo.extra_teams`.** `PhotoTeam` follows `PhotoPerson`: `added_by`, `added_at`,
  `HistoricalRecords`, physical removal (`deleted_at` is absent on the link). There is no
  single list field: a second team must be found by filters, appear on the team page, in
  the counter and in search, and text in a caption gives none of that.
- **The rule "which teams are on the photo" lives in `apps/photos/teams.py`**, not in a form
  or a view: `MAX_PHOTO_TEAMS = 4`, `add_team()`, `remove_team()`, `set_primary_team()`,
  `replace_primary()`. The main team is never one of the extra teams, and extra teams
  without a main team are not allowed; the database cannot express this, because the
  comparison is against a column of another table.
- **There are two rights for teams, and they differ.** `can_add_team()` follows
  `can_contribute_photo()`: any signed-in user adds a team to a published photo, while a
  draft is open to the author and a moderator. `can_change_teams()` allows the author, a
  moderator of the sport or a trusted author on a published photo. `can_edit_photo()` is not
  widened: a trusted author gets a narrow action, not someone else's details form. Outsiders
  get **404, not 403**, the same rule as for editing.
- **The service checks the limit, not the view.** `add_team()` returns `None` when the team is
  already there, equals the main team or the limit is reached; the template gets a ready
  `teams_limit_reached` flag and replaces the form with a note. A duplicate merge may exceed
  the limit on purpose: losing data is worse than showing a fifth team.
- **Public querysets for a team use both links with `distinct()`:**
  `Q(team=team) | Q(extra_teams=team)`. The counter is `team_photos_count()`
  (`apps/core/shortcuts.py`), the sum of two `Count(..., distinct=True)`: the main and the
  extra set do not overlap, so nothing is counted twice. `photos_count()` for events and
  years does not change.
- **`with_people_flag()` prefetches `photo_teams__team`.** Otherwise `teams_summary` runs a
  query per card: the function prepares card data, not just the people flag.
- **A merge moves `PhotoTeam` links with deduplication instead of losing them.** The main team
  of a source goes to the extra teams when the target already has another main team; when
  teams merge, links where `target` just became the main team are deleted, otherwise one team
  would be both main and extra.
- **Search indexes team and event names** (`_photo_text()`); the public queryset filters
  drafts out, as it does for the caption, and reindexing prefetches `photo_teams__team` and
  `event`.
- **EXIF is stored by allow-list** (`apps/photos/exif.py`); the GPS IFD is never read.
  `Artist` and `Copyright` stay as a hint for the moderator. The year from `DateTimeOriginal`
  is a form value only, never written to the database on its own.
- **`Photo.original` and `Photo.processed` live in `storages["originals"]`**, every other
  file (display, previews, `Team.logo`) lives in `default`. One rule per model: the bucket is
  chosen by `storage=originals_storage` on the field, never by a view. A second place that
  picks a storage would drift from the first, and an original would land in the public bucket.
- **URL signing is set in the alias `OPTIONS`, not in a global setting.** `default` uses
  `querystring_auth=False` (a stable address for `og:image` and caches), `originals` uses
  `querystring_auth=True` with a one-hour lifetime. `AWS_QUERYSTRING_AUTH` is gone on purpose:
  a wrong value would sign previews and make originals public.
- **Previews are built when `display` is saved** (`Optimistic`), not by a HEAD request to S3
  on every view. The trade-off: a lost preview does not come back by itself, `manage.py
  photos_previews` rebuilds it. The stock `generateimages` does not work here: it calls
  `generate()` without `force`.
- **A crop is `crop_data`, not a new file.** Garbage in the data (not a dict, unknown version,
  coordinates outside the image, a crop smaller than 100 px) is treated as "no crop" with a
  log warning: the service must not crash on browser input.
- **Crop coordinates live in the "as a person sees it" system and in the full frame size.**
  Not in the size of the browser canvas and not in the size of the working copy: otherwise a
  change of `CROP_CANVAS_MAX_SIDE` or `WORK_COPY_MAX_SIDE` would move every saved crop. The
  server scales them to the working copy (`scale_crop_data()`, factor is
  `working_width / source_width`) inside `process_photo()`.
- **The rule for "what counts as a crop" lives in `normalize_crop_data()`**
  (`apps/photos/processing.py`): type and version check, conversion to `int`, angle
  normalization, clamping to the frame, `MIN_CROP_SIDE`. The form and the service call it
  instead of checking fields on their own: otherwise the form would accept a crop that the
  service silently drops.
- **`crop_data` is edited only on step 1** (`/photos/upload/`). Re-cropping an uploaded photo
  needs the original to be sent to the browser, and the original is not sent to anyone — that
  is P3-18. Editing details on step 2 does not touch the crop.
- **The browser normalizes EXIF with `createImageBitmap`, not with Cropper.** The cropper's
  `checkOrientation` is off: the browser has already turned the image, and a second
  normalization would turn it again and move the coordinates by 90°. The browser and the
  server share one coordinate system — "as a person sees it".
- **The admin crop frame is turned back before it is drawn.** `crop_overlay` shows the
  original, which is turned by EXIF only, while `crop_data` keeps the frame of the turned
  image. A mirrored orientation (2/4/5/7) adds a note about imprecision: a mirror cannot be
  shown with percentages.
- **A processing error never escapes:** `processing_status=failed` plus a short text in
  `processing_error`, the stack goes to the log. Otherwise one broken file would stop the whole
  backfill.
- **The status of a new object is decided by `initial_status_for(user)`
  (`apps/moderation/services.py`)**, and by nothing else: the three creation points
  (photo, team, event) live in two apps, and if the rule spread over the views, one path
  would publish at once and the other would not. A trusted author (`is_trusted`) gets
  `published`, everyone else gets `draft`; the sport takes no part in the rule, trust is
  given to a person.
- **`moderated_by IS NULL` with `published` means published without review.** The sign
  is read through the `StatusModel.is_auto_published` property, not by comparing
  statuses in templates: the moderator letters and the queue filter branch on it.
  `publish()` is not called on creation — it would set a decision date for a decision
  that never happened.
- **`is_trusted` gives no moderator rights and the other way round.** A trusted author
  publishes their own objects right away, but does not see or edit someone else's draft
  (404); a moderator or admin without the flag creates a draft. The two abilities are
  independent, and the rule must not be simplified into one check.
- **Editing photo details is allowed by `can_edit_photo(user, photo)`**
  (`apps/photos/services.py`), not by the view: the author (`uploaded_by`) or a moderator,
  with the object taken from `Photo.public`. Everyone else gets **404, not 403**: the
  existence of someone else's draft must not leak, the same rule as `can_edit` in the catalog.
  A deleted photo is edited by nobody, the author included. Editing a published photo
  **does not reset its status** (P3-14): the history log is the audit trail, and the moderator
  checks relevance and readability of the shot, not the text: incompleteness is not a reason
  to reject.
- **Any signed-in user may add an empty field of a published photo; only the
  author, a moderator or a trusted author may change a filled one** (through
  `/photos/<pk>/edit/`). The knowledge "this is Dynamo, 1994" often belongs to
  another person, not to the one who uploaded the album: without this the archive
  stays under-described and the owner becomes a data entry operator.
- **The right to add is checked by `can_contribute_photo(user, photo)`**
  (`apps/photos/services.py`) next to `can_edit_photo`: a published photo — any
  signed-in user, a draft — the author and moderators, an anonymous user — never.
  The object comes from `Photo.public`, and strangers get **404, not 403**. An own
  check in the view would be a second rule next to the first.
- **`PhotoContributeForm` shows and accepts only empty fields.** A filled field is
  removed from `self.fields` in `__init__`, and `clean()` compares it with a fresh
  value from the database and drops it: a forged POST does not overwrite someone
  else's edit made while the page was open. `save()` writes through
  `update_fields`, so history gets one record and `updated_at` is not moved for
  nothing. An own `save()` is needed because the parent writes `team`/`event` from
  `cleaned_data`, and for an absent field that is `None` — otherwise the form
  would detach the team.
- **The incompleteness rule lives in `apps/photos/completeness.py`:**
  `missing_items(photo, has_people=…)`, `empty_fields_q()`, `incomplete_q()`.
  The form, the "What is missing" block and `/photos/identify/` take the answer
  from there: if they diverge, the form would hide a field that the block counts
  as missing, or the other way round. `source_note` without an origin does not
  count as filled: `source_display()` will not show it, and the text would be
  lost.
- **`incomplete_q()` is the SQL copy of `missing_items()`: change one — change
  the other, a consistency test is required.** Empty text in SQL is checked with
  `__regex=r"^\s*$"`, not `=""`, because the Python rule calls `.strip()`. The
  "People on the photo" item adds `has_people=False` in Python and
  `Q(has_people=False)` on the annotation in SQL.
- **The `has_people` annotation comes from `with_people_flag()`**
  (`apps/core/shortcuts.py`). It is not in `visible_photos()`, so counters and
  the sitemap do not pay for a subquery; pages that draw cards add it.
- **The "Help identify" badge means there are no tagged people, not empty
  fields.** Otherwise it would sit on almost the whole archive. The card stays
  a single link: the badge is a `<span>`, there are no nested links. The
  condition is `photo.has_people is False`: without the annotation the badge
  silently does not show, while a false hit on every card would be noticed at
  once.
- **`/photos/identify/` is indexed: the goal of the archive is to be found.**
  Selection and filter live in `apps/photos/identify.py`, an invalid `?team=`
  counts as "filter not applied", and `canonical` is built from the normalized
  query. Ordering and page size are the shared `PHOTO_ORDERING` and
  `PHOTO_PAGE_SIZE`. Pagination keeps `?team=` through `{% querystring %}`;
  there is no separate selection parameter any more.
- **Adding details does not change the publication status and does not reset
  it.** It is a contribution, not a moderator decision: `moderated_by` /
  `moderated_at` are not touched, history is written by `simple_history`, and
  `history_user` is set by the already enabled `HistoryRequestMiddleware`. The
  search index is recomputed by the existing `post_save` signal; the contribution
  has no separate code.
- **The processing task is queued only by `enqueue_photo_processing(photo)`**
  (`apps/photos/tasks.py`): the step 1 view and the admin action "Process again". The view
  does not decide how to queue — otherwise one processing path would be synchronous and the
  other background, and behaviour would depend on where the request came from.
- **Only `StorageUnavailable` is worth retrying** — temporary unavailability of the storage
  (MinIO/S3). A broken file or too many pixels will not change on a retry, so they go straight
  to `failed`. An exception never leaves the task: otherwise it would retry forever. Once the
  retries are exhausted the task must call `fail_photo()`, or the photo would stay in
  "Processing" forever.
- **`processing_status=processing` is set at the start of the pipeline** with `update()`,
  not `save()`: without that status a photo would stay in "Processing" even after a worker
  crash, and the service note would write a history record and move `updated_at` (which feeds
  `lastmod` in the sitemap).
- **Step 2 does not recompute `display`:** title, year and links do not change the picture.
  The crop is edited only on step 1, so the processing task still owns the recompute, never
  the view.
- **EXIF is read on the server at upload** (`PhotoFileForm` → `extract_exif()`, the file is
  already opened and decoded), not in the browser: there is no second EXIF parser in the
  project. The year from it only fills the field `initial`, never the database.
- **Upload limits are constants in `apps/photos/processing.py`** (`MAX_UPLOAD_BYTES`,
  `MIN_SIDE_PX`, `MAX_SIDE_PX`, `ALLOWED_UPLOAD_FORMATS`): the form checks them and the worker
  will, so there must be no second set of numbers. Rules that need the model
  (`DAILY_UPLOAD_LIMIT`, `uploads_today()`, `upload_limit_reached()`, `resolve_by_name()`)
  live in the service.
- **The daily quota is a rolling 24 hours over the default manager.** "Per day" for a person
  means "over the last day", and a photo deleted by a moderator does not give the quota back:
  otherwise the limit could be bypassed by deleting.
- **The cabinet badge state is computed by the model** (`Photo.upload_state`,
  `upload_state_label`), not by the template: deletion is a `deleted_at` flag, not a
  publication status, and the order of checks (deleted → failed → processing → published →
  hidden → rejected → review) must live in one place. The template prints a ready label.
- **`cabinet_removed_at` belongs to the cabinet, `deleted_at` is a moderator decision.**
  They must not be mixed: `Photo.public`, `can_edit_photo`, `get_visible_or_404` and the
  `ModerationAction` log all depend on `deleted_at`, and an author flag there would make
  list removal indistinguishable from hiding. The author sets only `cabinet_removed_at`;
  the `photos` views never write `deleted_at`. The name carries `cabinet_` because `hidden`
  is already taken by a moderation status.
- **Tabs, counters and the right live in `apps/photos/cabinet.py`**, not in the template or
  the view: the same `Q` goes into both the queryset and `Count(filter=...)`, so tabs and
  counters cannot drift apart. The template compares nothing with `request.GET` and does not
  decide whether `?tab=` is valid (an invalid value means "All", as in the catalog filters).
  The state layout agrees with `Photo.upload_state`; "Not published" is the complement
  of the other two tabs rather than a list of statuses, otherwise the tabs would not add up
  to "All".
- **Three words mean three different things: "published", "in the list", "archive".**
  "Published" is about being visible to everyone (`status=published`); "in the list" is about
  the author cabinet; "archive" is only the whole project ("SportMemo public archive",
  "Search the archive", "years in the archive"). "Archive" is never a synonym for
  "published": the tab "In the archive" read like "archived, not published" — the opposite
  of what it meant, and "the photo stays in the archive" was plainly false for a rejected
  photo.
- **Only the author removes and restores** (`can_manage_cabinet`); a moderator cannot:
  another person's cabinet is not their business and removal is not a moderation decision.
  Strangers get **404**, not 403 — the same rule as `can_edit_photo`. The object comes from
  `Photo.objects`, not `Photo.public`: a photo hidden by a moderator must be removable too,
  since it is the one that clutters the list most.
- **Removal from the list does not give the quota back and does not change the public
  output.** `uploads_today()` counts `Photo.objects` without looking at
  `cabinet_removed_at`, and a published removed photo stays published and opens by
  link. A card gets a link only when `photo.is_page_available`: a photo deleted by a
  moderator returns 404 even for the author, while a merged duplicate returns 301 to the
  canonical photo and the link works.
- **Cabinet POST actions go through `post_action(fallback)`** (`apps/core/auth.py`), and the
  return address is built by `safe_next()`: a private open-redirect check in
  `photos/views.py` would be a third rule next to `post_action` and the moderation
  `_safe_next()`.
- **A typed team or event name is resolved by the service** (`resolve_by_name()`), not by the
  form: one rule for the upload form and for the future photo edit. An ambiguous name is not
  guessed — the user gets an error and clarifies the city.
- **Similar photo search lives in `apps/photos/similar.py`**: candidate selection, thresholds,
  ranking and labels are in one place, and the template gets a ready list without comparing
  numbers. `similar_photos()` is the only entry point: the admin page and the future upload
  check use it, and there must be no second implementation of the selection.
- **Distance is a hint, not a verdict.** A person decides "duplicate or not" (invariant 5):
  the similar page shows the distance and the candidate status and changes nothing by
  itself. The merge is started by the "Merge into this photo" button in the candidate row —
  a plain POST form — and `ModerationAction(MERGE)` records the admin action, not the view.
- **Merge candidates live in `merge_candidates(queryset, sources)`**
  (`MergeActionsMixin`): by default not merged and not deleted, and `PhotoAdmin` narrows
  them to the sport of the sources. The same queryset validates the POST — otherwise a
  forged request would bypass the filter.
- **`hamming_distance()` returns "infinitely far" for hashes of different length** (the bit
  length of the longer hash), not a random number: XOR over a 16-character and a 64-character
  hash gives garbage. That is why a change of the hash algorithm or its bit length requires
  `manage.py photos_backfill --rehash`; otherwise no older photo finds a duplicate. Candidates
  with a hash of a foreign length are dropped from the queryset before the calculation.
- **Candidate selection is narrowed before the calculation** (same sport, not deleted, not the
  photo itself, hash of the right length, year ±5 plus photos without a year) and capped by
  `CANDIDATE_POOL_LIMIT`: the Hamming distance cannot be expressed in SQL, and pulling the
  whole archive into memory is not an option. `Photo.public` is not used here: a draft is a
  valid candidate, visibility belongs to public output, not to moderation.
- List filters live in `apps/catalog/filters.py`, not in templates and not in views: option
  lookups, parameter parsing and the `canonical` address live in one place, and the template
  gets a ready panel. An invalid parameter value counts as "filter not applied".
- A link to an unpublished object is never created: check `is_published` before the link,
  otherwise render the name as plain text. A draft must not leak through a direct link or
  reach a search engine index. The exception is a draft person the viewer can already open:
  `can_view_person()` (`person_rules.py`) mirrors the `get_visible_or_404()` condition (author
  and moderator), and the "People on photo" block on edit, contribute and photo pages prints
  the ready `linked_person_ids` set. No link to a foreign draft appears: it would lead a
  stranger to a 404; hidden and rejected cards stay plain text.
- People in public context are rendered through `Person.public_name`, and a team roster is
  filtered by `Person.public.published()`: a draft person never appears publicly, even when
  listed in a team. The publicity filter runs before the year filter and before the preview slice.
- The name privacy rule lives in the view, not in the template: name variants (`PersonName`)
  go into the context only when `Person.is_full_name_public` is true. A template change must
  not be able to reveal a hidden last name.
- The roster filter lives in the URL (`?year=1994`) and works as a plain GET form without
  JavaScript. An unknown or non-numeric year is treated as "no filter": a typo in a link must
  not produce an empty page.
- `display_name` never reaches public markup — `public_name` does: `Person.save()` fills
  `display_name` with the full name, last name included. A page that needs the full name on
  purpose must ask for it explicitly.
- The main photo of the person page follows one rule: the avatar when it is visible, otherwise
  the first visible photo. Visibility is checked through `Photo.is_public`, not by comparing
  statuses inside a template.
- The photo counter in team and event cards comes from the shared `photos_count()` annotation
  (`apps/core/shortcuts.py`): a local copy would drift from the counter on another page.
- Slugs are Cyrillic, so routes built on `SlugModel` use the `uslug` converter
  (`apps/core/converters.py`) instead of the stock `<slug:...>`. The `QueryDict` for gallery
  links is built from a dict, not from a string: Cyrillic and `&` inside a slug would break
  the URL.
- The view counter of a photo grows with `QuerySet.update()` on purpose: `save()` would write
  a history record on every page open and flood the audit log.
- SEO meta tags (`title`, `description`, `canonical`, `og:*`) are built in views through
  `page_meta()` (`apps/core/seo.py`), not in templates: the card image depends on page data,
  and the name privacy rule must live in one place. The partial
  `templates/partials/meta.html` only renders the ready `meta` dict. `noindex` is the default
  of the `seo_meta` context processor for pages that set no `meta` of their own: a new page
  stays out of search engines until its author describes it. The view context overrides the
  processor, so the `meta` dict from `page_meta()` must be complete, never partial.
  `page_meta(..., include_canonical=False)` drops `canonical` (an empty string the
  partial does not render) while `og:url` keeps the current full URL: a page with an
  arbitrary `?q=` needs it, because a canonical would lie while the card link must
  point to the page itself.
- Schema.org markup is built in `apps/core/schema.py`, not in templates, for the same reason
  as meta tags: the name privacy rule and the image choice must live in one place. The
  `{% jsonld %}` tag (`apps/core/templatetags/jsonld.py`) serialises the dict and escapes `<`,
  `>`, `&`, U+2028 and U+2029: without that a name like `</script>` would break the page.
  The partial `templates/partials/jsonld.html` renders the blocks from the `jsonld_blocks`
  context variable; a page without markup never sets it, so the partial stays empty. A `Person`
  is marked up for `full` and `first_name_only`, and has no block for `hidden`: the last name
  must never reach machine-readable data in any variant.
- The sitemap (`apps/core/sitemaps.py`) lists public objects only and takes its queries from
  `apps/core/shortcuts.py` instead of rebuilding `public.published()`: the address list in the
  sitemap and the list on the page must match. The domain for the sitemap and `robots.txt` comes
  from `django.contrib.sites`, not from `request.get_host()`: nginx sits in front of the site,
  so the address would depend on proxy settings. Sitemap route names stay as Django defines
  them — `views.index` builds section links from those names, and renaming them would produce
  broken links. `i18n = False` is required: URLs have no language prefix, and `i18n = True`
  would duplicate every address once per language in `LANGUAGES`.
- Django serves `/robots.txt` and `/sitemap.xml`, not nginx: the sitemap address and the list
  of closed sections must live next to the code and go into the repository. `robots.txt` is
  a polite request, not protection; drafts are protected by `get_visible_or_404`, which returns
  404 to outsiders.
- UI strings go through `gettext` only. Run `make i18n` after adding strings. `makemessages`
  marks new strings as `fuzzy` when it finds a similar old one, and `msgfmt` skips fuzzy
  entries — check the fuzzy blocks after extraction and clear the flags.
- Template comments use `{% comment %}...{% endcomment %}` only. Django's `{# ... #}` works
  within a **single line**: a closing `#}` on the next line is not recognised, and the comment
  text leaks into the HTML.
- `django-imagekit` caches the fact that a thumbnail exists in the Django cache. In tests each
  test has its own `MEDIA_ROOT`, so `tests/conftest.py` has a `cleared_cache` fixture; without
  it thumbnail tests fail while reading a file from another test.
- The search index is a derived field, and code keeps it up to date: signals
  (`apps/search/signals.py`) on object save, and the `make search-reindex` command for a full
  pass. Write through `queryset.update()`, not `save()`: `save()` would add a row to
  `django-simple-history` and move `updated_at` (which feeds `lastmod` in the sitemap)
  on every reindex.
- One function, `build_search_text()` (`apps/search/indexing.py`), builds the indexed text:
  the name privacy rule must live in one place. With `first_name_only` the middle name,
  last name and name variants stay out of the text (`public_name`, `first_name`, `bio`
  remain); with `hidden` the text is empty; `display_name` is never indexed. The initial
  of the last name does not work in the index: PostgreSQL drops single-letter tokens.
  The trigram index keeps the raw fields, so hiding there is done by the query filter:
  public search results must go through `public.published()` and respect
  `name_visibility`.
- Drafts are indexed as usual: publication is filtered by
  the queryset, not by the index. Reindexing on every status change would mean extra writes.
- User input is turned into a query by `build_search_query()`: words are cleaned with a
  regular expression (`&`, `|`, `!`, `:` are part of the `tsquery` language), and each word
  gets a `:*` prefix. Without the prefix a partial word does not match: the Russian
  dictionary reduces "Громовцы" to "громовц" while the query "гром" becomes "гром".
- Index fields live in the `catalog` and `photos` models, not in `apps/search`: `makemigrations`
  writes `AddField` only into the app that owns the model. The `search` app owns the `pg_trgm`
  extension, text building, signals and the reindex command.
- Search works on PostgreSQL only (`tsvector`, `pg_trgm`); search tests are marked with
  a vendor `skipif`. `CREATE EXTENSION` needs superuser rights — on the production server it is
  a separate line in the deploy checklist.
- The search page lives in `apps/search` (`search:index`), not in `core`: `core` is the bottom
  layer in this project, and a link from it to catalog models would create a reverse dependency.
  The result set is built by `apps/search/services.py` (`search_page()`, `suggestions()`), and
  the view only parses the input: `SearchGroup` knows the card template name, so the group
  partial does not branch by object type, and `Suggestion` carries a ready label, URL and kind —
  the template never learns which model a suggestion came from.
- Search is a public result set: a draft is shown to nobody, not even to its author or
  a moderator. `get_visible_or_404` is not used here: the author would see a draft on a random
  query and would not understand why others cannot.
- Suggestions ("did you mean") compare safe fields only: name and city for a team and an event;
  for a person `first_name` always, while `last_name` and name variants (`PersonName.value`)
  are compared only when `name_visibility=full` (a `Case/When` condition, not a filter:
  a `first_name_only` person must stay in the suggestions by first name), and people with
  a hidden name are excluded at all. The trigram index keeps the raw last name, so the rule
  lives in `services.py` and is covered by tests.
- Suggestions are computed only when the whole result set is empty: trigram queries cost more
  than full-text ones and are useless once something is found. Non-empty input that leaves no
  words (`!!!`) gives "nothing found" without the suggestion block — there is nothing to compare
  by trigrams. Input is cut to `MAX_QUERY_LENGTH` (100) before the `tsquery` is built.
- The results page is closed to indexing (`noindex, follow`): addresses with an arbitrary query
  must not appear in search engines, while the found cards still lead to real archive pages.
  Search cards are reused as they are; for people a new
  `templates/catalog/partials/person_card.html` uses the shared `.entity-card` style and never
  renders `display_name` — only `public_name`.
- A result group shows up to `GROUP_LIMIT` (20) cards plus the total counter; when the group is
  cut, the note "Showing the first N of M" appears under the grid. There is no pagination on the
  results page: it is an overview, not a list.
- Account pages are styled through the layout and elements, not by copying templates: every
  extra copied file is one more place to fix when the package updates. Write an own template
  only where the text must be ours.
- **The moderator scope is checked by `User.can_moderate(obj)` only.** The object page
  (`get_visible_or_404`), the team and event edit form (`can_edit`) and the photo edit form
  (`can_edit_photo`) ask it instead of the role directly: three own copies of the rule would
  drift apart, and one path would open a foreign draft. `can_moderate(None)` answers "is a
  moderator at all"; `obj` is any object with `sport_id`, and its type is not checked, otherwise
  `accounts` would pull in `catalog` and `photos`.
- **`User.is_moderator` is a "role without scope".** It is not used for access (the profile shows
  the "Role" row by it); the scope lives in `moderated_sports`, not in the property.
- **An empty `moderated_sports` means the moderator sees nothing of other authors.** Their own
  objects they see as the author (`created_by` / `uploaded_by`), and the author right is checked
  **before** the scope: a person always sees and edits their own. An error towards "does not see"
  is fixed by a click in the admin, an error towards "sees everything" is a leak of a foreign
  draft.
- **An object without a sport is open to every moderator.** `Person` has no sport in the schema
  (invariant 1): a person can be in baseball and in softball, and inventing a scope for them
  would break the invariant.
- **`Report.sport` is a denormalisation.** A report is linked to its target through a generic FK,
  so the scope cannot filter it in SQL otherwise; the field is filled from the target when the
  report is submitted. Known limitation: if a superuser changes the sport of an object, the old
  report stays in the previous scope. Not guarded in code — the operation is manual and rare, and
  a signal would add a write to every object save.
- **Moderator emails go by the sport of the object** (`moderator_emails(sport=...)`).
  Administrators and superusers always get them: otherwise they would not learn about a problem
  in another scope. `sport=None` means everyone, and that is the right outcome for an object
  without a sport.
- **Moderators learn about new objects from the daily digest, and about reports immediately.**
  `apps/moderation/digest.py` builds the letter from the same functions as the pages
  (`pending_queryset()`, `pending_people()`, `open_reports()`), so the letter and the queue
  cannot diverge. Own objects and foreign scopes never enter the letter, an empty digest is
  not sent, and the schedule comes from a systemd timer (`moderation_digest`), not Celery beat.
  Instant emails about teams, events and resubmitted photos are disabled on purpose: there is
  one queue, and a letter per object only duplicated it.
- **The user section of the admin is open to superusers only.** `role`, `is_trusted` and
  `moderated_sports` are permissions: otherwise a moderator with `is_staff` would grant
  themselves a scope and see foreign drafts. The `accounts/0004` backfill depends on
  `core/0002_seed_sports`: without that dependency a fresh database would give the moderator an
  empty list.
- **Only `log_action()` writes the decision log** (`apps/moderation/services.py`), and a decision
  is made by a service function — `publish_object`, `hide_object`, `reject_object`,
  `soft_delete_object`, `restore_object`. No view or admin code calls
  `ModerationAction.objects.create` itself: a second copy of the rule would drift from the first
  one at the first new action, and invariant 6 ("everything important is logged") would rest on
  discipline. A new moderator action is a new service function, not a write at the call site.
- **The service checks the right to decide**, not the view: `_require_rights` asks
  `user.can_moderate(obj)`. The view and the mixin only pick the reaction to `PermissionDenied` —
  a batch admin action skips the object with a warning, a page and the future queue views return
  403. A separate `is_moderator` check in a view would be a second rule and would bypass the
  sport scope.
- **A rejection reason is required and checked in the service.** `reject_object` without a reason
  raises `ValueError`: the forms check the same in advance, but the admin and the site must answer
  the same way. Other decisions accept `reason=""` — the caller passes the "deleted by a
  moderator" text.
- **A deleted object is not decided**, except by restoring it: `publish_object`, `hide_object`,
  `reject_object` and `soft_delete_object` return `False` on an object with `deleted_at` and
  leave the log alone. A decision about an invisible object would log an action that did not
  happen.
- **A service function returns `bool` instead of raising on "already done".** `False` means the
  object is already in the target state: that is a race between two moderators, not an error, and
  the caller decides what to tell the person (the admin counts by `bool`, the 4.5 queue answers
  "Already processed").
- **`seed_demo` writes no log** and publishes objects through `obj.publish()` directly: the demo
  archive holds no moderator decisions, and entries with a demo moderator would litter the admin.
  Do not "fix" this by inertia.
- **The queue rule lives in `apps/moderation/queue.py`**, not in a view: `pending_queryset()`
  for the list and `is_pending()` for one object are the single point, otherwise a draft becomes
  visible in the queue but impossible to decide. The model registry uses strings
  (`"catalog.Team"`) and `apps.get_model()` inside a function: a module-level model import
  would create a `moderation` → `catalog`/`photos` cycle.
- **A moderator never decides their own draft.** `is_own()` keeps it out of the list and returns
  404 in `queue_decide`. A check in the list is not enough: the decide address is guessable by
  number, and a direct POST would bypass the hidden link. Someone else publishes it, exactly as
  for a regular author.
- **The scope for queries is `User.moderated_sport_ids()`**, for one object it is
  `User.can_moderate(obj)`. No second way to filter by `moderated_sports` may appear in a view:
  `None` (all sports) and `[]` (nothing) are handled in one place, and these rules cannot drift.
- **A decision from the queue locks the row** (`select_for_update` inside `transaction.atomic()`):
  two moderators may press buttons at the same time. "Still a draft" is checked by the view, not
  by the service — `reject_object` on a published object would return `True` and reject it again.
  A `False` answer from the service gives the same "Already handled" message.
- **An empty moderator scope shows a notice, not an empty list.** "No sports are assigned to you"
  is more honest than "all handled": otherwise the person never asks the administrator.
- **The queue forms work without JavaScript.** "Reject" opens a `<details>` element with a reason
  field instead of a Bootstrap modal: a moderator on a phone may be on a slow network.
- **The people queue is separate — `apps/moderation/people.py`.** `Person` has no sport, and
  the shared `QUEUE_MODELS` registry fails on it with `FieldError`; a "model without a sport"
  flag would bring two different cards and a second set of conditions into the shared queue.
  The "waits for a decision" rule lives in `_pending_qs()` and serves both the list and the
  action: if they diverged, a person would be visible in the queue but impossible to decide.
- **People are visible to every moderator.** Invariant 1: a person may play several sports,
  and there is no scope for them and cannot be. The `moderated_sport_ids()` filter does not
  apply here, and the page has no "no sports are assigned to you" notice — it would lie.
- **Another moderator decides on your own person.** `is_own_person()` keeps it out of the list
  and returns 404 in the action; the check runs **before** "still a draft", otherwise your own
  already published person would answer "Already handled" and hint that the address exists.
  The list exclusion is written as `Q(created_by__isnull=True) | ~Q(...)`:
  `exclude(created_by=user)` would drop people without an author too.
- **Publishing people together with the photo is a checkbox, checked by default.**
  `publish_people_for_photo()` loops over `publish_object()` so that every person gets a
  `ModerationAction(PUBLISH)` row: invariant 6 rests on the service, not on a silent status
  write. The loop skips your own people — otherwise the "another moderator decides" rule
  could be bypassed through someone else's photo. People are not touched when the photo
  decision failed or the photo was rejected.
- **The person card prints `public_name` and the surname on a separate line.** At "first name
  only" `public_name` hides the full surname (only its first letter shows), but the moderator
  decides whether to open it and must
  see what is being opened; the page is role-protected and `noindex`. The visibility select
  ("first name only" / "full name", "first name only" by default) lives on the card and applies
  on publish: a new person from a contributor arrives with visibility based on the birth
  year (no year or below the threshold — `first_name_only`), and only a moderator can open
  the surname. Options, labels and the current mark are built in
  `people.py`, and the template compares nothing.
- **The people block on the photo edit page prints the status and the rejection reason.** The
  literal "not published" would lie about a rejected person, and the author needs to read the
  reason. The template compares no statuses: it prints `get_status_display()` and
  `moderation_reason`.
- **The query count does not grow with the page size.** Photos and teams are loaded in a batch,
  and `draft_people_counts()` counts the drafts for the photo cards in one query per page: a
  `Count` per card would add a query for every photo.
- **The report rule lives in `apps/moderation/reports.py`**, not in a view: `open_reports()` for
  the list and `is_open()` for one object are the single point, otherwise a report becomes
  visible in the list but impossible to decide. A second "is the report open" rule in a view
  would drift for the same reason.
- **A report without a sport is visible to every moderator.** The list filter is
  `Q(sport__isnull=True) | Q(sport_id__in=sport_ids)`: `can_moderate` answers "yes" for an
  object without a sport, and without the first half such a report would open by a direct link
  but get lost in the list. A report must not get lost.
- **A moderator never handles their own report.** `is_own_report()` keeps it out of the list and
  returns 404 in `report_decide`. The list exclusion is written as
  `Q(reporter__isnull=True) | ~Q(reporter=user)`: `exclude(reporter=user)` would drop anonymous
  reports too, because a comparison with `NULL` is never true. The check in the action runs
  before `is_open`, or their own resolved report would answer "Already handled" and hint that
  the address exists.
- **A report decision writes the log for the report**, with two types (`report_resolved`,
  `report_rejected`), not for the object. Handling a report does not change the object: the
  moderator decides whether the claim is fair, while hiding and editing the object stay
  separate actions. A `hide`/`publish` entry for an object that did not change would be a lie in
  the log, and invariant 6 requires the log to be true.
- **`take_report` writes no log.** "Taken in work" is a service step, not a decision: its trace
  stays in the `Report` history, and the decision log must not be diluted with read marks.
- **The decision text for a report is required and checked in the service** (`ValueError` on an
  empty or blank text), and the form checks the same in advance: otherwise the admin and the site
  would answer differently — the same decision as with `reject_object`.
- **A report decision locks the row** (`select_for_update` inside `transaction.atomic()`), "still
  open" is checked by the view, and a `False` answer from the service gives "Already handled".
  The three layers are the same as in the queue: without the lock the second moderator would
  override the first, and `take_report` on a resolved report would return it to work.
- **Report targets are loaded in batches** by `content_type_id` (`_targets()` in
  `apps/moderation/reports.py`): a generic FK costs a query per card, so the query count would
  grow with the page. The target link is built only for a live object: a deleted or merged
  target gives the "object deleted" text instead of a broken link.
- **The report page is closed by role, not by scope:** a non-moderator gets 403 (a service page,
  its address reveals nothing), a foreign scope and their own report give 404 (the number is
  guessable by order). The letter about a new report leads to `/moderation/reports/`: a mail
  client does not open a relative admin address, and the admin is hard to use on a phone.
- **A "this is me" claim is `moderation.PersonClaim` with three statuses** (`new`, `approved`,
  `rejected`); there is no "in review" state. One open claim per user-person pair is held by a
  partial `UniqueConstraint(fields=["user", "person"], condition=Q(status="new"))`; a new claim
  is allowed after a rejection. The claim lives in `moderation`, like `Report`, because it
  exists for a moderator decision.
- **Claim rules have one home: `apps/moderation/claims.py`.** `person_has_owner()` (the
  `is_claimed` flag or an existing `User.person` link) blocks a taken card; `is_claimable()`
  checks a signed-in, not anonymized user without their own card, a free card in `draft` or
  `published` status (not deleted) and no open claim; a hidden, rejected or merged card cannot
  be claimed. `_card_claimable()` holds the card state check; `is_claimable()` does not check
  whether the draft is visible — `get_visible_or_404()` in the view does. `submit_claim()`
  returns the existing open claim on a race; `claim_state_for()` gives the ready state for the
  page; `claim_blocker()` gives the reason why a claim cannot be approved (a draft is not
  blocked; blockers are a deleted, hidden, rejected or taken card). The queue and the service ask these functions, not a template or a view.
- **The card owner in code is `Person.owner_user`** (a property): a safe reverse `OneToOne`,
  `None` for an inactive or anonymized user. `is_person_owner()` from `person_rules.py` stays
  the right check and does not duplicate this property.
- **A claim decision is `approve_claim()` / `reject_claim()` in the service.** Approval sets
  `user.person`, `person.is_claimed = True`, status, moderator and date; rejection requires a
  reason (`ValueError` on a blank one). A draft is published through `publish_object()` in the
  same transaction, before the link is set; a publish failure returns `False` and links
  nothing. Publishing writes a separate `PUBLISH` entry on the person, and `approve_claim()`
  writes `CLAIM_APPROVED` on the claim: the log stays true. `name_visibility` does not change
  on approval (protection of minors, invariant 8). `PersonClaim` in the admin is read-only.
- **A moderator's own claim is excluded from the list and gives 404 in the action** before the
  status check — like people and reports. The queue is shared by all moderators: `Person` has
  no sport. Approval re-checks `claim_blocker()` in the service: the applicant could get
  another card while waiting, and the card could be taken by another account.
- **The decision letter to the applicant is mandatory** (`notify_claim_decision()` and
  `enqueue_claim_decision_email()` via `transaction.on_commit`): without it the person learns
  neither about approval nor about the rejection reason. A mail failure does not cancel the
  decision; the task retries the sending.
- **Account anonymization closes open claims** with status `rejected` and the reason
  "Account deleted", without a moderator log entry, and clears `is_claimed`. **Person merge**
  moves claims and the "this is me" link to the canon; if the canon is taken, the source link
  stays, and a duplicate open claim is deleted.
- **The moderator digest gets a claims section** from `pending_claims()` — the same selection
  as the page, so the letter and the queue cannot disagree.
- **`PersonClaim.message` is `TextField(blank=True)`; the claim form `ClaimForm`, not the model
  or the service, requires it.** `blank=True` keeps the migration from needing a value for old
  claims; the rule about empty text (whitespace-only message, `MAX_CLAIM_MESSAGE_LENGTH = 1000`)
  lives in the form, like in `QueueRejectForm`. `submit_claim()` only stores `message.strip()`;
  on a race it returns the existing open claim and does not overwrite its message.
- **The "This is me" button is a link to the confirmation page `/people/<slug>/claim/`, not a
  form.** A random click opens the page with an explanation, a short person card and a message
  field; POST sends the claim. The view uses plain `login_required` + `require_http_methods(
  ["GET", "POST"])`, not `post_action`: an anonymous user goes to login with `next` equal to the
  GET address of the claim page, so there is no loop. Access is checked by `claim_state_for()`:
  an open claim redirects to the card with a message, `not state.can_submit` redirects with a
  refusal, an invalid POST answers 400 on the same page with the entered values. POST re-checks
  through `submit_claim()`: a forged request cannot create a claim.
- **The new person form has a "This is me" button.** It submits the same form with
  `claim_self=1`: the person is created and marked as usual, and the redirect goes to the
  confirmation page `/people/<slug>/claim/` — the message is required, so the claim is never
  created silently. The button is shown only to someone who can submit a claim
  (`claims.can_claim_new_person()`: signed in, not anonymized, no person card yet); a forged
  POST is re-checked through `is_claimable()`.
- **The claim card in the queue loads applicant data in batches** (`build_cards()` in
  `claims.py`): `EmailAddress` by `user_id`, photo and comment counters via
  `values(...).annotate(Count(...))` — one query per metric per page, not per card. The template
  prints ready fields (`applicant`, `applicant_email`, `applicant_email_url`, `applicant_url`,
  `applicant_joined`, `applicant_email_status`, `applicant_activity`, `message_text`,
  `draft_note`) and compares nothing with statuses. `draft_note` is the ready note
  "Draft: approval will publish the card." for a draft and an empty string otherwise. On the
  confirmation page the applicant sees the ready `claim_page_note()` text for a draft.
- **The moderator account page `/moderation/users/<pk>/` lives in `apps/moderation/users.py`.**
  It is closed by role, not by scope (a user has no sport): a non-moderator gets 403, a missing
  number gets 404, the page is `noindex, nofollow` and `never_cache`; besides reading, it
  changes the trusted author status (below). Photos,
  comments, teams and events follow the moderator scope: a foreign draft is neither shown nor
  counted (`_visible_photos_qs()` is one point of the rule for the list and the counter). Email
  is visible to a moderator only (the pages are closed by role and `noindex`); an anonymized
  account is shown without `mailto` and without email. People in the lists go through
  `public_name`, with the last name on a separate line, like in the queue.
- **Trust is changed by `set_trusted()`, and the right is decided by `can_change_trust()`**
  (`apps/moderation/users.py`). One right serves all interfaces: a moderator and a superuser
  change the trusted author status for another user, never for themselves — otherwise a
  moderator would grant themselves auto-publication without a second person; an anonymized
  account is not touched. A second copy of the rule in a view or a template would drift from
  the service. The change runs in `transaction.atomic()` together with a `LogEntry` record
  (`log_actions`, not the deprecated `log_action`), so no status is left without a trace of
  who granted it. Repeating the same value returns `False` and does not grow the log. The
  buttons on the account page follow the ready `can_change_trust` flag from the view; the
  template compares no roles. In the profile the "Trusted author" row appears only when
  `is_trusted`: for a plain user "no" says nothing.
- **Links to the account go through `account_url(user)` and
  `moderator_account_url(request, author)`** (`apps/moderation/users.py`), not a condition in a
  template. `account_url()` is empty for a missing or anonymized user; `moderator_account_url()`
  is empty for a guest and a plain user without touching the database. Queue cards get ready
  `author_url` / `reporter_url` / `target_author_url` fields. On public object pages the link is
  shown to a moderator only (partial `templates/partials/moderator_author_link.html`), and there
  is no link in emails: the account is private. In the admin the link is a superadmin
  convenience; the page checks rights itself.
- **A POST action is closed by `post_action(fallback)`, not by the pair `login_required` +
  `require_POST`** (`apps/core/auth.py`). `login_required` sends an anonymous user to login with
  `next` equal to the POST address itself; after login allauth follows it with a GET, the view
  answers 405, the login page offers to sign in again — the person is stuck in a loop.
  `post_action` checks the method, then the login, and puts `next` from the hidden form field
  (checked against an open redirect), or the list route name when it is empty. The return address
  must open with GET: the form data is lost by then, and the button has to be pressed again.
  An anonymous GET still gets 405, not a redirect: an extra reload must not take the person away
  from the page.
- **Cookie names in dev carry the project prefix** (`SESSION_COOKIE_NAME`, `CSRF_COOKIE_NAME` in
  `config/settings.py`, the `cookie_name()` helper). Cookies are not separated by port:
  `localhost:8000` and `localhost:8001` share one `sessionid` on the `localhost` domain, and a
  neighbouring project on another port erases our session — it does not find the key in its own
  database and clears the cookie (`Max-Age=0`). On the server the name stays default: the site is
  alone there, and renaming would sign everyone out. Both values can be overridden by env.
- **`LANGUAGE_COOKIE_NAME` goes through the same `cookie_name()`.** The language lives in a
  cookie, and a neighbour on `localhost` would otherwise change the language in our project;
  dev uses `sportmemo_language`, the server keeps the default `django_language`. URLs have no
  language prefix: only `path("i18n/", include(...))` is mounted, not `i18n_patterns`,
  otherwise every address would be duplicated once per language.
- **Language names are never translated.** The switch items read "Русский" and "English" in
  every locale: a person looks for their own language in their own language. That is why the
  "no Cyrillic on an English page" checks strip the switcher markup first
  (`without_language_switcher()` in `tests/utils.py`); otherwise they would forbid the very
  feature.
- **The switcher's `next` is the current address, not an input parameter.** The value comes
  from `request.get_full_path`, and Django itself drops a foreign host
  (`url_has_allowed_host_and_scheme` inside `set_language`). A check of our own would add a
  second rule next to the built-in one.
- **Two rules for mail errors stand next to each other and differ on purpose.**
  `send_user_email()` (`apps/core/emails.py`) **does not swallow** an error: a letter to a person
  is the only channel that tells them the decision, and losing it silently is worse than sending
  it twice; the Celery task retries. `notify_moderators()` in the same module **swallows** the
  error and returns 0: a mail failure must not cancel a user action — the object is already
  created, and a moderator will see it in the queue. Merging them into one function would lose
  the difference that explains what happens when SMTP fails.
- **The letter to the report author is queued only by the service, through
  `transaction.on_commit` and a background task.** `resolve_report` and `reject_report`
  (`apps/moderation/services.py`) call `enqueue_report_decision_email()` in `on_commit`:
  `report_decide` holds `select_for_update` inside `transaction.atomic()`, and an SMTP connection
  takes seconds — the row lock must not be held that long. `on_commit` gives the reverse too: a
  rollback leaves no letter about a decision that did not happen. The only queue point is
  `enqueue_report_decision_email()`: a view that does not decide how to queue the task does not
  create a second sending path.
- **The letter goes only to an active user with a non-empty email.** The check
  `reporter and is_active and email` lives in `notify_reporter_decision()`, not in the task: it is
  about data, not about the queue. After account anonymisation (5.6) the address becomes
  `deleted-…@invalid`, and naive code would send into nowhere on every decision; an anonymous
  report has no address, so 0 is returned.
- **Report decisions go only through `services.resolve_report` / `reject_report`, the admin
  included.** The admin action "Decide with text" opens a page with the decision field, and
  `status`, `resolution`, `resolved_by` and `resolved_at` are read-only in the report form. While
  the admin changed the status through `queryset.update()`, it skipped the `ModerationAction`
  log, checked no moderator scope and sent no letter — three defects from one cause.
- **`DEFAULT_FROM_EMAIL` is `SportMemo <info@sportmemo.ru>`.** The `noreply@` mailbox does not
  exist, so a reply would bounce. `SERVER_EMAIL` equals the same address; the project has no
  second one. `SPORTMEMO_CONTACT_EMAIL` comes from `CONTACT_EMAIL` and in 5.5 becomes the
  `LEGAL_CONTACT_EMAIL` of the personal-data operator — no second setting for the same address.
- **`EMAIL_HOST_USER` is an API key identifier, not a mailbox address.** `EMAIL_HOST_PASSWORD` is
  the secret part of the key, not the VK mailbox password. Both mix-ups give
  `535 Authentication failed` with no hint. Credentials live in `.env` only; `.env.example`, the
  README and plans carry variable names and where the values come from. `EMAIL_TIMEOUT=10` is set
  explicitly: without it `smtplib` waits up to the system timeout and holds a worker for minutes.
- **Exactly one SPF record per domain, and DKIM selector names come from the console.** Two TXT
  records with `v=spf1` give `PermError` and break SPF for the whole domain: look at the existing
  record before editing the zone, and add Postbox inside `include:`. DKIM-CNAME names come only
  from the Postbox console — guessing selectors is pointless; the check is the `Success` status
  and the headers of a real letter (`spf=pass`, `dkim=pass`, `dmarc=pass`).
- **Synthetic data only on the stage.** Real emails, names and photos from the personal archive
  on a foreign server break Russian personal-data law (152-FZ): the stage lives in the
  Netherlands. The demo archive is created by `seed_demo`, and it runs photos through the real
  `process_photo()`. If real data appears, erase it and find out how it got there.
- **Signup is closed by `AccountAdapter.is_open_for_signup`** (`apps/accounts/adapters.py`), not
  by an `ACCOUNT_ALLOW_REGISTRATION` setting: allauth 65 has no such setting, and writing it
  "for order" would switch nothing off. The value comes from our own `SPORTMEMO_SIGNUP_OPEN`
  (`SIGNUP_OPEN` in env): the `ACCOUNT_*` namespace belongs to the package, and our own name
  cannot clash with future allauth versions.
- **`collectstatic` is mandatory at `DEBUG=False`.** Without a manifest,
  `CompressedManifestStaticFilesStorage` raises `ValueError: Missing staticfiles manifest entry`
  on any `{% static %}`, which means a 500 on every page, not an ugly look. The command
  runs in `Dockerfile`, as a step of `scripts/deploy-stage.sh` and as a step of
  `scripts/deploy-prod.sh`; the production deploy checks
  `staticfiles/staticfiles.json` before starting `web` (P5-14 closed in 5.7).
- **`gzip_static` in nginx is mandatory.** `whitenoise` writes a `.gz` file next to every CSS and
  JS at `collectstatic` time, but without the directive nginx sends the uncompressed file
  (232 KB instead of 31 KB). `gzip_types` is commented out in the system `nginx.conf`, so the
  types are set in the site config. `http2` also goes into `listen` explicitly: a protocol that
  works "by inheritance" from a neighbour site on the same port disappears silently when the
  neighbour is removed. The reference config lives in the repository, the server holds a copy:
  edit the repository, and `grep` the file on the server **before** `cp`, or the old one is copied.
- **On the server, use `stage-ps` / `stage-logs` / `stage-shell` to look at containers.**
  `make ps` and `make logs` call `docker compose` without `-f`, read `docker-compose.yml` and look
  for the `sportmemo` project, while the containers belong to `sportmemo-stage` (the `name:`
  field). These targets print an empty table on the server — not a failure, just another project.
- **The stage deploys from `master` only.** `make stage-deploy` switches the branch on the server
  itself, and `deploy-stage.sh` fails on any other branch. The server once stayed on
  `feature/backups`, and `git pull` in the current branch pulled old code: the deploy "passed",
  but the stage ran code that was two weeks old.
- **The Docker build cache is cleaned before the build and on exit, not only at the end.**
  The server has 15 GB, and the cache takes as much as the image (1.6 GB). `docker builder
  prune -f` gives nothing back: the records are marked as used, only `-af` frees them. Cleaning
  only after a successful build leaves 1.6 GB after a failed attempt, and the next attempt starts
  worse — the deploy fails in a loop. That is why there is `trap ... EXIT` and a free-space check
  with a 3000 MB threshold.
- **`build-essential` is not needed in the image.** All dependencies come as wheels
  (`psycopg[binary]`, Pillow, numpy, pillow-heif). The compiler cost ~250 MB in the image and as
  much in the build cache.
- **The deploy `/healthz/` check sends a `Host` header.** `ALLOWED_HOSTS` on the stage holds
  only the domain, and a request to `127.0.0.1` without the header gets 400 `DisallowedHost` —
  the deploy failed on a live site.
- **The stage is closed by nginx basic auth and `X-Robots-Tag: noindex`.** Access and indexing
  are set on the server, not in page code: `NoindexAllMiddleware` adds the header to every
  response when `SPORTMEMO_NOINDEX_ALL` is on, and `robots.txt` returns `Disallow: /`. A flag in
  every view would be forgotten by the next view, and a password in page code protects nothing.
- **A backup without a verified restore is not a backup.** The 5.4 gate is a dump downloaded
  **from the bucket** (not a local copy), restored into a separate database with row counts
  compared and media checked. Real data does not go to production until this is done. The check
  is reproducible with `scripts/restore-check.sh`, not a glance by eye.
- **The backup goes to a second provider.** A copy at the same provider protects against
  neither its outage nor an account lock, which is the most likely loss scenario. On
  production, media lives in Yandex Object Storage and the backup goes to Cloud.ru.
- **The failure alert is sent by the script, not by the application.** The alert is needed
  exactly when the application is broken: no database, no disk, a dead container. Hence `curl`
  from `scripts/backup.sh`, with no Django and no live `web` container.
- **Alert text carries no data.** The channel is foreign (Telegram): only the failure fact and
  the step name, with no paths, file names, sizes or database messages. The token goes to
  `curl` through a stdin config, not as an argument, or it would show up in `ps`.
- **Media is copied with `rclone copy`, not `sync`.** `sync` deletes at the destination what is
  missing at the source and repeats a wrong deletion in the only remaining copy. A backup only
  grows; bucket rotation is a separate `rclone delete --min-age` (age counts from the object
  date, not from the file name).
- **`.env` is never executed through `source`.** The line
  `DEFAULT_FROM_EMAIL=SportMemo <info@sportmemo.ru>` is an input redirect for bash, and the
  rest of the file is lost silently. The scripts read the keys line by line, and **the
  environment wins over the file**: otherwise a one-off run and `Environment=` in a systemd
  unit are ignored without a word.
- **`BACKUP_ALLOW_RESTORE_CHECK=1` is for staging only.** The flag allows creating and dropping
  a temporary database. Production has no such flag, and turning it on "for a minute" is not
  allowed: the temporary database name is checked against the `*_restore_check` pattern, and
  that is the guard against hitting the live database.
- **`pg_restore` and the other postgres clients inside the container get
  `-U "$POSTGRES_USER"`.** `docker compose exec` runs the command as `root`, and without `-U`
  libpq picks the `root` role, which does not exist in the container. The error then looks
  like a broken dump (`role "root" does not exist`) while the dump is fine. Found at the 5.4
  gate: the restore check could never pass.
- **`TELEGRAM_PROXY` is set on production only.** tinyproxy on staging allows one production
  IP and answers a staging request with `403 from proxy after CONNECT`, while
  `api.telegram.org` is reachable from staging directly. With a proxy in the staging `.env`
  the alert never arrives, even though the bot is live and the token is valid. Found at the
  5.4 gate.
- **Legal texts are Russian only and do not go through `gettext`.** The bodies of
  `/privacy/`, `/terms/` and `/data-deletion/` are plain Russian text in the templates; only
  headings, breadcrumbs, the draft banner and link labels use `gettext`. Reason: machine
  translation of a legal text creates a second document with a different meaning, and the
  project would answer for both. With the English locale a line above the document says the
  Russian text is the legally binding one.
- **Operator details and contact come from settings, not from a template.**
  `SPORTMEMO_LEGAL_OPERATOR_NAME` and `SPORTMEMO_CONTACT_EMAIL` reach templates through the
  context processor. A name typed into markup would survive an operator change and land in
  git; a second address for the contact role is not created — `CONTACT_EMAIL` is already a
  live mailbox. An empty operator name prints a visible note, not an empty line inside the
  document.
- **An unapproved document means a banner, `noindex` and closed registration.** The
  `SPORTMEMO_LEGAL_DRAFT` flag (default `True`) adds the banner, sets `noindex` and drops the
  pages from the sitemap; `check --deploy` reports `accounts.E001` as an error, not a warning,
  when registration is open. Consent under a document marked "draft" is not informed, and
  152-FZ does not protect it. Links work while the draft is on: a person reads the document
  before giving consent.
- **A document version is the date a lawyer approved it.** `PRIVACY_POLICY_VERSION`,
  `TERMS_VERSION` and `CONSENT_PD_VERSION` are set in `.env` at publication; changing the
  text bumps the version, otherwise a person stays bound to a different document. Accepted
  versions are written by `SignupForm.save()` (all three, one line per document) and shown by
  `consent_rows()` (`apps/accounts/consents.py`), not by a template: the current version is a
  setting. An empty accepted version means "unknown", not "outdated": old accounts have
  nothing to compare.
- **A link to a legal document appears only together with the document.** The "no broken
  links" rule covers the legal side too: `/data-deletion/` links to `/accounts/delete/`
  through `{% url %}`, because the page exists since 5.6. Likewise the footer and the signup
  form link through `{% url %}` to real routes, never by a literal path.
- **Account deletion means anonymisation, and it has one entry point: `anonymize_user()`**
  (`apps/accounts/services.py`). Deleting the `User` row is impossible (`Comment.author`
  and `ModerationAction.moderator` are `PROTECT`) and not needed (invariant 9): the row
  stays as an anchor for relations, and only identifying fields are erased. The view and
  the admin action only call the service; a local `user.email = …; user.save()` sequence
  would create a second copy of the rule and leave part of the data behind.
- **`allauth.EmailAddress` is deleted together with the account.** It is a separate table,
  and changing `User.email` does not touch it: without an explicit delete the old address
  would stay in the database and be found by an `EmailAddress` lookup. There is no need to
  search for other copies of the address first — the delete goes by `user`, not by string.
- **`User.__str__` of an anonymised account returns "Удалённый пользователь"** (`P5-19`):
  the comment template prints the author as is, and the service address `deleted-…@invalid`
  would land in public text. The label is built from `is_anonymized`, not by comparing the
  email with the `deleted-` prefix: the prefix is an incidental format detail, the field
  `anonymized_at` is the fact.
- **`Photo.uploaded_by` is not nulled by anonymisation.** The `SET_NULL` behaviour fires
  only on a physical `DELETE`, which never happens: the link stays and only
  `display_name` changes. The personal archive label is built by `source_display()` from
  `uploaded_by.display_name` and already returns "Из личного архива автора" after the name
  is erased — no code change is needed. The phrase "after anonymisation `uploaded_by` is
  empty" is wrong.
- **Consents of an anonymised account are kept.** Document dates and versions are proof
  that processing was lawful before the withdrawal; without email and name the record does
  not identify the subject. Erasing them together with the profile would destroy the
  ground for processing that already happened.
- **The confirmation email is queued after anonymisation, and its failure does not cancel
  the deletion.** The address is already gone from the database, so the service returns a
  snapshot of the old email and `enqueue_account_deleted_email()` queues a background task.
  If Redis or SMTP is down, the person sees a message with the contact address instead of a
  promise that may not be kept: leaving the service is a person's right, not a service that
  depends on mail.
- **Deletion by email is a manual admin action.** There is no automatic deletion on an
  incoming message: the sender can be forged, and anonymisation cannot be undone. The owner
  checks the identity and clicks "Анонимизировать аккаунт"; no email is sent in that case,
  because the person is already in the conversation.
- **Physical deletion in the admin is forbidden** (`has_delete_permission()` returns
  `False`). Before, trying to delete a user with a comment crashed on `ProtectedError`; the
  ban removes both the crash and the temptation.
- **The "Edit" button on the photo page follows `can_edit_photo`; the template has no separate
  check.** The view computes the right and passes a ready flag: a second check in markup would
  drift from the service.
- **Resending a rejected photo is `resubmit_photo()` in `apps/photos/services.py`.** Only
  `rejected → draft` for a processed photo: a broken file will not be fixed by another review.
  The function clears `moderation_reason` and `moderated_*`, queues the moderator email via
  `transaction.on_commit`, and does not write `ModerationAction` — this is the author's action,
  not a moderator's decision; the history keeps the trace.
- **Share links are built by `apps/photos/share.py`, the template prints them ready.** Public
  photos only, absolute URL, `nofollow noopener`; Cyrillic goes through `quote(..., safe="")`,
  otherwise the URL breaks.
- **A comment becomes the caption through `?from_comment=<id>#caption`, only for an empty
  caption and only for the author/moderator.** A foreign, hidden or draft comment is ignored:
  unpublished text must not leak into a public caption. The rule lives in `caption_edit_base()`
  (`apps/photos/caption.py`) and `_caption_from_comment()`; the anchor sits on the field
  container (`id="caption"`), the `textarea` carries `id_caption`.
- **`caption_edit_base` in `comments_context` imports `photos` lazily and only for a photo
  target.** Comments must not pull photos at module level (app cycle), and the button has to
  stay in the htmx response after a comment is sent, so the context computes it and not only
  `photo_detail`.

- **A data correction (`wrong_data` / `wrong_person`) goes to the author, not to a
  moderator**, when the reporter is signed in, the target has an active non-anonymized
  author, and that author is not the reporter. Otherwise the report goes to moderators at
  once. This is a message to the person who can fix the data in a minute, not a signal of
  a violation.
- **`is_author_addressed()` and `author_addressed_q()` in `apps/moderation/reports.py` are
  the single point of the rule.** The Python version serves routing of one object, the SQL
  version serves `open_reports()` and escalation; a mandatory test keeps them in agreement.
  `open_reports()` hides new author-addressed corrections until escalation; `IN_REVIEW` is
  always shown, and a correction without a live author appears in the list by itself.
- **`escalate_overdue_reports()` moves `NEW` → `IN_REVIEW` after seven days**
  (`ESCALATION_AGE`). There are two entry points: opening `/moderation/reports/` (lazy
  escalation) and the `manage.py reports_escalate` command for cron/systemd. The project has
  no Celery beat, so we do not add a second infrastructure. The move uses `save()`, not
  `update()`, because the `Report` history must keep the trace.
- **`resolve_author_reports()` closes open corrections when an object is edited or
  completed** (`photo_edit`, `photo_contribute`, `team_update`, `event_update`). It does not
  write `ModerationAction`: this is not a moderator decision but a result of the edit. The
  resolution text names honestly who edited: "Author added details" or "Details were fixed".
  `copyright` is not closed — fixing data does not resolve a rights violation.
- **There are two feedback links: "Add details" (`wrong_data`) and "Report a violation"
  (`copyright`).** `wrong_person` stays a choice in the correction form: a person page is
  not in the report targets, and a third link on every photo would be noise. `report_add`
  reads `reason` from GET and ignores an unknown value — a typo in a link must not give 400.
- **The email to the author about a correction is queued by
  `enqueue_report_author_email()`** after the reporter email pattern. An SMTP error does not
  cancel the report: it is already saved, and in a week a moderator will see it.
  `enqueue_report_author_email()` is called directly, without `transaction.on_commit`:
  `report_add` does not hold a row lock.
- **The letter to the target author about a new comment is queued by the background
  task `send_comment_notification_task`, not by the view.** `comments.add` calls
  `enqueue_comment_notification()` through `transaction.on_commit`: a letter about
  a comment that was not saved is worse than no letter, and SMTP must not hold the
  request. The letter goes only for a published and not deleted comment, only to
  a live target author, and never to the commenter: their own comment on their own
  photo is not news. The checks also live in `notify_target_author()`, because the
  task runs later and the state may have changed. A mail or broker error does not
  break the comment — the task retries and logs the final failure.
- **`target_author()` lives in `apps/core/authors.py`** — one point of the "object
  author" rule for moderation and comments. The author field differs between models
  (`uploaded_by` for a photo, `created_by` for a team and an event); a copy of the
  rule at the caller would name a different person, and importing from `moderation`
  into `comments` would add a needless link between the apps.
- **`site_url()` in `apps/core/emails.py` is the only place that builds an absolute
  address for emails.** The domain comes from `django.contrib.sites` and the scheme
  is `https`: a link in an email must not depend on `request.get_host()` or on proxy
  settings.
- **`Comment.author_label` never prints an email.** `User.__str__` returns the
  address when `display_name` is empty, and the name is optional at signup. The
  property calls `user_label()` and is shared by the letter and the page: the
  template does not compare fields and does not decide what to show.
- **`user_label()` in `apps/core/authors.py` is the only place that builds a
  public user label without an email.** An anonymised account gives "Deleted
  user", otherwise `display_name`, otherwise "User". `User.__str__` is not fit
  for public text: it returns the address when the name is empty, and that is
  a leak.
- **An automatic closing of a correction queues a letter to the reporter through
  the existing `enqueue_report_decision_email()`.** The resolution text already
  names who edited, and a separate template would add a second text for one event.
  There is no letter to the editor themself and no letter for an anonymous report;
  the queueing is wrapped in `try/except`, because the edit is already saved and
  a 500 due to the broker is not acceptable. `ModerationAction` is still not
  written — this is not a moderator decision.
- **The contribution limit is 30 changed fields and 20 added people per rolling
  24 hours for ordinary accounts; the photo author, a trusted author and
  a moderator have no limit.** The rule lives in
  `apps/photos/contributions.py`. It counts history and `PhotoPerson` rows and
  adds no new table; a person's own photos do not count, because filling one's
  own album is author work, not a contribution. The boundary is soft: a form
  that started below the limit is saved whole, and the next edit is blocked.
- **The "Caption added by" block is built by `photo_contributors()` from
  `PhotoPerson.added_by` and history; the photo author is not listed; no email
  is printed, and an anonymised account gives "Deleted user".** A status change
  by a moderator alone is not a contribution: the caption was not added to.
- **`Person.public_name` with `first_name_only` is "Name L.".** The first name and
  the first letter of the last name with a dot; without a last name — the first name
  only. This rule lives in the model and is shared by markup, SEO and Schema.org:
  the full last name is shown nowhere, while the first letter is the "name and first
  letter of the last name" promised by `ABOUT.md` and `/rules/`. `Person.initials` is
  the first letter of the first name plus the first letter of the last name from the
  public name (empty with `hidden`), `Person.avatar_tone` is tone 1…6 by `pk`; the
  template prints ready values and never decides what to show.
- **The people list is sorted by the public name, not by the hidden last name.**
  The rule lives in `apps/catalog/person_list.py` (`public_people()`): `_sort_name`
  with `first_name_only` is the first letter of the last name plus the first name,
  with `full` — last name and first name, with `hidden` — empty, and hidden names go
  last by `pk` for any sorting. Sorting by `last_name` would reveal the last name
  through position even when the name itself is not shown. There are seven variants,
  `normalize_person_sort()` knows the `name` and `photos` aliases; `photos_total` is
  always annotated, including in `_people()` of the general search. The card is the
  shared `catalog/partials/person_card.html`, and there is no N+1.
- **The people list search is `?q=` through `search_vector` and
  `build_search_query()`**, not its own SQL: the visibility rule is shared with the
  general search, and the behaviour (case, "е/ё", word order, partial words) matches.
  With a non-empty `q` the view passes
  `page_meta(..., noindex=True, include_canonical=False)`: URLs with an arbitrary query
  must stay out of the index, and a `canonical` without `q` would lie. `active_count`
  counts only filters (no `q` or sorting), and `reset_url` keeps the sorting and drops
  `q`.
- **The people selection and sorting live in `apps/catalog/person_list.py`, and
  option lookups and `person_filters()` live in `apps/catalog/filters.py`.**
  The template never compares `request.GET` and gets a ready panel, as for teams
  and events. Option lookups use the whole public queryset, an invalid parameter
  counts as "filter not applied", and `canonical` is built from normalized
  parameters. Models from `photos` are imported inside functions: at module level
  they would create a `catalog` ↔ `photos` import cycle.
- **The mobile filter bar is `FilterPanel(collapsible=True, active_count, search)`
  for people only.** Team, event and year hide in a `<details>` "Filters (N)",
  while search, sorting and "Apply" stay visible always; on desktop `summary` is
  hidden by CSS and the fields are opened by overriding the closed-`<details>`
  hiding rule. Teams and events keep the old markup (panel defaults), so their
  layout does not change.
- **The team filter uses `Exists` over membership and both photo links.** It
  matches membership (`TeamMembership.team`) and a mark on a visible photo where
  the team is primary (`Photo.team`) or extra (`Photo.extra_teams`). The selection
  uses `Exists` without joins, so a person found through two links appears once.
  Membership alone would lose people marked on photos of the team.
- **The event filter goes through `Photo.event` only.** The `EventTeam` link is
  not used: a person could play for the team in another year, and the filter
  would show all its people instead of the tournament participants.
- **The membership period rule lives in one place — `apps/catalog/roster.py`.**
  `membership_years()`, `team_fallback_year()` and the batch `team_fallback_years()`
  live there, and the year filter counts by them, not by its own copy. Photo years
  are `Photo.year` of visible photos with a mark of the person.
- **Sorting by photo count counts only visible photos with a mark.**
  `person_photos_count()` is `Count(..., distinct=True)` filtered by `published`
  and `deleted_at__isnull=True`; ties fall back to the name, and hidden names go
  last for any sorting.
- **A person without a photo is created by the same form with `photo=None`, the
  same policy and the same service as on a photo.** `PersonCreateForm`
  (`apps/catalog/person_forms.py`) and `person_creation_policy()` /
  `_save_new_person()` (`apps/photos/people.py`) are shared by both paths; with
  `photo=None` the privileged users are a trusted author and a moderator
  (`user.can_moderate(None)`). A second copy of the rule would drift from the first.
- **Creating people without a photo uses the same daily limit of 20 for ordinary
  accounts** (`DAILY_PEOPLE_LIMIT`, `person_creation_limit_reached()` in
  `apps/photos/contributions.py`); a trusted author and a moderator have no limit.
  The counter reads `Person.objects` with `created_by=user` over rolling 24 hours;
  deleted and merged people still count, so the limit cannot be bypassed by deletion.
