import assert from 'node:assert/strict'
import test from 'node:test'
import { siteDomain, taskSection } from '../src/modulePresentation.ts'

test('task sections preserve the existing time-aware overdue decision and completed state', () => {
  const today = '2026-12-03'
  const classify = (due_date, overdue = false, completed_at = null) => taskSection({ due_date, completed_at }, today, overdue)
  assert.equal(classify(today), '今天')
  assert.equal(classify(today, true), '逾期')
  assert.equal(classify('2026-12-04'), '即将到期')
  assert.equal(classify(null), '未安排')
  assert.equal(classify('2026-12-01', false, today), '已完成')
})

test('bookmark source is derived locally and never exposes URL credentials or queries', () => {
  assert.equal(siteDomain('https://user:pass@example.org/path?q=123'), 'example.org')
  assert.equal(siteDomain('file://example.org/path'), '')
  assert.equal(siteDomain('incomplete'), '')
})
