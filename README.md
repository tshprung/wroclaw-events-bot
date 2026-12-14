# Wrocław family events

Find upcoming public activities for a toddler and a preschooler. Send a single plain-text Telegram digest containing one or two strong matches per Warsaw day at most. If nothing qualifies, stay silent. There are no scheduled reminders or source-health messages on Telegram.

## Operating the bot

* Use Python 3.12 with system timezone data, a virtual environment and `pip install -r requirements.txt`.
* Set `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHANNEL_ID` in the VM's private .env. Keep `DB_PATH` on persistent storage, default ./data/events.db. Keep the existing database during upgrades.
* `python -m unittest discover -s tests` runs offline with simulated Telegram responses. `python -m src.survey` compares public listings. It uses no secrets and posts nothing.
* `python -m src.main --dry-run` performs real HTTP and paid API calls and warms the SQLite cache. It never sends a digest or consumes daily quota. Set DB_PATH to a disposable database for a clean comparison. Normal execution is `python -m src.main`. DRY_RUN=1 also disables sending.
* Every minute cron checks the lightweight [Warsaw clock guard](project/tick.sh). The scanner runs at 06:05, 08:05, …, 22:05, plus one immediate cron-driven activation. A file lock prevents concurrent delivery. Source health, HTTP backoff and the last completed scheduled run are in SQLite. `python project/activate.py` prints a receipt summary. Protect production logs.
* The [deployment workflow](.github/workflows/deploy.yml) tests the exact main revision before deploying over the existing VM SSH connection. The first rollout replaces only the unique paused events entry, retaining its original line privately. Later code deployments leave cron intact. To pause, set DRY_RUN=1 or comment that entry. A change to documentation alone skips deployment.

## Matching policy

The [profile](config/family.yaml) uses 20 and 60 months. Update these approximate ages manually. [Existing exclusions](config/blocklist.yaml) still apply, including cinema and unwanted series. The default horizon is 10 days (EVENT_WINDOW_DAYS, 1–21), minimum notice 90 minutes or a higher MIN_EVENT_NOTICE_MINUTES. Starts must be 06:00–17:30, with a known end no later than 18:30. When the end is unknown, withhold starts after 17:00. No travel time is estimated.

Require an event-specific page or ticket card, a physical venue, locality, day and time, public access, an age or audience quote, an activity quote and model confidence of at least 0.85. Confidence is a heuristic. The bot checks excerpts against source text. It marks missing facts as unconfirmed, excludes known closures and treats a ticket link alone as insufficient evidence of inventory. The English summary is generated. Exact availability may change between retrieval and booking.

Ranking rewards both-child matches, direct organisers, mornings, winter indoor settings, science and participatory programmes. Setting is an internal estimate. Candidates scoring below five are withheld. A single high-quality match for either age can qualify. Individual cards are sorted before taking up to two. The retired daily replay, immediate posting, photos and MAX_POSTS_PER_RUN no longer drive delivery.

The recommendations table is independent of the expiring events table. It stores a daily reservation, event identities, status and Telegram message ID. Explicit rejections allow a retry. If a timeout or crash leaves a pending entry, reconcile it with channel history before retrying. The old database recorded discovery rather than delivery. Remaining old rows are conservatively suppressed, and already pruned rows cannot be recovered. The bot compares titles, links, equivalent performances, activity quotes, venue and series across dates. There is no automatic weekly reminder. Conservative matching can hide new editions.

## Coverage audit • 14 December 2026

[Family sources](config/sources_family.yaml) supplement existing general and district feeds. The 24 entries include replacements and filters on the same hosts. First-page [baseline sample](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49310942235) covered 55 enabled non-Facebook sources, 469 rows, 451 distinct URLs and 204 rows with parsed start times. The old WTL link failed. This was a link-level sample using one Krajownik day and the first city pages. It cannot prove historical omissions or measure recall.

A [second comparison](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49313455146) checked all 469 legacy titles and URL paths. The original sample already linked Spotkanie przy huśtawkach. Neither museum workshop nor Calineczka was present. A [VM recheck](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49313628260) found working HTTPS for Brochów, Gajowice and Jagodno. The new parser retires old permanent failure flags for 35 district feeds, checks article headings and retains temporary backoff. Several district pages still advertise old events.

The [updated source audit](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49312569757) yielded the following leads before suitability review. Counts overlap, include old or later dates and must not be added as unique recommendations.

| Source group | Leads | What changed |
| --- | ---: | --- |
| MBP city calendar and six branch views | 20 + 5 | Bind the correct branch and check ticket links. MultiCentrum, Jagodno and branches 4, 23, 29 and 44 have separate views. |
| Teatr Lalek ticket calendar | 4 | Separate each showtime and available seat count. Calineczka on 18 Dec at 09:00 was absent from sampled legacy titles. |
| MNWr education and workshop index | 7 | Join the year and venue to detail pages. Pan Niebieski and Jednonogi on 20 Dec suit different ages. |
| Strefa Kultury, FAMA, Agora, Formaty, MDK Krzyki | 11, 5, 3, 1, 5 | Direct listings including Firlej, Impart and local workshops. Many were outside this week's window. |
| Odra Centrum and NFM | 8, 17 | Check activity and age evidence even for seemingly relevant programmes. |
| GO children, workshops, CAL | 78, 74, 2 | Corrected routes and dedicated neighbourhood calendar. |
| Kulturalnie and SimplyGo | 4, 23 | Exclude unreliable reseller branch mappings for Klub Rodzica. |
| Wroclavia, UWr Geological Museum, Dolnośląski Festiwal Nauki | 0 each | Unproven leads. Festival polling runs July–October. Dynamic lists and PDF-only calendars can be missed. |

Registration evidence can override a listing. The [CAL Jagodno bulletin](https://biblioteka.wroc.pl/harmonogram-dzialan-14-20-grudnia/) closed both weekend workshops. The bot withholds ambiguous Jagodno inventory. The [library](https://biblioteka.wroc.pl/spotkanie-przy-hustawkach-15-12/) listed branch 4 for the music session, while a reseller showed branch 5. Magnolia Park did not expose a reliable static event list. The [Noc Politechniki programme](https://pwr.edu.pl/noc-politechniki/warsztaty-familijne) was a seasonal multi-event page. No Facebook or Instagram scraping or login bypass is used. [Meta restricts page event access](https://developers.facebook.com/docs/graph-api/reference/event/).

Each run rotates district pages in thirds and caps detail fetches at 55, with up to 28 fresh classifications by default (FAMILY_REVIEW_LIMIT). Fresh content invalidates positive matches. Rejected details have a three-hour cooldown. The complete event universe is never guaranteed. The [second limited trial](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49312403306) reviewed 16 pages, retained four and selected two before applying real historical suppression.

## API selection

[Three-page comparison](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49310456208) using the same structured contract on two age matches and an older children's workshop. The model endpoint returned HTTP 200 for all three. GPT-5 mini returned HTTP 404 on all three actual classification calls. Luna and Terra both returned the expected age decisions in 3/3 cases. Median observed request times were 5.17 and 5.93 seconds respectively. This tiny sample does not establish a general quality or speed advantage.

Standard text USD per million input/output tokens, checked 14 December 2026: [Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) $0.10/$0.50, [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra) $1/$5, [GPT-5 mini](https://developers.openai.com/api/docs/models/gpt-5-mini) $0.25/$2. CHILD_FILTER_MODEL defaults to gpt-6-luna with low reasoning and strict JSON Schema. The prior VM override was Terra. The new setting is also written on first activation. No automatic fallback to a more expensive model.
