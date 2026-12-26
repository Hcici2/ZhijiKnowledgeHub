/**
 * 本地日期与日历计算工具（无外部依赖，严格处理闰年与跨年周边界）
 */

export function formatLocalDate(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function getLocalTodayStr(): string {
  return formatLocalDate(new Date())
}

export function parseLocalDate(dateStr: string): Date {
  const [y, m, d] = dateStr.split('-').map(Number)
  const date = new Date(0)
  date.setFullYear(y || 2026, (m || 1) - 1, d || 1)
  date.setHours(12, 0, 0, 0)
  return date
}

export function shiftDateStr(baseDateStr: string, deltaDays: number): string {
  const d = parseLocalDate(baseDateStr)
  d.setDate(d.getDate() + deltaDays)
  return formatLocalDate(d)
}

export function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0
}

export function getDaysInMonth(year: number, month1Based: number): number {
  const d = new Date(0)
  d.setFullYear(year, month1Based, 0)
  d.setHours(12, 0, 0, 0)
  return d.getDate()
}

export function getIsoWeekLabel(dateStr: string): string {
  const date = parseLocalDate(dateStr)
  const dayNum = (date.getDay() + 6) % 7
  date.setDate(date.getDate() - dayNum + 3)
  const firstThu = new Date(date.getFullYear(), 0, 4, 12, 0, 0)
  const diff = (date.getTime() - firstThu.getTime()) / 86400000
  const week = 1 + Math.round((diff - 3 + ((firstThu.getDay() + 6) % 7)) / 7)
  return `${date.getFullYear()} W${String(week).padStart(2, '0')}`
}

export interface YearHeatmapCell {
  date: string
  inYear: boolean
  month: number // 1-12
}

export interface YearHeatmapGrid {
  weeks: YearHeatmapCell[][]
  monthColumnStarts: { month: number; label: string; colIndex: number }[]
  totalDaysInYear: number
}

const MONTH_LABELS = ['一月', '二月', '三月', '四月', '五月', '六月', '七月', '八月', '九月', '十月', '十一月', '十二月']

/**
 * 构建完整覆盖全年（1月1日至12月31日，含闰年 2/29 及第 53 周）的周一至周日热力图网格
 */
export function buildFullYearHeatmapGrid(year: number): YearHeatmapGrid {
  const jan1 = new Date(year, 0, 1, 12, 0, 0)
  const dec31 = new Date(year, 11, 31, 12, 0, 0)

  // 从 1 月 1 日所在周的周一开始
  const startOffset = (jan1.getDay() + 6) % 7
  const firstMonday = new Date(jan1)
  firstMonday.setDate(jan1.getDate() - startOffset)

  // 到 12 月 31 日所在周的周日结束
  const endOffset = 6 - ((dec31.getDay() + 6) % 7)
  const lastSunday = new Date(dec31)
  lastSunday.setDate(dec31.getDate() + endOffset)

  const weeks: YearHeatmapCell[][] = []
  const monthSeen = new Set<number>()
  const monthColumnStarts: { month: number; label: string; colIndex: number }[] = []

  const cursor = new Date(firstMonday)
  let colIndex = 0
  while (cursor <= lastSunday) {
    const col: YearHeatmapCell[] = []
    for (let d = 0; d < 7; d++) {
      const inYear = cursor.getFullYear() === year
      const month = cursor.getMonth() + 1
      if (inYear && !monthSeen.has(month)) {
        // 尽量把月份标签放在该月 1 日所在的列
        if (cursor.getDate() === 1 || colIndex === 0) {
          monthSeen.add(month)
          monthColumnStarts.push({
            month,
            label: MONTH_LABELS[month - 1],
            colIndex
          })
        }
      }
      col.push({
        date: formatLocalDate(cursor),
        inYear,
        month
      })
      cursor.setDate(cursor.getDate() + 1)
    }
    weeks.push(col)
    colIndex++
  }

  return {
    weeks,
    monthColumnStarts,
    totalDaysInYear: isLeapYear(year) ? 366 : 365
  }
}

/**
 * 基于真实记录日期计算连续打卡天数（当前连续 & 历史最长）
 * 规则：若今天或昨天有记录，从最新有效日向前连续计数；不含未来日期。
 */
export function calculateStreaks(
  uniqueDates: string[],
  todayStr: string
): { current: number; longest: number } {
  const validDates = [...new Set(uniqueDates.filter(d => d <= todayStr))].sort()
  if (validDates.length === 0) return { current: 0, longest: 0 }

  // 计算历史最长连续天数
  let longest = 1
  let run = 1
  for (let i = 1; i < validDates.length; i++) {
    const prev = parseLocalDate(validDates[i - 1])
    const curr = parseLocalDate(validDates[i])
    const diffDays = Math.round((curr.getTime() - prev.getTime()) / 86400000)
    if (diffDays === 1) {
      run++
      if (run > longest) longest = run
    } else if (diffDays > 1) {
      run = 1
    }
  }

  // 计算当前连续天数（今天有记录则从今天起算，否则若昨天有记录则从昨天起算）
  const dateSet = new Set(validDates)
  let anchor: string | null = null
  if (dateSet.has(todayStr)) {
    anchor = todayStr
  } else {
    const yesterday = shiftDateStr(todayStr, -1)
    if (dateSet.has(yesterday)) anchor = yesterday
  }

  let current = 0
  if (anchor) {
    let cursor = anchor
    while (dateSet.has(cursor)) {
      current++
      cursor = shiftDateStr(cursor, -1)
    }
  }

  return { current, longest }
}

export function countRealCharacters(text: string): number {
  return text.replace(/\s+/g, '').length
}

export function estimateReadMinutes(charCount: number): number {
  if (charCount <= 0) return 0
  return Math.max(1, Math.ceil(charCount / 300))
}

export interface SixWeekCalendarCell {
  dateStr: string
  day: number
  inCurrentMonth: boolean
  isPrevMonth: boolean
  isNextMonth: boolean
}

/**
 * 构建完整 6 周（42 格）周一至周日月历网格，支持跨月日期浏览与精确日期定位
 */
export function buildSixWeekMonthGrid(year: number, month1Based: number): SixWeekCalendarCell[] {
  const firstOfMonth = new Date(year, month1Based - 1, 1, 12, 0, 0)
  const startOffset = (firstOfMonth.getDay() + 6) % 7
  const cursor = new Date(firstOfMonth)
  cursor.setDate(firstOfMonth.getDate() - startOffset)

  const cells: SixWeekCalendarCell[] = []
  for (let i = 0; i < 42; i++) {
    const cy = cursor.getFullYear()
    const cm = cursor.getMonth() + 1
    const inCurrentMonth = cy === year && cm === month1Based
    const isPrevMonth = !inCurrentMonth && (cy < year || (cy === year && cm < month1Based))
    cells.push({
      dateStr: formatLocalDate(cursor),
      day: cursor.getDate(),
      inCurrentMonth,
      isPrevMonth,
      isNextMonth: !inCurrentMonth && !isPrevMonth
    })
    cursor.setDate(cursor.getDate() + 1)
  }
  return cells
}

/**
 * 跨日专注时长分摊：将一次计时的有效秒数（排除暂停）按实际起止跨度分摊到对应自然日
 */
export function splitSessionSecondsByDate(
  startedAt: number,
  endedAt: number,
  effectiveSeconds: number
): Record<string, number> {
  if (effectiveSeconds <= 0) return {}
  const safeStart = Math.min(startedAt, endedAt)
  const safeEnd = Math.max(startedAt, endedAt)
  const startDateStr = formatLocalDate(new Date(safeStart))
  const endDateStr = formatLocalDate(new Date(safeEnd))

  if (startDateStr === endDateStr || safeEnd === safeStart) {
    return { [endDateStr]: effectiveSeconds }
  }

  const totalSpanMs = safeEnd - safeStart
  const result: Record<string, number> = {}
  let cursorMs = safeStart
  let allocated = 0

  while (cursorMs < safeEnd) {
    const d = new Date(cursorMs)
    const nextMidnight = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1, 0, 0, 0, 0).getTime()
    const segEnd = Math.min(safeEnd, nextMidnight)
    const dateKey = formatLocalDate(d)
    const ratio = (segEnd - cursorMs) / totalSpanMs
    const sec = segEnd === safeEnd ? Math.max(0, effectiveSeconds - allocated) : Math.round(effectiveSeconds * ratio)
    result[dateKey] = (result[dateKey] ?? 0) + sec
    allocated += sec
    cursorMs = segEnd
  }
  return result
}

export function getWeekStartStr(baseDateStr: string): string {
  const d = parseLocalDate(baseDateStr)
  const offset = (d.getDay() + 6) % 7
  d.setDate(d.getDate() - offset)
  return formatLocalDate(d)
}

export function formatDurationExact(totalSec: number): string {
  const safe = Math.max(0, Math.round(totalSec))
  const h = Math.floor(safe / 3600)
  const m = Math.floor((safe % 3600) / 60)
  const s = safe % 60
  if (h > 0) return `${h} 小时 ${m} 分 ${s} 秒`
  if (m === 0) return `${s} 秒`
  return s === 0 ? `${m} 分钟` : `${m} 分 ${s} 秒`
}

export function formatDateTimeShort(msOrIso: number | string): string {
  const d = typeof msOrIso === 'number' ? new Date(msOrIso) : new Date(msOrIso)
  if (Number.isNaN(d.getTime())) return '—'
  const datePart = formatLocalDate(d)
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${datePart} ${hh}:${mm}`
}

export function formatTimeHMS(ms: number): string {
  const d = new Date(ms)
  if (Number.isNaN(d.getTime())) return '00:00:00'
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}:${String(d.getSeconds()).padStart(2, '0')}`
}
