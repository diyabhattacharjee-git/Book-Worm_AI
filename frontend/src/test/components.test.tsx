import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { BookCover } from '../components/books'
import { DealCard, PriceEstimateCard, WorkflowStatus } from '../components/marketplace'
import type { Deal, PriceEstimate } from '../types'
import { coverSrc } from '../utils/covers'

const deal: Deal = {
  listing: {
    uid: 'community:1', provider: 'community', provider_label: 'BookWorm community', is_external: false, is_sample: false, title: 'Atomic Habits (Hardcover)',
    author: null, isbn: '9780735211292', edition_text: null, condition: 'very_good', price: 12.5, currency: 'USD', shipping_cost: null,
    shipping_known: false, total_known_cost: 12.5, total_cost_complete: false, delivery: 'shipping', location: 'Austin', country: 'US',
    seller_name: 'bookshop', seller_id: 7, image_url: null, url: '/marketplace/listings/1', status: 'active', listed_at: null,
    fetched_at: new Date().toISOString(), match: 'exact', match_confidence: 1, validation_issues: [],
  },
  deal: { uid: 'community:1', score: 0.7, group: 'near_match', components: {}, reasons: ['Exact edition match (ISBN)'], cautions: ['No photos'], unmet: ['Shipping unknown: may exceed budget'], price_verdict: { verdict: 'unknown', text: 'n/a' } },
  quality: { score: 60, level: 'fair', flags: ['No photos'], breakdown: { completeness: 20 } },
}

describe('BookCover', () => {
  it('renders a designed placeholder when there is no cover URL', () => {
    render(<BookCover title="Dune" authors={['Frank Herbert']} url={null} />)
    expect(screen.getByRole('img', { name: /no cover available for dune/i })).toBeInTheDocument()
    expect(screen.getByText('Dune')).toBeInTheDocument()
  })
  it('uses the real cover image when available, through the cover proxy', () => {
    render(<BookCover title="Dune" size="lg" url="https://covers.openlibrary.org/b/isbn/1-L.jpg" />)
    const img = screen.getByAltText('Cover of Dune')
    expect(img).toHaveAttribute('src', `/api/covers?url=${encodeURIComponent('https://covers.openlibrary.org/b/isbn/1-L.jpg')}`)
    expect(img).toHaveAttribute('loading', 'eager')
  })

  it('asks for the medium cover on cards and loads it lazily', () => {
    render(<BookCover title="Emma" url="https://covers.openlibrary.org/b/isbn/2-L.jpg" />)
    const img = screen.getByAltText('Cover of Emma')
    expect(img.getAttribute('src')).toContain(encodeURIComponent('2-M.jpg'))
    expect(img).toHaveAttribute('loading', 'lazy')
  })

  it('uses other images (such as seller photos) as they are', () => {
    expect(coverSrc('/api/media/listings/abc.jpg')).toBe('/api/media/listings/abc.jpg')
    expect(coverSrc('https://res.cloudinary.com/x/image/upload/a.jpg')).toBe('https://res.cloudinary.com/x/image/upload/a.jpg')
    expect(coverSrc('http://books.google.com/books/content?id=a&img=1')).toBe(`/api/covers?url=${encodeURIComponent('http://books.google.com/books/content?id=a&img=1')}`)
    expect(coverSrc(null)).toBeNull()
  })

  it('falls back to the designed placeholder when the cover is missing', () => {
    render(<BookCover title="Persuasion" url="https://covers.openlibrary.org/b/isbn/3-M.jpg" />)
    fireEvent.error(screen.getByAltText('Cover of Persuasion'))
    expect(screen.getByRole('img', { name: 'No cover available for Persuasion' })).toBeInTheDocument()
  })
})

describe('WorkflowStatus', () => {
  it('shows only steps that actually started, with their state', () => {
    render(<WorkflowStatus running steps={[
      { step: 'understand', label: 'Understanding your request', status: 'running' },
      { step: 'understand', label: 'Understanding your request', status: 'completed', duration_ms: 12, summary: 'book: Dune' },
      { step: 'identify', label: 'Identifying the book', status: 'running' },
    ]} />)
    expect(screen.getByText('Understanding your request')).toBeInTheDocument()
    expect(screen.getByText('book: Dune')).toBeInTheDocument()
    expect(screen.getByText('Identifying the book')).toBeInTheDocument()
    expect(screen.queryByText('Ranking deals')).not.toBeInTheDocument()
  })
})

describe('DealCard', () => {
  it('marks incomplete totals and cautions and links to the community listing', () => {
    render(<MemoryRouter><DealCard deal={deal} rank={1} /></MemoryRouter>)
    expect(screen.getByText('(incomplete)')).toBeInTheDocument()
    expect(screen.getByText('Shipping unknown: may exceed budget')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View listing' })).toHaveAttribute('href', '/marketplace/listings/1')
    expect(screen.getByText(/price: not enough data/i)).toBeInTheDocument()
  })

  it('never renders a link to an outside site', () => {
    for (const url of ['https://www.ebay.com/itm/1', '//evil.example/x', 'javascript:alert(1)']) {
      const { unmount } = render(<MemoryRouter><DealCard deal={{ ...deal, listing: { ...deal.listing, url } }} rank={1} /></MemoryRouter>)
      expect(screen.queryByRole('link')).toBeNull()
      unmount()
    }
  })
})

describe('PriceEstimateCard', () => {
  it('refuses to show a range when data is insufficient', () => {
    const est: PriceEstimate = {
      status: 'insufficient_data', currency: 'INR', condition: 'good', low: null, median: null, high: null, n_comparables: 1, tier: null,
      confidence: null, confidence_score: null, sources: {}, comparables: [], excluded_other_currency: 0,
      limitations: ['Based on current asking prices, not completed sales.'], explanation: 'Insufficient data to estimate reliably: found 1.',
    }
    render(<PriceEstimateCard estimate={est} />)
    expect(screen.getByText('Insufficient data to estimate reliably')).toBeInTheDocument()
    expect(screen.queryByText(/confidence$/)).not.toBeInTheDocument()
  })
})
