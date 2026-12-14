"""Only admit a specific future session backed by visible evidence."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from .blocklist import event_blocked
from .child_filter import ChildDecision, _validate_decision
from .discovery import CLOSED, DIRECT
from .event_identity import _MONTHS
from .exclusions import event_is_excluded
from .family import fold
from .models import Event


@dataclass(frozen=True)
class Pick:
    event: Event
    decision: ChildDecision
    facts: dict
    score: int


def day_supported(day, quote, page):
    if not quote or fold(quote) not in fold(page):
        return False
    q = fold(quote)
    if day.isoformat() in q:
        return True
    months = '|'.join(k for k,v in _MONTHS.items() if v==day.month)
    pattern = rf'(?<![\d:])0?{day.day}(?:[./-]0?{day.month}|\s+(?:{months}))(?!\d)(?:[./\s-]+(\d{{4}}))?'
    m = re.search(pattern,q)
    if not m:
        return False
    if m[1]:
        return int(m[1])==day.year
    # A partial date cannot silently borrow a different year from an archived page.
    full = re.search(pattern, fold(page))
    return (str(day.year) in page and (not full or not full[1] or int(full[1])==day.year))


def clock_supported(clock, quote, page):
    if not quote or fold(quote) not in fold(page):
        return False
    return bool(re.search(rf'(?<![\d.])0?{clock.hour}[:.]{clock.minute:02d}(?!\d|\.\d)',quote))


def score(ev, decision, facts, now):
    text = fold(ev.title+' '+decision.event_description+' '+' '.join(
        item['activity_quote'] for item in decision.child_evidence))
    value = 5 if len(decision.suitable_ages_months)>1 else 0
    value += 3 if ev.source_id in DIRECT else 0
    value += 2 if ev.start_at.hour<13 else 0
    value += 1 if ev.start_at.weekday()>=5 else 0
    value += 1 if facts.get('status')=='open' else 0
    value += 1 if facts.get('price') or facts.get('registration') else 0
    if re.search('nauk|laborator|eksperyment|science|scientific|experiment|roboty|konstruk|invention',text):
        value += 3
    if re.search('warsztat|instrument|sensory|interactive|artyst|tworzen|workshop|hands-on|puppet',text):
        value += 2
    if ev.start_at.month in (11,12,1,2,3):
        value += {'indoor':2,'outdoor':-2}.get(facts.get('setting'),0)
    return value


def validate(data, ev, page, prefs, now, days, notice=90):
    if not data or not data.get('is_event') or data.get('status')=='closed' or CLOSED.search(fold(page)):
        return None
    dec = _validate_decision(data,ev,page,prefs)
    if not dec.relevant:
        return None
    def excerpt(key,limit=150):
        s = ' '.join((data.get(key) or '').split())
        return s if s and len(s)<=limit and fold(s) in fold(page) else None

    venue = excerpt('venue') or (ev.venue if ev.venue and fold(ev.venue) in fold(page) else None)
    if not venue or fold(venue)==fold(dec.locality) or not data.get('day') or not data.get('start'):
        return None
    try:
        start = datetime.strptime(data['day']+' '+data['start'],'%Y-%m-%d %H:%M').replace(tzinfo=now.tzinfo)
        end = datetime.strptime(data['end'],'%H:%M').time() if data.get('end') else None
    except ValueError:
        return None
    if not (now+timedelta(minutes=notice)<=start<=now+timedelta(days=days)):
        return None
    if not day_supported(start.date(),data.get('day_quote'),page) or not clock_supported(
            start.time(),data.get('start_quote'),page):
        return None
    if ev.start_at and ev.start_at.hour and start != ev.start_at:
        return None
    if end and (not clock_supported(end,data.get('end_quote'),page) or end<=start.time()):
        return None
    if not time(6)<=start.time()<=time(17,30) or (end and end>time(18,30)):
        return None
    if not end and start.time()>time(17):
        return None
    if not end:
        duration = re.search(r'(?:czas trwania|trwa)\s*:?\s*(?:ok\.?\s*)?(\d+)\s*min',fold(page))
        if duration and start+timedelta(minutes=int(duration[1]))>start.replace(hour=18,minute=30):
            return None
    name = excerpt('title') or ev.title
    if fold(name) in ('klub rodzica','szczegoly','wydarzenia','kup bilet'):
        return None
    event = replace(ev,title=name,start_at=start,venue=venue)
    if event_is_excluded(event) or event_blocked(event,now):
        return None
    facts = {k:excerpt(k) for k in ('price','registration','availability','series')}
    facts.update(setting=data.get('setting'),status=data.get('status') if facts['availability'] else 'unknown',
                 end=end.strftime('%H:%M') if end else None)
    if fold(facts['series'] or '') in ('klub rodzica','dla dzieci','warsztaty','warsztaty dla dzieci'):
        facts['series'] = None
    if facts['price'] and not re.search(r'z[lł]|pln|bezp[lł]at|wolny|darmo|free',facts['price'],re.I):
        facts['price'] = None
    if facts['status']!='open' and facts['availability'] and re.search(
            'kup bilet|zarezerwuj|wybierz',fold(facts['availability'])):
        facts['availability']=None
    return Pick(event,dec,facts,score(event,dec,facts,now))


def render(pick):
    e,d,f = pick.event,pick.decision,pick.facts
    label = 'Both children' if len(d.suitable_ages_months)>1 else (
        'Toddler' if d.suitable_ages_months[0]<36 else 'Preschooler')
    quotes = ' / '.join(dict.fromkeys(p['source_quote'][:90] for p in d.child_evidence))
    timing = e.start_at.strftime('%a %d.%m.%Y %H:%M') + ('–'+f['end'] if f.get('end') else ' · end unconfirmed')
    info = [e.title,timing,e.venue,label+' · '+quotes,d.summary()[:460]]
    for key in ('price','registration','availability'):
        info.append(key.title()+' · '+(f.get(key) or 'unconfirmed'))
    return '\n'.join(info+[e.url])
