import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { Markdown } from '../components/Markdown'
import { ApiError, parseSseBlock, streamSse } from '../services/api'
import { hideDanglingMarkers, parseBlocks, toPlainText } from '../utils/markdown'

describe('Markdown', () => {
  it('renders paragraphs, line breaks, lists and emphasis as elements', () => {
    const { container } = render(<Markdown text={'Try **these**:\n\n- *Dune* by Frank Herbert\n- `Emma`\n\n1. First\n2. Second\nline two'} />)
    expect(container.querySelector('strong')?.textContent).toBe('these')
    expect(container.querySelectorAll('ul li')).toHaveLength(2)
    expect(container.querySelector('ul li em')?.textContent).toBe('Dune')
    expect(container.querySelector('code')?.textContent).toBe('Emma')
    expect(container.querySelectorAll('ol li')).toHaveLength(2)
    expect(container.querySelector('ol')?.getAttribute('start')).toBe('1')
  })

  it('never turns text into HTML', () => {
    const { container } = render(<Markdown text={'<script>alert(1)</script><a href="javascript:x">link</a> [click](http://evil.test)'} />)
    expect(container.querySelector('script, a')).toBeNull()
    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument()
  })

  it('keeps underscores inside words and lone asterisks as text', () => {
    const { container } = render(<Markdown text={'snake_case_name costs 2 * 3 = 6'} />)
    expect(container.querySelector('em')).toBeNull()
    expect(container.textContent).toBe('snake_case_name costs 2 * 3 = 6')
  })

  it('hides an unfinished ** or ` while the reply is still arriving', () => {
    expect(hideDanglingMarkers('A **bold cla')).toBe('A bold cla')
    expect(hideDanglingMarkers('A **bold** claim')).toBe('A **bold** claim')
    expect(hideDanglingMarkers('use `cod')).toBe('use cod')
    const { container } = render(<Markdown text="Reading **slow" streaming trailing={<span data-testid="caret" />} />)
    expect(container.textContent).toBe('Reading slow')
    expect(container.querySelector('p [data-testid="caret"]')).not.toBeNull()
  })

  it('turns headings into bold lines and drops code fences and rules', () => {
    expect(parseBlocks('## Picks\n```\n---\nDune')).toEqual([{ kind: 'p', lines: ['**Picks**'] }, { kind: 'p', lines: ['Dune'] }])
  })

  it('gives screen readers plain words', () => {
    expect(toPlainText('Try **Dune**:\n- *Emma*\n- `Persuasion`')).toBe('Try Dune: Emma Persuasion')
  })
})

describe('Server-Sent Events', () => {
  it('parses an event block and ignores comments', () => {
    expect(parseSseBlock('event: delta\ndata: {"text":"Hi"}')).toEqual({ event: 'delta', data: { text: 'Hi' } })
    expect(parseSseBlock(': stream open')).toBeNull()
    expect(parseSseBlock('data: plain')).toEqual({ event: 'message', data: 'plain' })
  })

  it('reassembles events split anywhere across network chunks, CRLF included', async () => {
    const raw = ': stream open\r\n\r\nevent: start\r\ndata: {"persisted":false}\r\n\r\nevent: delta\ndata: {"text":"Héllo 📚"}\n\nevent: done\ndata: {"ok":true}\n\n'
    const bytes = new TextEncoder().encode(raw)
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        for (let i = 0; i < bytes.length; i += 3) c.enqueue(bytes.slice(i, i + 3))  // splits multi-byte characters too
        c.close()
      },
    })
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }))
    const seen: [string, unknown][] = []
    await streamSse('/api/x', {}, (e, d) => seen.push([e, d]))
    expect(seen).toEqual([['start', { persisted: false }], ['delta', { text: 'Héllo 📚' }], ['done', { ok: true }]])
  })

  it('sends the CSRF header and turns an HTTP error into ApiError', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Slow down' }), { status: 429, headers: { 'Retry-After': '9' } }))
    const err = await streamSse('/api/x', { a: 1 }, () => undefined).catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 429, message: 'Slow down', retryAfter: 9 })
    const init = spy.mock.calls[0][1] as RequestInit
    expect((init.headers as Record<string, string>)['X-Requested-With']).toBe('XMLHttpRequest')
    expect(init.credentials).toBe('include')
  })

  it('stops reading when the handler throws', async () => {
    let cancelled = false
    const body = new ReadableStream<Uint8Array>({
      start(c) { c.enqueue(new TextEncoder().encode('event: error\ndata: {"message":"no"}\n\n')) },
      cancel() { cancelled = true },
    })
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(body, { status: 200 }))
    await expect(streamSse('/api/x', {}, () => { throw new Error('stop') })).rejects.toThrow('stop')
    await vi.waitFor(() => expect(cancelled).toBe(true))
  })
})
