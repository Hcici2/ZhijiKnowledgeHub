/** Decorative edge dates are derived locally; only this month's API counts are available. */
export function adjacentMonthDays(year: number, month: number, leading: number, days: number) {
  const previous = new Date(2000, 0, 1, 12)
  previous.setFullYear(year, month - 1, 0)
  const end = previous.getDate()
  return {
    before: Array.from({ length: leading }, (_, i) => end - leading + 1 + i),
    after: Array.from({ length: 42 - leading - days }, (_, i) => i + 1),
  }
}
