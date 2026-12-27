"""V2 aggregates must be read through the same authenticated workspace as the reader."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class OverviewTest(unittest.TestCase):
    def test_scope_archive_dates_and_paged_excerpts(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", CASE],
                           cwd=Path(__file__).parent, check=True,
                           env={**os.environ, "ZHIJI_DATA_DIR": folder})


CASE = """
from datetime import date
from main import (app, require_session, ui_insights, RecordCreate, create_record, RecordUpdate,
                  update_record, restore_record, delete_record, DailyReview, save_daily_review)

route = next(r for r in app.routes if getattr(r, 'path', None) == '/api/ui/insights')
assert require_session in [d.call for d in route.dependant.dependencies]
day = date(2024, 2, 29)
assert ui_insights(day)['total'] == 0
note = create_record(RecordCreate(note_date=day, content='读书'))['record']['id']
update_record(note, RecordUpdate(pinned=True))
assert ui_insights(day)['days'] == {'2024-02-29': 1}
assert not ui_insights(date(2025, 1, 1))['days']
delete_record(note)
assert not ui_insights(day)['categories']
restore_record(note)
assert sum(c['total'] for c in ui_insights(day)['categories']) == 1
for n in range(17, 30):
    save_daily_review(day.replace(day=n), DailyReview(content='长'*460+str(n)+'%'))
first = ui_insights(day)
second = ui_insights(day, page=2)
assert len(first['featured']) == 420
assert len(first['reviews']) == 12 and first['more']
assert len(second['reviews']) == 1 and not second['more']
assert second['reviews'][0]['day'] == '2024-02-17'
assert len(first['reviews'][0]['excerpt']) == 240 and first['reviews'][0]['size'] == 463
assert [r['day'] for r in ui_insights(day, q='22%')['reviews']] == ['2024-02-22']
assert not ui_insights(day, q="' or 1=1 --")['reviews']
"""
