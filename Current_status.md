# Current status • 14 December 2026 • Europe/Warsaw

Live on the events VM. GPT-6 Luna, structured extraction, ages 20 and 60 months, up to two picks in one daily digest. Weekday and weekend scans every two hours from 06:05 to 22:05. No daily replays.

* [First production release](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49312990671) passed 86 tests. [Cron activation](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49313119405) ran 15:47–15:48, checked 37 feeds, found 310 leads and reviewed 30 detail pages including 28 API classifications. Four qualified. Telegram acknowledged a single digest with Spotkanie przy huśtawkach on 15 Dec and Pan Niebieski na jednej nodze on 20 Dec.
* [Reopened SQLite](https://github.com/tshprung/wroclaw-events-bot/actions/runs/49313524222) in a different process and confirmed the sent receipt and daily guard. The library branch 23 connection failed once, then succeeded in an independent check. Its automatic cooldown expires without intervention.
* Follow-up change restores 35 district pages in rotation and adds two regression tests. Discovery tests, limitations and the baseline are documented in [README](README.md).

Next check the regular scan logs for district freshness and the next week's useful unique picks. Remaining uncertainty includes sales inventory, unresolved registration conditions, static ages and old recommendations pruned before this upgrade. No reminders or silent pilot.
