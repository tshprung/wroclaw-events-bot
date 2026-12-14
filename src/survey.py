"""Read-only, same-day discovery comparison; no API key or Telegram."""
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import requests
from bs4 import BeautifulSoup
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
    for e in rows:
        if re.search('klub rodzica|hustawk|calineczka|czytanki|kotow z pudelek|swiateczny stroik|lukrowania|mikolaja|bankolandia',fold(e.title)):
            print('BASE-HIT',e.source_id,e.title[:90],e.start_at)
    return rows


baseline()
for url in ['https://bilety.teatrlalek.wroclaw.pl/rezerwacja/termin.html','https://biblioteka.wroc.pl/wydarzenia/', 'https://kulturalnie.wroclaw.pl/wydarzenia/dzieci/','https://fama.wroc.pl/wydarzenia/','https://www.festiwal.wroc.pl/','https://www.westfield.com/pl/poland/wroclavia']:
    try:
        doc=BeautifulSoup(get(url),'html.parser')
        print('SITE',url)
        if 'teatr' in url:
            a = doc.select_one('a[href*="miejsca.html"]')
            for par in list(a.parents)[:6]:
                print('WTL',par.name,par.get('class'),len(str(par)), ' '.join(par.stripped_strings)[:130])
            print('TKT',str(a.parent.parent.parent)[:2800].replace('\n',' '))
        if 'biblioteka' in url:
            for tr in doc.select('tr'):
                t=' '.join(tr.stripped_strings)
                if re.search('Dzieci|dzieci|Rodzica|rodzin',t): print('LIB', t[:170])
            print('FILTER',[str(o)[:150] for o in doc.select('option') if 'dzieci' in o.text])
        if 'kulturalnie' in url:
            for a in dict.fromkeys(a['href'] for a in doc.select('a[href*="/wydarzenia/"]') if a['href'].count('/')==3):
                if not re.search('klub-rodzica|mikoaj|bankolandia',a): continue
                page=BeautifulSoup(get('https://kulturalnie.wroclaw.pl'+a),'html.parser')
                print('KID',a,' '.join(page.stripped_strings).split('Dla dzieci /')[-1][:720])
                print('SALE',[(a['href'][:120]) for a in page.select('a[href*="kupbilecik.pl/imprezy/"]')][:1])
        else:
            print('INFO',list(dict.fromkeys(a['href'] for a in doc.select('a[href]') if re.search('event|program|dzieci|rodzic|wydarzen|warsztat|festiwal.wroc.pl/(?![0-9])',a['href'])))[:22])
    except Exception as e: print(type(e).__name__)
