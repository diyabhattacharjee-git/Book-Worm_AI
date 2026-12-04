import type { ReactNode } from 'react'
import { PageHeader } from './ui'

export function LegalPage({ title, updated, intro, children }: { title: string; updated?: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader eyebrow="BookWorm" title={title}>{updated ? `Last updated ${updated}` : null}</PageHeader>
      <div className="space-y-8 leading-relaxed text-ink-soft">
        {intro && <p>{intro}</p>}
        {children}
      </div>
    </div>
  )
}

export function LegalSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-xl font-semibold text-ink">{title}</h2>
      {children}
    </section>
  )
}

export function Bullets({ items }: { items: ReactNode[] }) {
  return <ul className="list-disc space-y-1 pl-5">{items.map((item, i) => <li key={i}>{item}</li>)}</ul>
}
