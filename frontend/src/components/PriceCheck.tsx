import { useEffect, useRef, useState } from 'react'
import { api } from '../services/api'
import type { PriceEstimate } from '../types'
import { CONDITION_LABELS, money } from '../utils/format'
import { Skeleton } from './ui'

interface EstimateResponse { estimate: PriceEstimate }

/**
 * What similar copies are listed for on BookWorm. Uses only community listings (never an outside shop);
 * with too few comparable copies it says so instead of suggesting a number. Runs when the seller asks.
 */
export function CommunityPriceCheck({ title, author, isbn, condition, currency, excludeListingId, onUsePrice }: {
  title: string; author: string; isbn: string; condition: string; currency: string
  excludeListingId?: number; onUsePrice?: (price: number) => void
}) {
  const [estimate, setEstimate] = useState<PriceEstimate | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const request = useRef<AbortController | null>(null)

  // The answer belongs to the book that was asked about: clear it when the details change.
  useEffect(() => { setEstimate(null); setError(null) }, [title, author, isbn, condition, currency])
  useEffect(() => () => request.current?.abort(), [])

  async function check() {
    if (busy || !title.trim()) return
    request.current?.abort()
    const ctrl = new AbortController()
    request.current = ctrl
    setBusy(true)
    setError(null)
    try {
      const res = await api.post<EstimateResponse>('/api/marketplace/estimate-price', {
        title: title.trim(), author: author.trim() || null, isbn: isbn.trim() || null, condition, currency,
        exclude_listing_id: excludeListingId ?? null,
      }, { signal: ctrl.signal })
      if (!ctrl.signal.aborted) setEstimate(res.estimate)
    } catch (e) {
      if (!ctrl.signal.aborted) { setEstimate(null); setError((e as Error).message) }
    } finally {
      if (request.current === ctrl) { setBusy(false); request.current = null }
    }
  }

  const usable = estimate && estimate.status === 'ok' && estimate.median !== null && estimate.low !== null && estimate.high !== null

  return (
    <div className="rounded-xl border border-line bg-white p-4 sm:col-span-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold">What do similar copies sell for here?</p>
          <p className="text-xs text-muted">Compares asking prices of the same book in the BookWorm community.</p>
        </div>
        <button type="button" className="btn-outline btn-sm" onClick={check} disabled={busy || !title.trim()}>
          {busy ? 'Checking…' : estimate ? 'Check again' : 'Check community prices'}
        </button>
      </div>
      {!title.trim() && <p className="mt-2 text-xs text-muted">Enter the title first.</p>}
      {error && <p className="mt-2 text-xs text-rust" role="alert">{error}</p>}
      {busy && !estimate && <Skeleton className="mt-3 h-10" />}
      {estimate && (
        <div className="mt-3" aria-live="polite">
          {usable ? (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm">
                Typical asking price for a {CONDITION_LABELS[condition]?.toLowerCase() ?? 'similar'} copy:{' '}
                <strong>{money(estimate.low, estimate.currency)} – {money(estimate.high, estimate.currency)}</strong>
                <span className="text-muted"> ({estimate.n_comparables} comparable listing{estimate.n_comparables === 1 ? '' : 's'})</span>
              </p>
              {onUsePrice && estimate.currency === currency && (
                <button type="button" className="btn-ghost btn-sm" onClick={() => onUsePrice(estimate.median as number)}>
                  Use {money(estimate.median, estimate.currency)}
                </button>
              )}
            </div>
          ) : (
            <p className="text-sm text-muted">
              Not enough comparable listings in the community yet to suggest a fair price
              {estimate.n_comparables > 0 ? ` (found ${estimate.n_comparables})` : ''}. Set the price you think is fair.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
