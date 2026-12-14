"""Read-only, same-day discovery comparison; no API key or Telegram."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
from rapidfuzz import fuzz
from .family import fold
from .main import _load_sources, _krajownik_day_query_url
from .sources.parsers import parser_for_kind


def get(url):
    res = requests.get(url, timeout=(5, 12), headers={'User-Agent':'WroclawEventsBot/1.0'})
    res.raise_for_status()
    return res.content.decode('utf-8', 'replace')


def old(s):
    url = s.url
    if s.kind == 'krajownik_wroclaw_wydarzenia':
        url = _krajownik_day_query_url(city_slug='wroclaw',day_iso=datetime.now(ZoneInfo('Europe/Warsaw')).date().isoformat())
    try:
        return parser_for_kind(s.kind)(s, get(url))
    except Exception as exc:
        print('UNAVAILABLE', s.id, type(exc).__name__)
        return []


def baseline():
    sources = _load_sources('config/sources_phase1.yaml') + _load_sources('config/sources_osiedla.yaml')
    sources = [s for s in sources if s.enabled and s.kind != 'facebook_event_search']
    with ThreadPoolExecutor(5) as pool:
        rows = [e for batch in pool.map(old, sources) for e in batch]
    print('BASE first pages', len(sources),len(rows),len(set(e.url for e in rows)),
          'timed',sum(bool(e.start_at) for e in rows))
    return rows

def compare():
    from .discovery import read_feed
    now = datetime.now(ZoneInfo('Europe/Warsaw'))
    with ThreadPoolExecutor(5) as pool:
        job = pool.submit(baseline)
        feeds = _load_sources('config/sources_family.yaml')
        batches = list(pool.map(lambda s: read_feed(s,now,10),feeds))
        old_events = job.result()
    # Search all legacy titles and paths, including slugs even if the old title is generic.
    corpus=[(e.source_id,fold(e.title+' '+e.url).replace('-', ' ')) for e in old_events]
    for query in ('pan niebieski','jednonogi','calineczka','spotkanie przy hustawkach',
                  'bajeczki z walizeczki','sensoplastyka','maly picasso','suzuki','mala szkutnia'):
        print('LEGACY',query,sorted({src for src,t in corpus if query in t}))
    for src,(events,error) in zip(feeds,batches):
        print('FEED',src.id,len(events),error)
        for ev in events[:22]:
            title = fold(ev.title.split('|')[0])
            hit = max(old_events,key=lambda o:fuzz.token_set_ratio(title,fold(o.title)),default=None)
            match = next((o for o in old_events if o.url == ev.url),None)
            if not match and hit and fuzz.token_set_ratio(title,fold(hit.title))>=88:
                match = hit
            print('LEAD',src.id,ev.title[:65],str(ev.start_at)[:16], 'OLD '+match.source_id if match else 'NEW',ev.url[:120])
if __name__=='__main__': compare()
