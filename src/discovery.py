"""Family calendars. Keep one card's context separate from neighbouring performances."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .family import fold
from .models import Event
from .sources.parsers import parser_for_kind
from .event_identity import normalize_event
from .exclusions import event_is_excluded
from .storage import (get_source_backoff_ids, get_auto_disabled_source_ids,
                      clear_source_backoff, set_source_backoff, upsert_source_health)

SIGNAL = re.compile(r'dziec|maluch|malusz|rodzin|przedszkol|najnaj|niemowl|bajk|czytank|'
                    r'rodzic|sensory|warsztat|swietlic|eksperyment|laborator|piknik|festyn|animacj|'
                    r'swiatecz|teatrzyk|jarmark|mikolaj|sztukater|gordonk|dla malych|filharmonia malucha|'
                    r'porank|koncerty? dla|tato|bobas|family|kids|toddler|christmas|science|[0-5]\+')
JUNK = re.compile(r'cookie|ciastecz|prywatnos|polityka-|regulamin|ustawienia|zaloguj|newsletter|'
                  r'/(?:tag|category|kategoria|page|autor|kontakt|filie|export|search|szukaj|archiwum)/|'
                  r'\.(?:pdf|jpg|png|docx?)\b|facebook\.com|instagram\.com|/wp-content/')
CLOSED = re.compile(r'\b(?:brak (?:wolnych )?(?:miejsc|biletow)|wyprzedan\w*|odwolane?|odwolany|'
                    r'zapisy (?:sa )?(?:zamkniete|zakonczone)|sold out|cancelled|lista rezerwowa zamknieta)\b')
PATHS = {
    'dfn': r'/events/[^/]+/',
    'uwr_geology': r'/(?:20\d\d/\d\d/\d\d/)?[\w-]+/',
    'kids': r'/wydarzenia/(?!dzieci/)[^/]+/',
    'culture': r'/event/[^/]+/',
    'simply': r'/wydarzenia/wroclaw/[^/]+/wydarzenie/[^/]+',
    'formaty': r'/wydarzenia/[^/]+/',
    'nfm_family': r'/(?:pl/)?component/nfmcalendar/event/\d+',
    'wroclavia': r'/pl/poland/wroclavia/(?:aktualnosci-i-)?wydarzenia/[^/]+/\d+',
    'mdk': r'/20\d\d/\d\d/\d\d/[^/]+/',
}
DIRECT = {'wtl_sales','mbp_calendar','mbp_multi','culture','fama','mnwr','agora','formaty',
          'uwr_geology','dfn','odra','mdk','nfm_family','wroclavia','zoo_wroclaw','hydropolis','zamek_wydarzenia'}
FOCUSED = {'wtl_sales','mbp_calendar','mbp_multi','culture','kids','simply','go_kids','go_workshops'}


def clean(node):
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def useful(ev):
    url = urlsplit(ev.url)
    label = fold(ev.title)
    if (len(label) < 4 or len(url.path.strip('/')) < 5 or event_is_excluded(ev)
            or JUNK.search(fold(ev.url + ' ' + label)) or CLOSED.search(label)
            or re.fullmatch(r'(?:dla dzieci|wydarzenia|kalendarz|repertuar|aktualnosci|warsztaty|'
                            r'wszystkie wydarzenia|zajecia dla dzieci|zobacz wiecej|kup bilet)',label)):
        return False
    return ev.source_id in FOCUSED or ev.source_id in ('mnwr','fama') or bool(SIGNAL.search(label + ' ' + url.path.lower()))


def cards(src, html, now):
    doc = BeautifulSoup(html, 'html.parser')
    for tag in doc.select('body > header,footer,nav,script,style,aside,.sliced-text'):
        tag.decompose()
    if src.id.startswith('osiedle_wroc_'):
        for link in doc.select('h2 a[href],h3 a[href]'):
            url=urljoin(src.url,link['href'])
            path=urlsplit(url).path
            if re.fullmatch(r'/index\.php/[\w-]+/\d+-[^/]+/?',path):
                yield Event(src.id,clean(link),None,None,url)
        return
    if src.id=='mnwr':
        catalogue = BeautifulSoup(fetch('https://mnwr.pl/category/filtry/warsztaty/'),'html.parser')
        dates = {a['href']:clean(a) for a in catalogue.select('a[href]') if re.search(r'\d{2}\.\d{2}\.20\d\d',clean(a))}
        for article in doc.select('article.education-news'):
            link=article.select_one('a[href]')
            if not link or not SIGNAL.search(fold(clean(article))):
                continue
            url=urljoin(src.url,link['href'])
            title=clean(article.select_one('h2,h3')) or clean(link)
            if len(title)<4:
                title=clean(article.select_one('header'))[:150]
            context=clean(article)[:480]+' '+dates.get(url,'')
            if not re.search('dzieci|maluch|rodzin|przedszkol',fold(context)):
                continue
            yield Event(src.id,title,None,None,url,raw_date_text=context)
        return
    if src.id == 'wtl_sales':
        for row in doc.select('.select-block'):
            name = clean(row.select_one('.select-block-title'))
            desc = clean(row.select_one('.select-block-desc'))
            seats = clean(row.select_one('.select-block-btn'))
            available = re.search(r'(\d+) woln', fold(seats))
            stamp = re.search(r'(\d{4}-\d\d-\d\d) (?:\([^)]*\) )?(\d\d:\d\d)', desc)
            if not name or not stamp or not available or int(available[1]) < 2:
                continue
            start = datetime.fromisoformat(' '.join(stamp.groups())).replace(tzinfo=now.tzinfo)
            yield Event(src.id, name, start, 'Wrocławski Teatr Lalek, Wrocław', src.url,
                        raw_date_text=f'{name} {desc[:1900]} {seats}')
        return
    if src.id.startswith('mbp_'):
        for row in doc.select('tr'):
            a = row.select_one('a[href]')
            cells = row.select('td')
            if not a or len(cells) < 5 or not SIGNAL.search(fold(clean(cells[-1])+' '+clean(a))):
                continue
            url = urljoin(src.url, a['href'])
            if urlsplit(url).hostname != urlsplit(src.url).hostname:
                continue
            yield Event(src.id, clean(a), None, clean(cells[-2]), url, raw_date_text=clean(row))
        return
    seen = set()
    for a in doc.select('article h2 a[href]' if src.id=='fama' else 'a[href]'):
        url = urljoin(src.url, a['href']).split('#')[0]
        u = urlsplit(url)
        if (u.hostname != urlsplit(src.url).hostname or u.scheme != 'https' or url in seen
                or not re.fullmatch(PATHS.get(src.id, r'/[\w]+(?:-[\w]+)+/?'), u.path)):
            continue
        name = clean(a)[:180]
        if src.id=='nfm_family' and not SIGNAL.search(fold(name)):
            continue
        if src.id=='fama' and a.find_parent('article'):
            if not SIGNAL.search(fold(clean(a.find_parent('article')))):
                continue
        if len(name) < 4 or fold(name).startswith(('szczegoly','wiecej','zobacz wiecej','czytaj dalej')):
            name = u.path.strip('/').split('/')[-1].replace('-', ' ')
        if src.id=='kids' and 'klub-rodzica-' in url:
            # This reseller assigns all library workshops to a single, frequently wrong branch.
            continue
        seen.add(url)
        yield Event(src.id, name, None, None, url)


def fetch(url):
    res = requests.get(url, headers={'User-Agent':'WroclawEventsBot/2.0',
                                     'Accept-Language':'pl-PL,pl;q=0.9'}, timeout=(5,12))
    res.raise_for_status()
    return res.content.decode('utf-8','replace')


def read_feed(src, now, days):
    urls = [src.url]
    if src.id == 'wtl_sales':
        later = now + timedelta(days=days)
        if later.month != now.month:
            urls.append(f'{src.url}?y={later.year}&m={later.month}')
    if src.kind == 'wroclaw_go':
        join = '&' if '?' in src.url else '?'
        urls += [f'{src.url}{join}strona={i}' for i in range(2,(src.max_pages or 3)+1)]
    if src.kind == 'krajownik_wroclaw_wydarzenia':
        urls = []
        for i in range(days+1):
            d = (now + timedelta(days=i)).date().isoformat()
            urls.append(f'https://krajownik.pl/wydarzenia?citySlug=wroclaw&dateFrom={d}&dateTo={d}')
    out = {}
    for url in urls:
        try:
            html = fetch(url)
            events = (cards(replace(src,url=url), html, now) if src.kind == 'organiser' or src.id.startswith('osiedle_wroc_')
                      else parser_for_kind(src.kind)(src, html))
            before = len(out)
            for ev in events:
                if urlsplit(ev.url).hostname != urlsplit(url).hostname:
                    continue
                ev = normalize_event(ev)
                if src.id.startswith('osiedle_wroc_') and re.search(r'\b20\d\d\b',ev.title):
                    if not any(str(y) in ev.title for y in (now.year,(now+timedelta(days=days)).year)):
                        continue
                if useful(ev):
                    out[(ev.url,ev.start_at)] = ev
            if len(out)==before and src.kind=='wroclaw_go' and url!=src.url:
                break
        except Exception as exc:
            if not out:
                return [],type(exc).__name__
            break
    return list(out.values()),None


def collect(conn, sources, now, days):
    # Retire June's permanent district bans after the new article parser and TLS recheck.
    # Respect configured switches and current temporary backoff on every host.
    skip = set(get_source_backoff_ids(conn)) | {
        s for s in get_auto_disabled_source_ids(conn) if not s.startswith('osiedle_wroc_')
    }
    pending = []
    for src in sources:
        if not src.enabled or src.id in skip or src.kind in ('facebook_event_search','kino_nh'):
            continue
        if src.id in ('biblioteka_wroclaw','teatr_lalek_wroclaw','wroclaw_go_dla_dzieci'):
            continue  # replaced by branch, sales and corrected kids calendars
        if src.id=='osiedle_wroc_pl':
            continue  # directory only, each local council has its own source
        if src.id=='dfn' and now.month not in (7,8,9,10):
            continue
        pending.append(src)
    # Keep one worker per host, even for sites with many district pages.
    hosts = {}
    for s in pending:
        hosts.setdefault(urlsplit(s.url).hostname, []).append(s)
    # Rotate district pages in three groups to avoid bursts against one host.
    for host in ('osiedle.wroc.pl','www.osiedle.wroc.pl'):
        if len(hosts.get(host,[]))>12:
            hosts[host]=hosts[host][(now.hour//2)%3::3]
    def group(group_sources):
        batch=[]
        for s in group_sources:
            batch.append((s,*read_feed(s,now,days)))
            if len(batch)>=3 and all(row[2] for row in batch[-3:]):
                break
        return batch
    rows = {}
    errors = checked = 0
    with ThreadPoolExecutor(8) as pool:
        for batch in pool.map(group,hosts.values()):
            for src,events,error in batch:
                checked += 1
                n = upsert_source_health(conn,src.id,src.url,ok=not error,
                                         error_kind=error,sample_count=len(events))
                if error:
                    errors += 1
                    set_source_backoff(conn,src.id,consecutive_failures=n)
                else:
                    clear_source_backoff(conn,src.id)
                for ev in events:
                    rows.setdefault((ev.url,ev.start_at),ev)
    conn.commit()
    print('FEEDS',checked,'errors',errors,'leads',len(rows),flush=True)
    return list(rows.values())
