// How the legal pages show an operator detail: the value, or a clearly marked placeholder (see utils/legal.ts).

import type { ReactNode } from 'react'

/** A value the site owner still has to supply, visibly marked so it can't be mistaken for real details. */
export function Placeholder({ children }: { children: ReactNode }) {
  return (
    <span className="rounded border border-dashed border-gold-dark bg-gold-soft px-1.5 py-0.5 text-sm text-gold-dark" data-placeholder>
      To be added by the site owner: {children}
    </span>
  )
}

export function LegalValue({ value, label, mail = false }: { value: string | null; label: string; mail?: boolean }) {
  if (!value) return <Placeholder>{label}</Placeholder>
  return mail ? <a className="link" href={`mailto:${value}`}>{value}</a> : <span className="user-text">{value}</span>
}
