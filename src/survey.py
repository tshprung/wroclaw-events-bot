"""Small reproducible offline-labelled benchmark on publicly documented programmes."""
import os
from time import monotonic
from dotenv import dotenv_values
from .models import Event
from .family import load_family_preferences
from .child_filter import extract, _validate_decision, _fetch_event_context
import requests

def benchmark():
    prefs = load_family_preferences()
    os.environ["OPENAI_API_KEY"] = dotenv_values("/opt/wroclaw-events-bot/.env")["OPENAI_API_KEY"]
    cases = [
      ('Klub Rodzica','https://kulturalnie.wroclaw.pl/wydarzenia/klub-rodzica-19/',(20,)),
      ('Bulwarowe czytanki | 11.12 i 18.12','https://biblioteka.wroc.pl/bulwarowe-czytanki-11-12-i-18-12/',(60,)),
      ('Świąteczny pająk','https://mnwr.pl/swiateczny-pajak-2/',()),
    ]
    for title,url,expected in cases:
        ev=Event("test",title,None,None,url)
        page=_fetch_event_context(requests.Session(),ev,True)
        print('CASE',title,len(page),expected)
        if len(page)<180: continue
        for model in ('gpt-6-luna','gpt-6.1-terra','gpt-5-mini'):
            os.environ["CHILD_FILTER_MODEL"]=model
            t=monotonic()
            data=extract(ev,page,prefs,'2026-12-14')
            if data:
                dec=_validate_decision(data,ev,page,prefs)
                actual=dec.suitable_ages_months if dec.relevant else ()
                print('BENCH',model,round(monotonic()-t,2),actual==expected,actual, *[data.get(k) for k in ('title','day','day_quote','start','venue','status')])
            else: print('ERROR',model)
if __name__=="__main__": benchmark()
