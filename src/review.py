"""Bounded evaluation with a content-addressed cache and per-source rotation."""
from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from collections import Counter, defaultdict, deque
from datetime import timedelta
from time import time
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from .child_filter import _explicit_matches, _page_text, extract
from .contract import model
from .discovery import CLOSED, DIRECT, FOCUSED, fetch
from .evidence import validate
from .family import fold, load_family_preferences


def detail(ev):
    if ev.source_id=='wtl_sales':
        return ' '.join((ev.venue,ev.raw_date_text))
    html = fetch(ev.url)
    doc = BeautifulSoup(html,'html.parser')
    for el in doc.select('aside,.related,.related-posts,.cookie-banner,.comments-area,[role=navigation]'):
        el.decompose()
    page = _page_text(str(doc),8500)
    if len(page)<80:
        return ''
    if ev.source_id=='mnwr' and doc.title:
        page += '\n'+doc.title.get_text(' ',strip=True)+' '+(ev.raw_date_text or '')
    if ev.source_id.startswith('mbp_'):
        page += '\nCalendar row: '+ev.raw_date_text
        link=doc.select_one('a[href^="https://www.kupbilecik.pl/pl/event/"]')
        if link:
            try:
                sale=_page_text(fetch(link['href']))
                # Use sales only as a veto. Ignore postage costs and unrelated shows.
                if re.search(r'brak (?:wolnych )?biletow|wszystkie bilety (?:zostaly )?wyprzedane|sprzedaz zakonczona',fold(sale[:2200])):
                    return ''
            except Exception:
                pass
        # The weekly CAL bulletin can announce closures before individual posts.
        if 'jagodno' in fold(ev.raw_date_text):
            index=BeautifulSoup(fetch('https://biblioteka.wroc.pl/filie/centrum-aktywnosci-lokalnej-jagodno/'),'html.parser')
            verified=False
            for a in index.select('a[href*="/harmonogram-dzialan-"]')[:1]:
                if urlsplit(a['href']).hostname=='biblioteka.wroc.pl':
                    bulletin = BeautifulSoup(fetch(a['href']),'html.parser')
                    for line in bulletin.select('li,p'):
                        title = fold(ev.title.split(' – ')[0]).replace('®','')
                        if title in fold(line.text):
                            if CLOSED.search(fold(line.text)) or 'rezerwow' in fold(line.text):
                                return ''
                            verified=True
            if not verified and not re.search('sa wolne miejsca|dostepne miejsca|pozostalo [1-9]',fold(page)):
                return ''
    return page


def ordered(rows, now, days, prefs):
    buckets = defaultdict(deque)
    for e in rows:
        explicit = _explicit_matches(e.title,prefs)
        if explicit==():
            continue
        if e.start_at:
            stamp=e.start_at.astimezone(now.tzinfo)
            if stamp.date()<now.date() or stamp>now+timedelta(days=days) or stamp.hour>17:
                continue
        if e.source_id=='culture':
            match=re.match(r'(\d\d\.\d\d\.\d{4})',e.title)
            if match:
                from datetime import datetime
                if datetime.strptime(match[1],'%d.%m.%Y').date()>(now+timedelta(days=days)).date():
                    continue
        if e.source_id.startswith('mbp_') and 'dla dzieci' not in fold(e.raw_date_text):
            continue
        buckets[e.source_id].append(e)
    keys=sorted(buckets,key=lambda s:(s not in DIRECT,s not in FOCUSED))
    # Reserve the first slots for timed inventory and branch/education programmes.
    for key in ('wtl_sales','mbp_calendar','mnwr'):
        buckets[key]=deque(sorted(buckets[key],key=lambda e:(
            not bool(re.search('dla malych dzieci|rodzinne warsztaty|dla dzieci w wieku [0-5]|dla najmlodszych', fold(e.raw_date_text or ''))),
            not bool(re.search('warsztaty|spotkanie|bajeczki|spektakl|czytanki|sensoplastyka',fold(e.title))))))
        for _ in range(min(5,len(buckets[key]))):
            yield buckets[key].popleft()
    while any(buckets.values()):
        for key in keys:
            if buckets[key]:
                yield buckets[key].popleft()


def review(conn, rows, now, days, notice, limit=28, verbose=False):
    prefs=load_family_preferences()
    conn.execute('CREATE TABLE IF NOT EXISTS reviews (key TEXT PRIMARY KEY, expires INTEGER, data TEXT)')
    conn.execute('DELETE FROM reviews WHERE expires < ?', (time(),))
    conn.commit()
    counts=Counter()
    picks=[]
    with ThreadPoolExecutor(4) as executor:
        tasks=[]
        for ev in ordered(rows,now,days,prefs):
            # Skip recently rejected pages for a few hours. Positive decisions always
            # require a fresh detail fetch, so changed inventory invalidates the cache.
            prefix = json.dumps(['v3',model(),prefs.policy_version,ev.url,ev.raw_date_text,
                                 ev.title,ev.venue,str(ev.start_at),now.date().isoformat()])
            k=hashlib.sha256(prefix.encode()).hexdigest()
            if conn.execute('SELECT 1 FROM reviews WHERE key=?',(k,)).fetchone():
                continue
            if counts['fetched']>=55 or counts['calls']>=limit:
                break
            counts['fetched']+=1
            try:
                page=detail(ev)
            except Exception as exc:
                counts['unreachable']+=1
                if verbose: print('HTTP',ev.source_id,type(exc).__name__)
                continue
            if not page or CLOSED.search(fold(page)):
                counts['empty_or_closed']+=1
                if verbose: print('WITHHOLD',ev.title[:65])
                continue
            key=hashlib.sha256((prefix+page).encode()).hexdigest()
            cached=conn.execute('SELECT data FROM reviews WHERE key=?',(key,)).fetchone()
            if not cached and counts['calls']>=limit:
                continue
            if cached:
                data=json.loads(cached[0])
                counts['cached']+=1
                tasks.append((ev,page,k,key,data,None))
            else:
                counts['calls']+=1
                job=executor.submit(extract,ev,page,prefs,now.date().isoformat())
                tasks.append((ev,page,k,key,None,job))
    for ev,page,k,key,data,job in tasks:
        if job:
            data=job.result()
            if not data:
                counts['failures']+=1
                continue
        try:
            item=validate(data,ev,page,prefs,now,days,notice)
        except (TypeError,ValueError,KeyError):
            counts['invalid']+=1
            continue
        if job:
            conn.execute('INSERT OR REPLACE INTO reviews VALUES(?,?,?)',
                         (key,time()+86400,json.dumps(data)))
        if item:
            picks.append(item)
        else:
            conn.execute('INSERT OR REPLACE INTO reviews VALUES(?,?,?)',(k,time()+10800,'{}'))
        conn.commit()
        if verbose:
            print('REVIEW',ev.source_id,ev.title[:55],item.score if item else '-',
                  data.get('suitable_ages_months'),data.get('day'),data.get('start'),data.get('venue'),
                  data.get('reason','')[:80],flush=True)
    print('REVIEWED',dict(counts),'eligible',len(picks),flush=True)
    if counts['failures']>=4 and not picks:
        raise RuntimeError('Classifier unavailable')
    return picks
