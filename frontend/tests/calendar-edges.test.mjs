import assert from 'node:assert/strict'
import test from 'node:test'
import { adjacentMonthDays } from '../src/calendarEdges.ts'

test('workspace calendar spans six weeks across leap years and year boundaries', () => {
  const march = adjacentMonthDays(2024, 3, 4, 31)
  assert.deepEqual(march.before, [26, 27, 28, 29])
  assert.deepEqual(march.after, [1, 2, 3, 4, 5, 6, 7])
  assert.deepEqual(adjacentMonthDays(2023, 1, 6, 31).before, [26, 27, 28, 29, 30, 31])
  const february = adjacentMonthDays(2021, 2, 0, 28)
  assert.equal(february.before.length + 28 + february.after.length, 42)
})
