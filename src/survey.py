from .discovery import fetch,cards,useful
from .main import _load_sources
from .child_filter import _page_text
from datetime import datetime
from bs4 import BeautifulSoup
for src in _load_sources('config/sources_family.yaml'):
    if src.id not in ['mnwr','mdk','fama','nfm_family']: continue
    doc=BeautifulSoup(fetch(src.url),'html.parser')
    if src.id=='mdk':
        print('MDK',[a['href'] for a in doc.select('a[href]') if '2026' in a['href']][:5])
    for a in doc.select('a[href]'):
        if any(t in a['href'] for t in ('/pan-niebieski-na','/klub-rodzica-od','event/13713')):
            print('META',src.id,a['href'],[(p.name,p.get('class'),len(p.text),' '.join(p.stripped_strings)[:145]) for p in list(a.parents)[:6]])
            if src.id=='mnwr':
                print('BLUE',_page_text(fetch(a['href']))[:1550])
            break
for u in ['https://www.kupbilecik.pl/pl/event/229315/wroclaw/klub-rodzica','https://biblioteka.wroc.pl/wydarzenia/?branch=132','https://biblioteka.wroc.pl/filie/centrum-aktywnosci-lokalnej-jagodno/','https://biblioteka.wroc.pl/wydarzenia/?branch=1804']:
    try:
        html=fetch(u)
        print('EXTRA',u,_page_text(html)[:790])
        print('ARTICLES',[a['href'] for a in BeautifulSoup(html,'html.parser').select('a[href]') if any(t in a['href'] for t in ('/harmonogram-dzialan-','/maly-atlas-kotow','/bulwarowe-czytanki','/filie/') )][:7])
    except Exception as e: print(type(e).__name__)
