from .discovery import read_feed
from .main import _load_sources
from .review import detail
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
sources=_load_sources('config/sources_family.yaml')
now=datetime.now(ZoneInfo('Europe/Warsaw'))
with ThreadPoolExecutor(5) as pool:
    for s,(events,err) in zip(sources,pool.map(lambda s:read_feed(s,now,10),sources)):
        print('AUDIT',s.id,len(events),err,[e.title[:55] for e in events[:3]])
        for e in events:
            if 'pan-niebieski' in e.url or 'picasso' in e.url or 'sensoplastyka' in e.url:
                try: print('VERIFY',e.title[:60], detail(e)[-460:])
                except Exception as exc: print(type(exc).__name__)
