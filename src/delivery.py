"""Receipt ledger independent of listing expiry. One Warsaw-day digest, zero to two picks."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import requests
from rapidfuzz.fuzz import ratio, token_set_ratio
from .dedupe import fingerprint, same_event_occurrence
from .evidence import render
from .family import fold
from .models import Event
from .storage import get_bot_meta_value, insert_event_if_new, set_bot_meta_value


def normal(label):
    label=re.sub(r'\b\d{1,2}[./:-]\d\d(?:[./-]\d{2,4})?\b|\b\d+\s*\+|\b20\d\d\b',' ',fold(label or ''))
    label=re.sub(r'\b(?:poniedzialek|wtorek|sroda|czwartek|piatek|sobota|niedziela|'
                 r'stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|wrzesnia|'
                 r'pazdziernika|listopada|grudnia|cykl|spotkanie nr|edycja)\b',' ',label)
    return ' '.join(re.findall(r'[a-z0-9]+',label))


def identity(item):
    e=item.event
    return dict(title=e.title,venue=e.venue,start=e.start_at.isoformat(),url=e.url,
                series=normal(item.facts.get('series')),
                activity=normal(item.decision.child_evidence[0]['activity_quote']))


def repeats(a,b):
    def event(row):
        return Event('',row['title'],datetime.fromisoformat(row['start']) if row['start'] else None,
                     row['venue'],row['url'])
    x,y=event(a),event(b)
    if x.start_at and y.start_at and same_event_occurrence(x,y,x.start_at.tzinfo):
        return True
    p,q=normal(x.title),normal(y.title)
    v,w=normal(x.venue),normal(y.venue)
    similar_site=bool(v and w and token_set_ratio(v,w)>=85)
    if re.search(r'filia (?:nr )?\d+',v) and re.search(r'filia (?:nr )?\d+',w):
        similar_site=re.search(r'filia (?:nr )?(\d+)',v)[1]==re.search(r'filia (?:nr )?(\d+)',w)[1]
    same_time=x.start_at and x.start_at==y.start_at
    if same_time and similar_site:
        return True  # also avoid simultaneous competing activities in the same venue
    if same_time and min(len(p),len(q))>=12 and token_set_ratio(p,q)>=90:
        return True
    if a['series'] and a['series']==b['series'] and similar_site:
        return True
    url=urlsplit(x.url)
    if url.path!='' and 'termin.html' not in url.path and x.url.split('?')[0]==y.url.split('?')[0]:
        if not url.query or x.url==y.url or similar_site:
            return True
    if p and p==q and (len(p)>=12 or similar_site or not v or not w):
        return True
    if similar_site and min(len(p),len(q))>=9 and (ratio(p,q)>=85 or token_set_ratio(p,q)>=95):
        return True
    return bool(similar_site and len(a['activity'])>35 and ratio(a['activity'],b['activity'])>=92)


def init_ledger(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS recommendations (
                 day TEXT PRIMARY KEY, state TEXT NOT NULL, payload TEXT NOT NULL, message_id INTEGER)''')
    if not get_bot_meta_value(conn,'legacy_seen_v1'):
        legacy=[dict(title=t,venue=v,start=s,url=u,series='',activity='')
                for t,v,s,u in conn.execute('SELECT title,venue,start_at,url FROM events')]
        set_bot_meta_value(conn,'legacy_seen_v1',json.dumps(legacy))
    conn.commit()


def shortlist(conn,picks,now):
    init_ledger(conn)
    day=now.date().isoformat()
    if conn.execute('SELECT 1 FROM recommendations WHERE day=?',(day,)).fetchone():
        return []
    history=json.loads(get_bot_meta_value(conn,'legacy_seen_v1'))
    for payload, in conn.execute('SELECT payload FROM recommendations'):
        history.extend(json.loads(payload))
    selected=[]
    for item in sorted(picks,key=lambda p:(-p.score,p.event.start_at)):
        if item.score<5 or item.event.start_at<=now:
            continue
        key=identity(item)
        if any(repeats(key,past) for past in history):
            continue
        if selected and (abs(item.event.start_at-selected[0].event.start_at)<timedelta(minutes=90)
                         or len(render(item))+len(render(selected[0]))>3900):
            continue
        if len(render(item))>3900:
            continue
        selected.append(item)
        history.append(key)
        if len(selected)==2:
            break
    return selected


def deliver(conn, picks, now, settings, telegram):
    selected=shortlist(conn,picks,now)
    if settings.dry_run or not selected:
        return 0
    day=now.date().isoformat()
    msg='\n\n'.join(render(item) for item in selected)
    with conn:
        cur=conn.execute('INSERT OR IGNORE INTO recommendations VALUES(?,?,?,NULL)',
                         (day,'pending',json.dumps([identity(i) for i in selected])))
        if not cur.rowcount:
            return 0
    try:
        receipt=telegram.send_message(settings.telegram_channel_id,msg)
    except RuntimeError:
        # Explicit API rejection (e.g. permissions, rate limit) is safe to retry.
        with conn:
            conn.execute('DELETE FROM recommendations WHERE day=? AND state="pending"',(day,))
        raise RuntimeError('Telegram explicitly rejected the digest') from None
    except requests.RequestException:
        raise RuntimeError('Telegram transport uncertain; held to avoid duplicate') from None
    if type(receipt) is not int or receipt<=0:
        raise RuntimeError('No Telegram message ID; held for inspection')
    with conn:
        conn.execute("UPDATE recommendations SET state='sent',message_id=? WHERE day=?",(receipt,day))
        for item in selected:
            insert_event_if_new(conn,fingerprint(item.event),item.event)
    print('Telegram acknowledged digest, recommendations:',len(selected),flush=True)
    return len(selected)
