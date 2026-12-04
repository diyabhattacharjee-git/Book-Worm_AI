import { Fragment, type ReactNode } from 'react'
import { hideDanglingMarkers, parseBlocks } from '../utils/markdown'

/**
 * A small, safe Markdown renderer for assistant replies: paragraphs, line breaks, bullet and numbered lists,
 * **bold**, *italic* and `code`. It builds React elements only (never raw HTML), so model output cannot inject
 * markup, and it renders half-finished text sensibly while a reply is still streaming in.
 */

// Order matters: bold before italic, code first so its contents are left alone.
const INLINE = /(`[^`\n]+`|\*\*(?=\S)[^\n]*?\S\*\*|__(?=\S)[^\n]*?\S__|\*(?=[^\s*])[^*\n]*?[^\s*]\*|\*[^\s*]\*|(?<![\p{L}\p{N}_])_(?=[^\s_])[^_\n]*?[^\s_]_(?![\p{L}\p{N}_]))/u

function renderInline(text: string, keyPrefix = 'i'): ReactNode[] {
  const out: ReactNode[] = []
  let rest = text
  let n = 0
  while (rest) {
    const m = INLINE.exec(rest)
    if (!m) {
      out.push(rest)
      break
    }
    if (m.index > 0) out.push(rest.slice(0, m.index))
    const token = m[0]
    const key = `${keyPrefix}-${n++}`
    if (token.startsWith('`')) out.push(<code key={key} className="rounded bg-parchment px-1 py-0.5 text-[0.9em]">{token.slice(1, -1)}</code>)
    else if (token.startsWith('**') || token.startsWith('__')) out.push(<strong key={key}>{renderInline(token.slice(2, -2), key)}</strong>)
    else out.push(<em key={key}>{renderInline(token.slice(1, -1), key)}</em>)
    rest = rest.slice(m.index + token.length)
  }
  return out
}

export function Markdown({ text, streaming = false, trailing, className = '' }: { text: string; streaming?: boolean; trailing?: ReactNode; className?: string }) {
  const blocks = parseBlocks(streaming ? hideDanglingMarkers(text) : text)
  const last = blocks.length - 1
  return (
    <div className={`markdown space-y-3 ${className}`}>
      {blocks.map((b, i) => {
        const tail = i === last ? trailing : null
        if (b.kind === 'p') {
          return (
            <p key={i}>
              {b.lines.map((line, j) => <Fragment key={j}>{j > 0 && <br />}{renderInline(line, `${i}-${j}`)}</Fragment>)}
              {tail}
            </p>
          )
        }
        const items = b.items.map((item, j) => <li key={j}>{renderInline(item, `${i}-${j}`)}{j === b.items.length - 1 ? tail : null}</li>)
        return b.kind === 'ul'
          ? <ul key={i} className="list-disc space-y-1 pl-5">{items}</ul>
          : <ol key={i} start={b.start} className="list-decimal space-y-1 pl-5">{items}</ol>
      })}
      {blocks.length === 0 && trailing}
    </div>
  )
}
