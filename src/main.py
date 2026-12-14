from __future__ import annotations

import logging
import os
import pathlib
import sqlite3
import time
import uuid
from datetime import datetime, time as dt_time, timedelta, timezone

import requests
import yaml
from dotenv import dotenv_values, load_dotenv
from dateutil import tz

from .config import load_settings
from .event_window import (
    filter_events_in_window,
    format_event_when_display,
    load_window_options,
    resolve_when,
)
from .dedupe import (
    collapse_wroclaw_go_same_detail_url,
    collapse_wroclaw_go_twin_listings,
    collapse_event_occurrences,
    fingerprint,
    should_skip_cross_source_duplicate,
)
from .exclusions import filter_out_excluded_events
from .child_filter import ChildDecision, classify_event
from .health import should_admin_alert
from .models import Event, Source
from .event_identity import normalize_event
from .storage import (
    auto_disable_failure_threshold,
    connect,
    get_auto_disabled_source_ids,
    get_source_backoff_ids,
    set_source_backoff,
    clear_source_backoff,
    get_bot_meta_value,
    insert_event_if_new,
    list_events_for_upcoming_digest,
    list_source_health_alerts,
    maybe_auto_disable_source,
    set_bot_meta_value,
)
from .storage import maybe_delete_past_events, upsert_source_health
from .telegram import TelegramClient, format_event_message
from .sources.common import extract_social_image_url, fetch_facebook_event_search, fetch_url
from .sources.parsers import parser_for_kind


log = logging.getLogger("wroclaw_events_bot")


def _record_source_failure(
    conn: sqlite3.Connection,
    src: Source,
    auto_disabled: set[str],
    *,
    http_status: int | None = None,
    error_kind: str | None = None,
    error_detail: str | None = None,
    sample_count: int | None = None,
) -> int:
    consecutive = upsert_source_health(
        conn,
        src.id,
        src.url,
        ok=False,
        http_status=http_status,
        error_kind=error_kind,
        error_detail=error_detail,
        sample_count=sample_count,
    )
    detail = (error_detail or error_kind or "failure")[:200]
    until = set_source_backoff(conn, src.id, consecutive_failures=consecutive)
    log.warning(
        "[%s] temporary backoff after failure #%d until %s: %s",
        src.id,
        consecutive,
        until.isoformat(),
        detail,
    )
    return consecutive


def _within_allowed_hours(now_local: datetime) -> bool:
    # Allowed: 06:00–22:59 local (inclusive hours 6..22; e.g. cron at 22:05 may run).
    h = now_local.hour
    if h < 6:
        return False
    if h > 22:
        return False
    return True


class _SingleInstanceLock:
    def __init__(self, path: str):
        self.path = path
        self._fd: int | None = None

    def acquire(self) -> bool:
        p = pathlib.Path(self.path)
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            # O_EXCL makes this atomic: if file exists, another run holds the lock.
            self._fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self._fd, str(os.getpid()).encode("utf-8"))
            return True
        except FileExistsError:
            return False

    def release(self) -> None:
        try:
            if self._fd is not None:
                os.close(self._fd)
        finally:
            self._fd = None
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass


def _load_sources(path: str) -> list[Source]:
    with open(path, "r", encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    sources = []
    for s in doc.get("sources", []):
        link_limit: int | None = None
        if s.get("link_limit") is not None:
            link_limit = int(s["link_limit"])
        max_pages: int | None = None
        if s.get("max_pages") is not None:
            max_pages = max(1, min(30, int(s["max_pages"])))
        sources.append(
            Source(
                id=str(s["id"]),
                name=str(s.get("name") or s["id"]),
                url=str(s["url"]),
                kind=str(s.get("kind") or "generic_links"),
                enabled=bool(s.get("enabled", True)),
                verify_ssl=bool(s.get("verify_ssl", True)),
                link_limit=link_limit,
                max_pages=max_pages,
            )
        )
    return sources


def _source_config_paths() -> list[pathlib.Path]:
    override = os.environ.get("SOURCES_CONFIG_PATHS", "").strip()
    if override:
        return [pathlib.Path(p.strip()) for p in override.split(os.pathsep) if p.strip()]
    return [
        pathlib.Path("./config/sources_family.yaml"),
        pathlib.Path("./config/sources_phase1.yaml"),
        pathlib.Path("./config/sources_osiedla.yaml"),
    ]


def _load_all_sources() -> list[Source]:
    """Merge YAML source lists; duplicate `id` values keep the first file’s definition."""
    merged: list[Source] = []
    seen: set[str] = set()
    for path in _source_config_paths():
        if not path.is_file():
            if path.name == "sources_osiedla.yaml":
                continue
            raise RuntimeError(f"Missing sources config: {path}")
        for s in _load_sources(str(path)):
            if s.id in seen:
                log.warning("Duplicate source id %r in %s — skipped", s.id, path)
                continue
            seen.add(s.id)
            merged.append(s)
    return merged


def _short(s: str, n: int = 140) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _format_admin_source_alert_lines(alerts: list[dict], *, limit: int = 20) -> list[str]:
    """Avoid spamming the admin chat when many osiedle.* sources fail for the same host outage."""
    osiedle_block = [
        a
        for a in alerts
        if (a.get("url") or "").lower().startswith("https://osiedle.wroc.pl/")
        and a.get("last_http_status") is None
        and a.get("last_error_kind") == "request_error"
    ]
    os_ids = {a["source_id"] for a in osiedle_block}
    lines: list[str] = []
    rest = [a for a in alerts if a["source_id"] not in os_ids]
    if len(osiedle_block) >= 3:
        mx = max(int(a.get("consecutive_failures") or 0) for a in osiedle_block)
        sample = osiedle_block[0]
        det = (sample.get("last_error_detail") or "").strip()
        tail = f"\nDetail: {_short(det, 220)}" if det else ""
        lines.append(
            "osiedle.wroc.pl (cluster): "
            f"{len(osiedle_block)} sources x request_error (max consecutive failures={mx}); status=None\n"
            f"Example: {sample['source_id']}\n{sample['url']}{tail}\n"
            f"({len(osiedle_block)} osiedle.* sources share one host — outages affect all.)"
        )
    else:
        rest = list(alerts)

    budget = max(0, limit - len(lines))
    for a in rest[:budget]:
        lines.append(
            f"{a['source_id']}: fails={a['consecutive_failures']} status={a['last_http_status']} kind={a['last_error_kind']}\n{a['url']}"
        )
    return lines


def _wroclaw_go_page_url(base: str, page: int) -> str:
    if page <= 1:
        return base
    joiner = "&" if "?" in base else "?"
    return f"{base}{joiner}strona={page}"


def _krajownik_day_query_url(*, city_slug: str, day_iso: str) -> str:
    return f"https://krajownik.pl/wydarzenia?citySlug={city_slug}&dateFrom={day_iso}&dateTo={day_iso}"


def _min_event_notice_minutes() -> int:
    raw = (os.environ.get("MIN_EVENT_NOTICE_MINUTES") or "").strip()
    if not raw:
        return 0
    try:
        v = int(raw)
    except ValueError:
        return 0
    return max(0, min(v, 7 * 24 * 60))


def _should_skip_due_to_min_notice(ev: Event, now_local: datetime) -> bool:
    notice_min = _min_event_notice_minutes()
    if notice_min <= 0:
        return False
    r = resolve_when(ev, now_local)
    if r is None or r.tm is None:
        return False
    ev_start = datetime.combine(r.day, r.tm, tzinfo=now_local.tzinfo)
    delta_min = int((ev_start - now_local).total_seconds() // 60)
    return delta_min < notice_min



def _dedupe_events_by_url(events: list[Event]) -> list[Event]:
    seen: set[str] = set()
    out: list[Event] = []
    for e in events:
        if e.url in seen:
            continue
        seen.add(e.url)
        out.append(e)
    return out


def _format_family_event(ev: Event, now_local: datetime, decision: ChildDecision) -> str:
    ev = normalize_event(ev)
    when = format_event_when_display(ev, now_local.tzinfo)
    resolved = resolve_when(ev, now_local)
    if resolved is not None and resolved.tm is not None:
        when = datetime.combine(resolved.day, resolved.tm).strftime("%d.%m.%Y %H:%M")
    if resolved is None or resolved.tm is None:
        when = f"{when + ' · ' if when else ''}Start time unconfirmed; check event page"
    return format_event_message(ev.title, when, ev.venue, ev.url, suitability=decision.summary())


def _maybe_send_upcoming_digest(
    *,
    conn: sqlite3.Connection,
    now_local: datetime,
    window_days: int,
    settings,
    telegram: TelegramClient | None,
    sources: list[Source],
) -> None:
    raw_h = (os.environ.get("UPCOMING_DIGEST_HOUR_LOCAL") or "").strip()
    if not raw_h:
        return
    try:
        hour = int(raw_h)
    except ValueError:
        return
    if not (0 <= hour <= 23):
        return
    if now_local.hour != hour:
        return

    today_key = now_local.date().isoformat()
    meta_key = "upcoming_digest_last_day_local"
    last = get_bot_meta_value(conn, meta_key)
    if last == today_key:
        return

    max_lines = int(os.environ.get("UPCOMING_DIGEST_MAX", "35"))
    max_lines = max(1, min(max_lines, 120))

    now_utc = datetime.now(timezone.utc)
    end_local = now_local + timedelta(days=window_days)
    end_utc = end_local.astimezone(timezone.utc)
    seen_since_days = int(os.environ.get("UPCOMING_DIGEST_INCLUDE_UNKNOWN_SEEN_DAYS", "14"))
    seen_since_days = max(1, min(seen_since_days, 60))
    seen_since_utc = now_utc - timedelta(days=seen_since_days)

    candidates = list_events_for_upcoming_digest(
        conn,
        now_utc=now_utc,
        end_utc=end_utc,
        seen_since_utc=seen_since_utc,
        limit_scheduled=max(200, max_lines * 6),
        limit_recent_unknown=800,
    )

    candidates = collapse_event_occurrences(candidates, now_local.tzinfo)
    candidates = filter_events_in_window(candidates, now_local)
    candidates, _ = filter_out_excluded_events(candidates, now_local)
    decisions: dict[str, ChildDecision] = {}
    session = requests.Session()
    verify_by_source = {s.id: s.verify_ssl for s in sources}

    def _in_window(ev: Event) -> tuple[datetime | None, Event] | None:
        if _should_skip_due_to_min_notice(ev, now_local):
            return None
        r = resolve_when(ev, now_local)
        if r is None:
            return None
        dtv: datetime
        if r.tm is None:
            # Keep today's date-only items, but clearly mark the time as unconfirmed.
            dtv = max(now_local, datetime.combine(r.day, dt_time.min, tzinfo=now_local.tzinfo))
        else:
            dtv = datetime.combine(r.day, r.tm, tzinfo=now_local.tzinfo)
        if not (now_local <= dtv <= end_local):
            return None
        return dtv, ev

    enriched: list[tuple[datetime, Event]] = []
    seen_sig: set[str] = set()
    for ev in candidates:
        hit = _in_window(ev)
        if hit is None:
            continue
        dtv, ev2 = hit
        sig = fingerprint(ev2)
        if sig in seen_sig:
            continue
        decision = classify_event(conn, session, ev2, sig,
                                  verify_ssl=verify_by_source.get(ev2.source_id, True))
        if not decision.relevant:
            continue
        decisions[sig] = decision
        seen_sig.add(sig)
        enriched.append((dtv, ev2))

    if not enriched:
        set_bot_meta_value(conn, meta_key, today_key)
        conn.commit()
        return

    enriched.sort(key=lambda x: x[0])
    sliced = enriched[:max_lines]
    lines = [
        _format_family_event(ev, now_local, decisions[fingerprint(ev)])
        for _dtv, ev in sliced
    ]
    msg = f"Upcoming events (next {window_days} days): {len(lines)}\n\n" + "\n\n".join(lines)

    if settings.dry_run:
        log.info("[DRY_RUN] Upcoming digest:\n%s", _short(msg, 2000))
    else:
        if telegram is None:
            raise RuntimeError("Telegram client missing (dry_run=false).")
        telegram.send_message(settings.telegram_channel_id, msg)

    set_bot_meta_value(conn, meta_key, today_key)
    conn.commit()


def main() -> int:
    import argparse
    from dataclasses import replace
    from zoneinfo import ZoneInfo
    from .contract import model
    from .delivery import deliver, init_ledger, shortlist
    from .discovery import collect
    from .evidence import render
    from .review import review

    args = argparse.ArgumentParser()
    args.add_argument("--dry-run", action="store_true")
    args.add_argument("--scheduled", action="store_true")
    options = args.parse_args()
    load_dotenv(".env")
    settings = load_settings()
    if options.dry_run:
        settings = replace(settings,dry_run=True)
    zone = ZoneInfo("Europe/Warsaw")
    now = datetime.now(zone)
    if not settings.dry_run and not _within_allowed_hours(now):
        return 0
    if not settings.dry_run and not (settings.telegram_bot_token and settings.telegram_channel_id):
        raise RuntimeError("Missing Telegram settings")
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("Missing API key")
    pathlib.Path("data").mkdir(exist_ok=True)
    with open("data/family.lock","a") as lock:
        if os.name=="posix":
            import fcntl
            try:
                fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
        conn = connect(settings.db_path)
        try:
            init_ledger(conn)
            days = max(1,min(21,int(os.getenv("EVENT_WINDOW_DAYS","10"))))
            notice = max(90,_min_event_notice_minutes())
            print("Run",now.isoformat(),model(),"dry",settings.dry_run,flush=True)
            rows = collect(conn,_load_all_sources(),now,days)
            picks = review(conn,rows,now,days,notice,
                           limit=int(os.getenv("FAMILY_REVIEW_LIMIT","28")))
            clock = datetime.now(zone)
            picks = [p for p in picks if p.event.start_at>=clock+timedelta(minutes=notice)]
            selected = shortlist(conn,picks,clock)
            if settings.dry_run:
                for pick in selected:
                    print(render(pick))
            sent = deliver(conn,picks,clock,settings,TelegramClient(settings.telegram_bot_token))
            print("Complete",len(rows),"candidates",len(picks),"eligible",len(selected),"selected",sent,"sent")
            if options.scheduled and not settings.dry_run:
                set_bot_meta_value(conn,"family_cron_finished",datetime.now(zone).isoformat())
                conn.commit()
            maybe_delete_past_events(conn,min_interval_seconds=21600,grace_hours=2)
            conn.commit()
            return 0
        finally:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
