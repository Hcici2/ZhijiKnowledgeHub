import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4
from fastapi import HTTPException
from timer import Action, Correction, active, apply, correct, describe, migrate, reconcile, stats, stamp


class FocusClock(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'sample.sqlite'
        self.open()
        self.db.executescript("""CREATE TABLE records(id INTEGER PRIMARY KEY,deleted_at TEXT);
            CREATE TABLE note_tasks(id INTEGER PRIMARY KEY,title TEXT,record_id INTEGER,completed_at TEXT);
            INSERT INTO records VALUES(1,NULL);
            INSERT INTO note_tasks VALUES (1,'复盘',1,NULL),(2,'学习',1,NULL);""")
        migrate(self.db)
        self.t = int(datetime(2026,12,2,23,59).timestamp())

    def open(self):
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def command(self,action,at=0,tid=1,**args):
        r=active(self.db)
        cmd=Action(action=action,run_id=r['id'] if r else None,op_id=uuid4(),**args)
        apply(self.db,tid,cmd,self.t+at)
        return cmd

    def test_deadline_policies_after_restart(self):
        for policy in ('stop','complete','continue'):
            with self.subTest(policy=policy):
                self.command('start',seconds=300,policy=policy)
                self.command('pause',100)
                self.command('resume',200)
                self.db.commit()
                self.db.close()
                self.open()
                reconcile(self.db,self.t+399)
                self.assertIsNotNone(active(self.db))
                reconcile(self.db,self.t+480)
                reconcile(self.db,self.t+500)
                if policy=='continue':
                    self.assertEqual(describe(self.db,active(self.db),self.t+500)['work'],400)
                    self.command('stop',500)
                r=self.db.execute('SELECT * FROM timer_run ORDER BY rowid DESC LIMIT 1').fetchone()
                self.assertEqual(r['end'],self.t+(500 if policy=='continue' else 400))
                e=self.db.execute("SELECT effective,written FROM timer_event WHERE run_id=? AND kind='due'",(r['id'],)).fetchall()
                self.assertEqual(list(map(tuple,e)),[(self.t+400,self.t+480)])
                self.assertEqual(bool(self.db.execute('SELECT completed_at FROM note_tasks WHERE id=1').fetchone()[0]),policy=='complete')
                self.db.execute('UPDATE note_tasks SET completed_at=NULL')
                self.t+=1000

    def test_history_stats_corrections_clock_and_conflicts(self):
        cmd=self.command('start')
        apply(self.db,1,cmd,self.t)
        with self.assertRaises(HTTPException): self.command('start',tid=2)
        with self.assertRaises(HTTPException): self.command('pause',-10)
        self.command('pause',90)
        self.command('resume',100)
        self.command('pause',120)
        self.command('resume',150)
        r=active(self.db)
        self.command('stop',180)
        result=describe(self.db,self.db.execute('SELECT * FROM timer_run').fetchone(),self.t+500)
        self.assertEqual((result['work'],result['pause'],result['span']),(140,40,180))
        totals=stats(self.db,date(2026,12,3),self.t+500)
        self.assertEqual((totals['day'],totals['items'][0]['record_id'],totals['month']),(80,1,140))
        c=Correction(interval_id=result['intervals'][0]['id'],start=self.t+20,end=self.t+90,reason='漏按开始',op_id=uuid4())
        correct(self.db,r['id'],c,self.t+500)
        correct(self.db,r['id'],c,self.t+500)
        self.assertEqual(stats(self.db,date(2026,12,2),self.t+500)['day'],40)
        self.command('start',600)
        self.db.execute("UPDATE note_tasks SET completed_at='done' WHERE id=1")
        self.assertIsNone(active(self.db))
        self.assertEqual(self.db.execute('SELECT count(*) FROM timer_run').fetchone()[0],2)

    def test_reminder_does_not_start_and_trash_stops(self):
        self.db.execute('UPDATE timer_task SET start=?,end=?,remind=? WHERE task_id=2',(self.t+600,self.t+900,self.t))
        reconcile(self.db,self.t+100)
        reconcile(self.db,self.t+700)
        self.assertIsNone(active(self.db))
        self.assertEqual(self.db.execute("SELECT count(*) FROM timer_event WHERE kind='reminder'").fetchone()[0],1)
        self.command('start')
        self.db.execute("UPDATE records SET deleted_at='trash' WHERE id=1")
        self.assertIsNone(active(self.db))
        self.db.execute("UPDATE records SET deleted_at=NULL WHERE id=1")
        self.command('start',at=100,tid=2)
        self.db.execute("UPDATE note_tasks SET deleted_at='2026-12-03T00:01:00+08:00' WHERE id=2")
        self.assertIsNone(active(self.db))
        self.assertEqual(self.db.execute("SELECT count(*) FROM timer_run WHERE task_id=2").fetchone()[0],1)

    def test_same_boot_uses_elapsed_time_after_crash_and_clock_adjustment(self):
        with patch('timer.BOOT','synthetic-boot'), patch('timer.elapsed',return_value=100):
            self.command('start',seconds=300)
        self.db.commit()
        self.db.close()
        self.open()
        with patch('timer.BOOT','synthetic-boot'), patch('timer.elapsed',return_value=250), patch('timer.time.time',return_value=self.t-7200):
            self.assertEqual(stamp(self.db),self.t+150)
            reconcile(self.db,stamp(self.db),self.t-7200)
            self.assertIsNotNone(active(self.db))
        with patch('timer.BOOT','synthetic-boot'), patch('timer.elapsed',return_value=450):
            reconcile(self.db,stamp(self.db),self.t+9000)
            e=self.db.execute("SELECT effective,written FROM timer_event WHERE kind='due'").fetchone()
            self.assertEqual(tuple(e),(self.t+300,self.t+9000))

