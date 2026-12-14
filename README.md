# Wrocław events bot (Telegram)

Collect upcoming events in Wrocław from ~30 **HTTP-only** sources (no login/captcha), dedupe, store in SQLite, and post new items to a Telegram channel.

## How it runs

- Intended schedule: **every 2 hours at :05**, **06:05–22:05 Europe/Warsaw** (cron on the VM; the bot only *does work* between **06:00 and 22:59** local — same window as `TIMEZONE` / `Europe/Warsaw`).
- Each run:
  - fetches sources listed in [`config/sources_phase1.yaml`](config/sources_phase1.yaml)
  - parses list pages (and optional detail pages where enabled)
  - normalizes + dedupes
  - posts only truly-new events
  - records per-source health (timeouts, 403/429 blocks, parse errors, empty results)

## Family preferences

- Known event start times must be **06:00–17:30 inclusive**, in `TIMEZONE`
  (default `Europe/Warsaw`). Finish time and return travel are unrestricted.
  Configure these bounds in `config/blocklist.yaml`; existing
  `EVENT_BLOCK_START_BEFORE` / `EVENT_BLOCK_START_AFTER` environment overrides still apply.
- `config/family.yaml` defaults to children aged **18 and 60 months**. An event
  may suit **either child**. Age suitability is used internally for filtering.
  Notifications describe what happens at the event instead of explaining why it suits a child.
  No weekday, nap, price, or language restrictions are applied.
- A match requires verbatim organiser evidence for the child's age/preschool/toddler
  audience and the organised activity, public family access, and classification confidence
  of at least 0.85. Uncertain suitability is withheld. School/club competitions, adult-interest
  fairs and general spectator events do not qualify just because a child can attend, browse,
  watch, sing along or use a photobooth. Targeted children's performances remain eligible.
- Theatre, concerts, and museum activities are evaluated for child suitability;
  they are no longer rejected simply because of their category or venue.
- Cinema/film screenings are excluded, including family cinema mornings, dome/spherical
  cinema, and screenings bundled with quizzes or competitions. Known cinema-category URLs
  and screening titles are blocked before classification; ambiguous listings from other
  sources are checked using the event page. Participatory filmmaking workshops remain eligible.
- The configurable nearby-locality list approximates the Wrocław vicinity.
  **It is not a verified 30-minute driving radius.** Travel time depends on the
  departure point and traffic; nearby results explicitly say drive time is unverified.
  Unknown or out-of-list locations are withheld. The classifier must quote location evidence.
- Events with unknown start times remain eligible but are explicitly labelled
  **Start time unconfirmed**. Set `EVENT_WINDOW_INCLUDE_UNDATED=0` to exclude
  events with no resolvable date (date-only events may still have unknown times).
  Generic link sources still need dedicated parsers to reliably extract performance times.
- `OPENAI_API_KEY` is required for new age/programme and locality classification;
  `CHILD_FILTER_MODEL` defaults to `gpt-5-mini`. Without a usable classifier,
  unclassified events are withheld rather than guessed from titles.
  Model/network failures are not cached. Cached decisions are invalidated when
  family preferences change, and legacy 0–6 classifications are re-evaluated.
- The daily upcoming digest applies the same preferences as new-event posts.
  Long digests are split into messages within Telegram's text limit.

### Duplicate listings and unwanted series

- Recover the actual title, venue and dated start time from Krajownik cards, including
  old database rows that were stored as `Wydarzenie (Krajownik)`.
- Match duplicate performances by normalized title, local date/time and venue across
  sources and later runs. Short expressive titles such as `Baach!` / `BAAACH! | 3+`
  match at the same performance time and venue; prefer the listing with explicit age information.
  Different known showtimes/dates and numbered parts remain distinct during duplicate matching.
- `config/blocklist.yaml` excludes the recurring basketball development classes and
  `Mały geolog` workshop series by title and URL fragments, without date or ID restrictions.
  Other sports, dinosaur and museum events remain eligible.
- Descriptions come from the source page and are cached with the age/locality decision.
  The new cache version refreshes legacy suitability explanations when a decision is needed.
  Existing stored events and notification history are preserved.
- Photo captions that would exceed Telegram's limit are sent as complete text messages,
  preserving the event description and source link.

Run the offline regression suite with `python -m unittest discover -s tests -v`.
Tests use mocked HTTP/classifier responses and never send Telegram messages.

## Local setup

Create a venv and install deps:

```bash
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Create `.env` (example):

```bash
TELEGRAM_BOT_TOKEN=123:abc
TELEGRAM_CHANNEL_ID=-1001234567890
ADMIN_TELEGRAM_ID=12345678
OPENAI_API_KEY=your-key
DB_PATH=./data/events.db
TIMEZONE=Europe/Warsaw
DRY_RUN=1
POST_MODE=digest
MAX_POSTS_PER_RUN=30
```

Run:

```bash
.\.venv\Scripts\python -m src.main
```

## Deploy to your GCP VM (GitHub Actions → SSH)

This repo includes a workflow: [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml).

### One-time GitHub repo setup (local → GitHub)

1. Create a new GitHub repository (public or private).
2. Add it as `origin` and push:

```bash
git remote add origin <YOUR_GITHUB_REPO_SSH_URL>
git push -u origin main
```

### One-time manual VM steps

1. Install prerequisites:
   - `python3`, `python3-venv`, `git`, `cron`
2. Create the app dir:
   - `/opt/wroclaw-events-bot`
3. Create `/opt/wroclaw-events-bot/.env`:
   - `TELEGRAM_BOT_TOKEN=...`
   - `TELEGRAM_CHANNEL_ID=...`
   - optional `ADMIN_TELEGRAM_ID=...`
   - optional `DB_PATH=/opt/wroclaw-events-bot/data/events.db`
   - optional `TIMEZONE=Europe/Warsaw`
   - optional `POST_MODE=digest` (or `immediate`)
   - optional `MAX_POSTS_PER_RUN=30`
4. Ensure timezone is correct (recommended):
   - set VM timezone to `Europe/Warsaw` **or** use `CRON_TZ=Europe/Warsaw` in crontab
5. Add cron entry — **every 2 hours at minute 5**, only in the hours the bot is allowed to run (**06–22** local, via `CRON_TZ=Europe/Warsaw` or a correctly zoned VM):

```cron
CRON_TZ=Europe/Warsaw
5 6-22/2 * * * cd /opt/wroclaw-events-bot && /opt/wroclaw-events-bot/.venv/bin/python -m src.main >> /opt/wroclaw-events-bot/data/cron.log 2>&1
```

   - Fields are: `minute hour day month weekday` → here: at **:05**, on hours **6, 8, 10, …, 22** (step of 2 within 6–22).
   - Optional: `5 * * * *` runs at **:05 every hour**; runs outside **06:00–22:59** still start the process but exit immediately (see `src/main.py` `_within_allowed_hours`).

### GitHub Actions secrets required

Add these secrets in your GitHub repo settings:

- `VM_HOST` (e.g. `1.2.3.4`)
- `VM_USER` (e.g. `tal`)
- `VM_SSH_KEY` (private key for SSH deploy)
- Optional: `VM_SSH_PORT` (default 22)

## Source health

After each run, the bot writes per-source status into SQLite and prints a short summary to stdout.
If `ADMIN_TELEGRAM_ID` is set, repeated failures (e.g. consecutive blocks) can trigger an admin ping.

## Posting modes

- `POST_MODE=immediate`: posts each newly discovered event (up to `MAX_POSTS_PER_RUN`).
- `POST_MODE=digest`: posts one message per run containing up to `MAX_POSTS_PER_RUN` new events.


## Quiet family shortlist pilot

Run `python -m src.main --shadow` from the repository root using the existing API credential. This intentionally forces dry run after loading `.env`, never creates a Telegram client, and stores its own lock, cache, health data and shown history in `~/.wroclaw-events-shadow/`. It still fetches public event sources and makes model API calls. Do not mix the pilot with production cron. An existing `CHILD_FILTER_MODEL` override takes precedence; set it explicitly to `gpt-6.1-terra` for the pilot if the host still has an old value.

Shortlist mode prioritizes verified fit for both children and organizer pages, prefers weekends, requires confirmed daytime starts, and limits output to two new picks per run. Existing cross-listing dedupe still applies; repeated same-title/same-venue series are muted for 14 days. The pilot does not yet verify seat availability or reopen a muted series based on availability. Leave ordinary production unchanged until results are reviewed; a separate `POST_MODE=shortlist` opt-in is available after review.
