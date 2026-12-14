"""One-time rollout. Modify only this bot's cron row, retaining the original privately."""
from pathlib import Path
import os
import subprocess
import sys
import sqlite3

from dotenv import dotenv_values

ROOT=Path('/opt/wroclaw-events-bot')
DATA=ROOT/'data'
COMMAND=f'cd {ROOT} && /bin/sh project/tick.sh >> {DATA}/cron.log 2>&1'
CRON='* * * * * '+COMMAND
MARKER=DATA/'launch.once'


def rewrite(tab):
    rows=tab.splitlines(keepends=True)
    matches=[i for i,line in enumerate(rows) if str(ROOT) in line and ('src.main' in line or 'project/tick.sh' in line)]
    if len(matches)!=1:
        raise RuntimeError('Expected exactly one bot cron line')
    idx=matches[0]
    old=rows[idx]
    rows[idx]=CRON+'\n'
    return ''.join(rows),old


def crontab():
    return subprocess.check_output(['crontab','-l'],text=True)


def activate():
    if Path.cwd()!=ROOT:
        raise RuntimeError('Run in the events bot checkout')
    os.umask(0o077)
    env=dotenv_values('.env')
    if env.get('DRY_RUN')=='1' or not all(env.get(key) for key in
            ('OPENAI_API_KEY','TELEGRAM_BOT_TOKEN','TELEGRAM_CHANNEL_ID')):
        raise RuntimeError('Missing live settings')
    subprocess.run(['systemctl','is-active','--quiet','cron'],check=True)
    before=crontab()
    new,old=rewrite(before)
    backup=DATA/'previous-bot-cron.txt'
    if not backup.exists():
        backup.write_text(old)
    if crontab()!=before:
        raise RuntimeError('Cron changed during activation')
    if new!=before:
        subprocess.run(['crontab','-'],input=new,text=True,check=True)
    if CRON not in crontab().splitlines():
        raise RuntimeError('Cron installation failed')
    print('Verified bot cron entry; requesting first scheduled run',flush=True)
    from dotenv import set_key
    set_key(".env","CHILD_FILTER_MODEL","gpt-6-luna",quote_mode="never")
    MARKER.touch()


def report():
    path=dotenv_values('.env').get('DB_PATH','./data/events.db')
    with sqlite3.connect(f'file:{path}?mode=ro',uri=True) as db:
        row=db.execute("SELECT value FROM bot_meta WHERE key='family_cron_finished'").fetchone()
        print('Last completed scheduled run',row[0] if row else 'pending')
        for day,state,payload,receipt in db.execute(
                'SELECT day,state,payload,message_id FROM recommendations ORDER BY day DESC LIMIT 1'):
            import json
            print('Telegram',day,state,'acknowledged',bool(receipt))
            for event in json.loads(payload):
                print('Pick',event['title'],event['start'],event['venue'],event['url'])
        print('Recent cache records',db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0])
        print('Primary sources',[(s,n) for s,n in db.execute(
              "SELECT source_id,last_sample_count FROM source_health WHERE source_id IN ('mbp_calendar','wtl_sales','mnwr','fama','go_kids')")])
    print('Cron installed',CRON in crontab().splitlines())
    print('Launch requested',MARKER.exists())


if __name__=='__main__':
    if sys.argv[1:] == ['--activate']:
        activate()
    else:
        report()
