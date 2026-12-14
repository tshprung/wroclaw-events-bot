from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
import requests, re
from .main import _load_all_sources
from .sources.parsers import parser_for_kind

def inspect(pair):
    key, url = pair
    try:
        r = requests.get(url, timeout=12,headers={'User-Agent':'WroclawEventsBot/1.0'})
        body = BeautifulSoup(r.content,'html.parser')
        for tag in body.select('nav,header,footer,script,style'): tag.decompose()
        print("PAGE",key,r.status_code,r.url,' '.join(body.stripped_strings)[:1700])
        if key in ['mbp','wtl','fama','nfm','meet','multi','mag','forms','fest','dbp','tickets']:
            links = [(a['href'][:105],' '.join(a.stripped_strings)[:55]) for a in body.select('a[href]') if re.search('rodzi|dziec|czytank|przygoda|warsztat|festiwal|wydarzen|maluch|klub-|koncerty|bilet|multicentr',str(a).lower())]
            print('LINKS',key,links[:17])
        for a in body.select('tr,article'):
            t=' '.join(a.stripped_strings)
            if (key=='mbp' and 'dzieci' in t.lower()) or key=='wtl':
                print('ROW', key,str(a)[:1200].replace('\n',' '));break
        return key, 'OK'
    except Exception as e: return key, type(e).__name__
with ThreadPoolExecutor(5) as pool:
    for key, row in pool.map(inspect, [["mbp","https://biblioteka.wroc.pl/wydarzenia/"],["club","https://kulturalnie.wroclaw.pl/wydarzenia/klub-rodzica-19/"],["read","https://biblioteka.wroc.pl/bulwarowe-czytanki-11-12-i-18-12/"],["wtl","https://bilety.teatrlalek.wroclaw.pl/rezerwacja/termin.html"],["fama","https://fama.wroc.pl/"],["strefa","https://strefakultury.pl/event/firlej-dzieciom-dziadek/"],["multi","https://biblioteka.wroc.pl/filie/multicentrum/"],["nfm","https://www.nfm.wroclaw.pl/repertuar"],["mag","https://www.magnoliapark.pl/pl-PL/aktualnosci"],["dbp","https://www.wbp.wroc.pl/"],["forms","https://wkformaty.pl/"],["fest","https://www.festiwal.wroc.pl/"],["mall","https://www.wroclavia.pl/aktualnosci"],["tickets","https://www.kupbilecik.pl/miasto/Wrocław/"],["meet","https://meetmap.pl/wydarzenia/wroclaw/dla-dzieci-i-rodzin"]]):
        print('CHECK',key,row)
