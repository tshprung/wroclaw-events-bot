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
        links = {}
        for a in body.select('a[href]'):
            title = ' '.join(a.stripped_strings)
            if len(title)>5: links[a['href']] = title[:85]
        return key, (r.status_code, r.url,len(links),[(v,k[:115]) for k,v in links.items() if len(k)>10][:24])
    except Exception as e: return key, type(e).__name__

with ThreadPoolExecutor(5) as pool:
    for key, row in pool.map(inspect, [["culture","https://strefakultury.pl/event/?date_from=&date_to=&event_type%5B%5D=dla-dzieci"],["fama","https://fama.wroc.pl/kalendarz/"],["mnwr","https://mnwr.pl/category/edukacja/aktualnosci-edukacyjne/"],["club","https://biblioteka.wroc.pl/projekty/klub-rodzica/"],["kids","https://kulturalnie.wroclaw.pl/wydarzenia/dzieci/"],["creator","https://centrumtworczosci.pl/"],["mag","https://www.magnoliapark.pl/pl-PL/aktualnosci"],["science","https://www.festiwal.wroc.pl/events/"],["go_kids","https://www.wroclaw.pl/go/wydarzenia/dla-dzieci"],["go_workshops","https://www.wroclaw.pl/go/wydarzenia/zajecia-dla-dzieci"],["agora","https://www.ckagora.pl/"],["formaty","https://klubformaty.pl/"],["nfm_kids","https://www.nfm.wroclaw.pl/repertuar"],["mdk","https://mdk-krzyki.pl/"],["dbp","https://www.dbp.wroc.pl/"],["odra","https://odracentrum.org/"],["tickets","https://www.kupbilecik.pl/imprezy/Wrocław/dla-dzieci/"],["lalek","https://www.teatrlalek.wroclaw.pl/pl/repertuar-bilety-2"],["mbp","https://biblioteka.wroc.pl/wydarzenia/"],["bakara","https://bakara.pl/"],["simply","https://simplygo.pl/wydarzenia/wroclaw/dla-dzieci"],["map","https://meetmap.pl/wydarzenia/wroclaw/dla-dzieci-i-rodzin"]]):
        print('CHECK',key,row)
