/** Pure helpers for the assistant's Markdown: block parsing and plain-text conversion. */

export type Block = { kind: 'p'; lines: string[] } | { kind: 'ul'; items: string[] } | { kind: 'ol'; items: string[]; start: number }

const BULLET = /^\s{0,3}[-*•+]\s+(.*)$/
const NUMBERED = /^\s{0,3}(\d{1,3})[.)]\s+(.*)$/
const HEADING = /^\s{0,3}#{1,6}\s+(.*?)\s*#*$/
const FENCE = /^\s{0,3}(```|~~~)/
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = []
  let current: Block | null = null
  const close = () => {
    if (current) blocks.push(current)
    current = null
  }
  for (const raw of text.replace(/\r\n?/g, '\n').split('\n')) {
    if (FENCE.test(raw) || RULE.test(raw)) {
      close()
      continue
    }
    const line = raw.replace(HEADING, '**$1**').trimEnd()
    if (!line.trim()) {
      close()
      continue
    }
    const bullet = BULLET.exec(line)
    const numbered = bullet ? null : NUMBERED.exec(line)
    const block = current as Block | null
    if (bullet) {
      if (block?.kind === 'ul') block.items.push(bullet[1])
      else {
        close()
        current = { kind: 'ul', items: [bullet[1]] }
      }
    } else if (numbered) {
      if (block?.kind === 'ol') block.items.push(numbered[2])
      else {
        close()
        current = { kind: 'ol', items: [numbered[2]], start: Number(numbered[1]) || 1 }
      }
    } else if (block && block.kind !== 'p' && /^\s+\S/.test(raw)) {
      block.items[block.items.length - 1] += ` ${line.trim()}`  // a wrapped list item
    } else if (block?.kind === 'p') {
      block.lines.push(line.trim())
    } else {
      close()
      current = { kind: 'p', lines: [line.trim()] }
    }
  }
  close()
  return blocks
}

/** While streaming, an opening ** or ` whose closing half hasn't arrived yet is hidden instead of flashing as text. */
export function hideDanglingMarkers(text: string): string {
  let t = text
  if ((t.match(/\*\*/g)?.length ?? 0) % 2 === 1) {
    const at = t.lastIndexOf('**')
    t = t.slice(0, at) + t.slice(at + 2)
  }
  if ((t.match(/`/g)?.length ?? 0) % 2 === 1) {
    const at = t.lastIndexOf('`')
    t = t.slice(0, at) + t.slice(at + 1)
  }
  return t
}

/** The reply as plain words, for screen-reader announcements: no asterisks or list markers read aloud. */
export function toPlainText(text: string): string {
  return parseBlocks(text)
    .flatMap((b) => (b.kind === 'p' ? b.lines : b.items))
    .join(' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/(\*\*|__)(.+?)\1/g, '$2')
    .replace(/(^|[^\p{L}\p{N}])[*_]([^*_]+?)[*_](?=$|[^\p{L}\p{N}])/gu, '$1$2')
    .trim()
}
