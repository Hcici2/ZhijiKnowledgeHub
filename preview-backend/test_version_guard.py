import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class OptimisticVersionGuardTest(unittest.TestCase):
    def test_record_and_daily_review_reject_stale_base_version(self):
        with tempfile.TemporaryDirectory() as folder:
            backend_dir = Path(__file__).resolve().parent
            env = dict(os.environ)
            env['ZHIJI_DATA_DIR'] = folder
            result = subprocess.run(
                [
                    sys.executable,
                    '-X',
                    'utf8',
                    '-c',
                    '''
from datetime import date
from fastapi import HTTPException
from main import (
    DailyReview,
    RecordCreate,
    RecordUpdate,
    create_record,
    get_daily_review,
    get_db,
    save_daily_review,
    update_record,
)

# 1. Record optimistic concurrency guard
created = create_record(RecordCreate(content='初始正文', title='版本测试'))['record']
rec_id = created['id']
base_ts = created['updated_at'] or created['created_at']

# Matching base succeeds
res1 = update_record(rec_id, RecordUpdate(content='第一次更新', expected_updated_at=base_ts))
assert res1['success'] is True
next_ts = res1['record']['updated_at']

# Simulate remote sync modifying updated_at in DB
with get_db() as db:
    db.execute("UPDATE records SET content = '手机同步更新内容', updated_at = '2026-12-08T17:00:00Z' WHERE id = ?", (rec_id,))

# Stale draft save MUST fail with 409 and NOT overwrite remote content
try:
    update_record(rec_id, RecordUpdate(content='旧草稿内容', expected_updated_at=next_ts))
except HTTPException as exc:
    assert exc.status_code == 409
else:
    raise AssertionError('Expected 409 for stale record expected_updated_at')

with get_db() as db:
    row = db.execute('SELECT content, updated_at FROM records WHERE id = ?', (rec_id,)).fetchone()
    assert row['content'] == '手机同步更新内容'
    assert row['updated_at'] == '2026-12-08T17:00:00Z'

# Same-second writes invalidate a previously confirmed revision.
with get_db() as db:
    token=db.execute("SELECT revision FROM records WHERE id=?",(rec_id,)).fetchone()[0]
    db.execute("UPDATE records SET content='newer' WHERE id=?",(rec_id,))
try:
    update_record(rec_id, RecordUpdate(content='stale',expected_revision=token))
except HTTPException as exc:
    assert exc.status_code==409
else:
    raise AssertionError('Same-second edit was lost')

res_force = update_record(rec_id, RecordUpdate(content='确认覆盖后的正文'))
assert res_force['record']['content'] == '确认覆盖后的正文'

# 2. Daily review optimistic concurrency guard
day = date(2026, 12, 8)
initial_rev = get_daily_review(day)
assert initial_rev['updated_at'] is None

# Simulate phone sync creating the review while PC editor had base None
with get_db() as db:
    db.execute(
        "INSERT INTO daily_reviews (day, content, updated_at) VALUES (?, ?, ?)",
        (day.isoformat(), '手机端写的今日回顾', '2026-12-08T17:01:00Z'),
    )

# Saving stale PC draft expecting None MUST fail with 409 and preserve phone content
try:
    save_daily_review(day, DailyReview(content='电脑旧草稿回顾', expected_updated_at=None))
except HTTPException as exc:
    assert exc.status_code == 409
else:
    raise AssertionError('Expected 409 for stale daily review expected_updated_at')

assert get_daily_review(day)['content'] == '手机端写的今日回顾'

# Saving with latest updated_at succeeds
saved = save_daily_review(day, DailyReview(content='合并后的今日回顾', expected_updated_at='2026-12-08T17:01:00Z'))
assert saved['content'] == '合并后的今日回顾'
assert saved['updated_at'] is not None
with get_db() as db:
    db.execute("UPDATE daily_reviews SET content='newer' WHERE day=?",(day.isoformat(),))
try:
    save_daily_review(day,DailyReview(content='stale',expected_revision=saved['revision']))
except HTTPException as exc:
    assert exc.status_code==409
else:
    raise AssertionError('Same-second review lost')
''',
                ],
                cwd=backend_dir,
                env=env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
