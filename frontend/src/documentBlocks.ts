type ListItem = { text: string; number?: number; checked?: boolean }
type Block =
  | { kind: 'paragraph' | 'quote' | 'code'; text: string }
  | { kind: 'heading'; level: number; anchor: number; text: string }
  | { kind: 'image'; src: string; alt: string; external: boolean }
  | { kind: 'ol' | 'ul'; items: ListItem[] }

function imageSource(value: string) {
  if (/^\/api\/attachments\/[\w-]+\/file$/.test(value)) return value
  try {
    const url = new URL(value)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch { /* Keep malformed image references readable as text. */ }
}

export function documentBlocks(source: string): Block[] {
  const blocks: Block[] = []
  const lines = source.split('\n')
  let offset = 0
  let fence = ''
  let code: string[] = []
  let separated = true
  for (const raw of lines) {
    const line = raw.replace(/\r$/, '')
    const anchor = offset
    offset += raw.length + 1
    const token = /^ {0,3}(~{3,}|\x60{3,})(.*)$/.exec(line)
    if (fence) {
      if (token && token[1]![0] === fence[0] && token[1]!.length >= fence.length && !token[2]!.trim()) {
        blocks.push({kind:'code', text:code.join('\n')})
        fence = ''
        code = []
      } else code.push(line)
      continue
    }
    if (token) { fence = token[1]!; continue }
    if (!line.trim()) { separated = true; continue }
    const previous = separated ? undefined : blocks.at(-1)
    separated = false
    const heading = /^ {0,3}(#{1,6})[ \t]+(.*)$/.exec(line)
    if (heading) {
      blocks.push({kind:'heading', level:heading[1]!.length, anchor, text:heading[2]!.replace(/\s+#+\s*$/, '')})
      continue
    }
    const item = /^ {0,3}(?:(\d{1,9})[.)]|[-*+])[ \t]+(.*)$/.exec(line)
    if (item) {
      const kind = item[1] ? 'ol' : 'ul'
      const task = kind === 'ul' && /^\[([ xX])\]\s*(.*)$/.exec(item[2]!)
      const entry: ListItem = {text:task ? task[2]! : item[2]!}
      if (task) entry.checked = task[1] !== ' '
      if (item[1]) entry.number = Number(item[1])
      if (previous?.kind === kind) previous.items.push(entry)
      else blocks.push({kind, items:[entry]})
      continue
    }
    const image = /^!\[([^\]]*)\]\((\S+)\)$/.exec(line.trim())
    const src = image && imageSource(image[2]!)
    if (image && src) { blocks.push({kind:'image', src, alt:image[1]!, external:!src.startsWith('/api/attachments/')}); continue }
    const quote = /^ {0,3}> ?(.*)$/.exec(line)
    const kind = quote ? 'quote' : 'paragraph'
    const text = quote ? quote[1]! : line
    if (previous?.kind === kind) previous.text += '\n' + text
    else blocks.push({kind, text})
  }
  if (fence) blocks.push({kind:'code', text:code.join('\n')})
  return blocks
}
