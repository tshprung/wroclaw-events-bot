from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo
import requests

from src.contract import FORMAT
from src.delivery import deliver, shortlist
from src.discovery import cards, useful
from src.evidence import validate, render
from src.family import load_family_preferences
from src.models import Event, Source
from src.storage import connect
from src.telegram import TelegramClient

NOW=datetime(2026,12,14,9,tzinfo=ZoneInfo('Europe/Warsaw'))
EV=Event('mbp_calendar','Mali badacze',None,None,'https://biblioteka.wroc.pl/mali-badacze/')
TEXT='Mali badacze. Filia nr 23, Wrocław. 19.12.2026 10:00–11:00. Warsztaty naukowe dla dzieci 1-6 lat. 15 zł. Obowiązują zapisy.'
DATA=dict(is_event=True,is_cinema_screening=False,title=EV.title,venue='Filia nr 23',
          participation_access='open_family_activity',locality='Wrocław',location_evidence='Wrocław',
          day='2026-12-19',day_quote='19.12.2026',start='10:00',start_quote='10:00',
          end='11:00',end_quote='11:00',confidence=.94,event_description='Science workshop',
          price='15 zł',registration='Obowiązują zapisy',availability=None,status='unknown',
          reason='age',setting='indoor',series=None,suitable_ages_months=[20,60],
          child_evidence=[dict(age_months=a,evidence_type='explicit_age',source_quote='1-6 lat',
                               activity_quote='Warsztaty naukowe') for a in (20,60)])


def pick(page=TEXT,**kw):
    return validate(dict(DATA,**kw),EV,page,load_family_preferences(),NOW,10)


class Evidence(TestCase):
    def test_strict_contract(self):
        obj=FORMAT['json_schema']['schema']
        self.assertEqual(set(obj['required']),set(DATA))
        self.assertFalse(obj['additionalProperties'])

    def test_two_children_and_unknowns(self):
        p=pick(price='free',availability='places available',status='open')
        self.assertIn('Both children',render(p))
        self.assertIsNone(p.facts['price'])
        self.assertEqual(p.facts['status'],'unknown')
        self.assertIn('Obowiązują zapisy',render(p))

    def test_source_support(self):
        for kw in [dict(day='2026-12-20'),dict(start='11:00'),dict(venue='Filia 10'),
                   dict(day=None),dict(start=None),dict(status='closed'),dict(is_event=False)]:
            self.assertIsNone(pick(**kw))

    def test_inventory(self):
        for label in ('Brak miejsc','WYPRZEDANE','brak biletów','Zapisy zamknięte'):
            self.assertIsNone(pick(TEXT+' '+label))

    def test_bedtime(self):
        self.assertIsNone(pick(TEXT+' 19:00',end='19:00',end_quote='19:00'))
        self.assertIsNone(pick(TEXT+' 17:30',start='17:30',start_quote='17:30',end=None))

    def test_age(self):
        self.assertIsNone(pick(TEXT.replace('1-6','6-9')))
        self.assertIsNone(pick(TEXT.replace('Warsztaty','Konferencja')))

    def test_ignore_navigation(self):
        for name in ('Ustawienia cookies','Wydarzenia','Polityka prywatności'):
            self.assertFalse(useful(replace(EV,title=name)))

    def test_theatre_inventory_not_shared(self):
        src=Source('wtl_sales','','https://bilety.teatrlalek.wroclaw.pl/rezerwacja/termin.html','organiser')
        row='<div class="select-block"><h2 class="select-block-title">A (4+)</h2><div class="select-block-desc">2026-12-19 (sobota) 10:00</div><div class="select-block-btn">3 wolne</div></div>'
        result=list(cards(src,row+row.replace('3 wolne','Brak biletów').replace('A (','B ('),NOW))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0].start_at.hour,10)
        self.assertNotIn('B (',result[0].raw_date_text)

    def test_library_row(self):
        src=Source('mbp_calendar','','https://biblioteka.wroc.pl/wydarzenia/','organiser')
        html='<tr><td>19.12.2026</td><td>10:00</td><td><a href="/abc/">ABC!</a></td><td>Filia nr 23</td><td>Dla dzieci</td></tr>'
        ev=list(cards(src,html,NOW))[0]
        self.assertIn('19.12.2026',ev.raw_date_text)
        self.assertEqual(ev.venue,'Filia nr 23')


class Delivery(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=str(Path(tmp.name)/'test.db')
        self.conn=connect(self.db)
        self.addCleanup(self.conn.close)
        self.settings=Mock(dry_run=False)
        self.client=Mock()
        self.client.send_message.return_value=345
        self.p=pick()

    def send(self,picks):
        return deliver(self.conn,picks,NOW,self.settings,self.client)

    def test_no_message(self):
        self.assertEqual(self.send([]),0)
        self.assertEqual(self.send([replace(self.p,score=3)]),0)
        self.settings.dry_run=True
        self.assertEqual(self.send([self.p]),0)
        self.client.send_message.assert_not_called()
        self.assertEqual(len(shortlist(self.conn,[self.p],NOW)),1)

    def test_two_max_and_daily_cap(self):
        picks=[replace(self.p,event=replace(self.p.event,title='ABC '+str(i),venue='Stage '+str(i),
               url=EV.url+str(i),start_at=self.p.event.start_at+timedelta(days=i))) for i in range(3)]
        self.assertEqual(self.send(picks),2)
        self.assertEqual(self.send([self.p]),0)
        self.client.send_message.assert_called_once()

    def test_cross_run_and_weekly_series(self):
        self.assertEqual(self.send([self.p]),1)
        db=connect(self.db)
        self.addCleanup(db.close)
        for days,name in [(0,'Completely renamed show'),(7,'Mali badacze | 26.12')]:
            ev=replace(self.p.event,title=name,start_at=self.p.event.start_at+timedelta(days=days),url=EV.url+'other/')
            self.assertEqual(shortlist(db,[replace(self.p,event=ev)],NOW+timedelta(days=1)),[])

    def test_telegram_failure_retry(self):
        self.client.send_message.side_effect=RuntimeError()
        with self.assertRaises(RuntimeError): self.send([self.p])
        self.client.send_message.side_effect=None
        self.assertEqual(self.send([self.p]),1)

    def test_uncertain_delivery_held(self):
        self.client.send_message.side_effect=requests.Timeout()
        with self.assertRaises(RuntimeError): self.send([self.p])
        self.assertEqual(self.send([self.p]),0)

    def test_ack(self):
        with patch('src.telegram.requests.post') as post:
            post.return_value.status_code=200
            post.return_value.json.return_value={'ok':True,'result':{'message_id':17}}
            self.assertEqual(TelegramClient('fake').send_message('test','message'),17)

class Rollout(TestCase):
    def test_isolated_cron_edit(self):
        from project.activate import rewrite,CRON
        other='5 4 * * * /other-job\n'
        source=other+'# 5 6-22/2 * * * cd /opt/wroclaw-events-bot && python -m src.main\n'
        new,old=rewrite(source)
        self.assertEqual(new,other+CRON+'\n')
        self.assertEqual(rewrite(new)[0],new)
        with self.assertRaises(RuntimeError): rewrite(other)

    def test_upper_bound(self):
        from src.child_filter import _explicit_matches
        self.assertEqual(_explicit_matches('dzieci w wieku do lat 2',load_family_preferences()),(20,))

    def test_branch_closure(self):
        from src.review import detail
        e=replace(EV,title='Mały Picasso',raw_date_text='CAL Jagodno')
        with patch('src.review.fetch',side_effect=[
                '<main>'+TEXT+'</main>','<a href="https://biblioteka.wroc.pl/harmonogram-dzialan-1/">week</a>',
                '<ul><li>Mały Picasso | Brak miejsc</li></ul>']):
            self.assertEqual(detail(e),'')

    def test_latest_inventory(self):
        from src.review import review
        with connect(':memory:') as db, patch('src.review.detail',side_effect=[TEXT,TEXT,TEXT+' Brak miejsc']), \
                patch('src.review.extract',return_value=DATA) as call:
            row=replace(EV,raw_date_text='Dla dzieci')
            for n in (1,1,0):
                self.assertEqual(len(review(db,[row],NOW,10,90)),n)
            call.assert_called_once()

    def test_museum_join(self):
        src=Source('mnwr','','https://mnwr.pl/category/edukacja/','organiser')
        doc='<article class="education-news"><header><a href="/abc-123/"><h2>Kolory</h2></a></header>Warsztaty dla dzieci</article>'
        with patch('src.discovery.fetch',return_value='<a href="https://mnwr.pl/abc-123/">Pawilon 19.12.2026</a>'):
            e=list(cards(src,doc,NOW))[0]
        self.assertIn('19.12.2026',e.raw_date_text)

    def test_district_articles_instead_of_menu(self):
        src=Source('osiedle_wroc_gajowice','','https://osiedle.wroc.pl/index.php/gajowice','generic_links')
        html='<a href="/wydarzenia/">Kalendarz</a><h2><a href="/index.php/gajowice/999-warsztaty">Warsztaty dla maluchów</a></h2>'
        self.assertEqual([e.title for e in cards(src,html,NOW)],['Warsztaty dla maluchów'])

    def test_retire_permanent_district_ban_keep_backoff(self):
        from src.discovery import collect
        src=Source('osiedle_wroc_brochow','','https://osiedle.wroc.pl/index.php/brochow','generic_links')
        with connect(':memory:') as db, patch('src.discovery.get_auto_disabled_source_ids',return_value=[src.id]), \
                patch('src.discovery.read_feed',return_value=([],None)) as read:
            collect(db,[src],NOW,10)
            with patch('src.discovery.get_source_backoff_ids',return_value=[src.id]):
                collect(db,[src],NOW,10)
            read.assert_called_once()
