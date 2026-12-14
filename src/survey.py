from .main import _load_sources
from .review import review
from .storage import connect
from .discovery import collect
from .evidence import render
from dotenv import dotenv_values
from datetime import datetime
from zoneinfo import ZoneInfo
import os
os.environ['OPENAI_API_KEY']=dotenv_values('/opt/wroclaw-events-bot/.env')['OPENAI_API_KEY']
now=datetime.now(ZoneInfo("Europe/Warsaw"))
from .delivery import shortlist
from .review import detail
from .family import fold
conn=connect(':memory:')
sources=_load_sources('config/sources_family.yaml')+_load_sources('config/sources_phase1.yaml')
rows=collect(conn,sources,now,10)
for ev in rows:
    if 'pan-niebieski' in ev.url:
        print('DATE',ev.title,detail(ev)[-510:])
for item in shortlist(conn,review(conn,rows,now,10,90,limit=16,verbose=True),now):
    print('MATCH',item.score,render(item))
