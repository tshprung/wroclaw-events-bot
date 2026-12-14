import requests,re
from bs4 import BeautifulSoup
from .discovery import fetch,cards,useful
from .main import _load_sources
from datetime import datetime
for source in _load_sources('config/sources_family.yaml'):
    if source.id not in ['fama','nfm_family','mdk','wroclavia','mbp_calendar']: continue
    doc=BeautifulSoup(fetch(source.url),'html.parser')
    print('CARD',source.id,[(x.title[:40],useful(x)) for x in cards(source,str(doc),datetime.now())][:10])
    print('DETAIL',source.id,[(a.get('href','')[:115],a.text.strip()[:30]) for a in doc.select('a[href]') if re.search('dzieci|wydarzen|aktualnosci-i|rodzica|mlodych|/page/|kategor|malucha|poranki|smyk',str(a).lower())][:17])
    if source.id=='mbp_calendar':
        print('PAGES',[(x.get('name'),x.get('value'),str(x)[:120]) for x in doc.select('select,input[type=hidden]')][:15])
        print('BRANCH',[(a.text.strip(),a.get('value')) for a in doc.select('option') if re.search('Jagodno|Filia nr (4|23|29|44)$|dzieci',a.text.strip())])
for u in ['https://biblioteka.wroc.pl/spotkanie-przy-hustawkach-15-12/','https://biblioteka.wroc.pl/maly-picasso-tworcze-zajecia-dla-dzieci-11/','https://biblioteka.wroc.pl/sensoplastyka-16/','https://mnwr.pl/pan-niebieski-na-jednej-nodze/','https://www.festiwal.wroc.pl/wydarzenia/','https://www.festiwal.wroc.pl/program-2026/']:
    try:
        doc=BeautifulSoup(fetch(u),'html.parser')
        for el in doc.select('nav,footer,header,script,style'): el.decompose()
        print('BODY',u,' '.join(doc.stripped_strings)[:1000])
        print('TICKETS',[a['href'][:130] for a in doc.select('a[href]') if re.search('kupbilecik|/harmonogram|/events/|/program|zapisy',a['href'])][:6])
    except Exception as exc: print(type(exc).__name__)
