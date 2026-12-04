// Every page, the URL it lives at, and who may open it. Pages are separate chunks: the router loads a
// page's chunk *before* it switches to it (so the progress bar shows and the old page never lingers
// half-replaced), and links prefetch the chunk on hover or focus so most switches are instant.

import type { ComponentType } from 'react'
import { matchPath } from 'react-router'

export type PageModule = { default: ComponentType }
export type Guard = 'auth' | 'admin'

export interface PageRoute {
  path: string
  load: () => Promise<PageModule>
  guard?: Guard
}

export const PAGE_ROUTES: PageRoute[] = [
  { path: '/', load: () => import('./pages/Landing') },
  { path: '/discover', load: () => import('./pages/Discover') },
  { path: '/books/:id', load: () => import('./pages/BookDetail') },
  { path: '/books/:id/offers', load: () => import('./pages/BookOffers') },
  { path: '/for-you', load: () => import('./pages/ForYou') },
  { path: '/search', load: () => import('./pages/SmartSearch') },
  { path: '/assistant', load: () => import('./pages/Assistant') },
  { path: '/compare', load: () => import('./pages/Compare') },
  { path: '/plans', load: () => import('./pages/ReadingPlans'), guard: 'auth' },
  { path: '/marketplace', load: () => import('./pages/Marketplace') },
  { path: '/marketplace/find', load: () => import('./pages/UsedSearch') },
  { path: '/marketplace/listings/:id', load: () => import('./pages/ListingDetail') },
  { path: '/sell', load: () => import('./pages/SellBook'), guard: 'auth' },
  { path: '/sell/:id/edit', load: () => import('./pages/SellBook'), guard: 'auth' },
  { path: '/seller', load: () => import('./pages/SellerDashboard'), guard: 'auth' },
  { path: '/sellers/:id', load: () => import('./pages/SellerProfile') },
  { path: '/saved', load: () => import('./pages/Saved'), guard: 'auth' },
  { path: '/todos', load: () => import('./pages/Todos'), guard: 'auth' },
  { path: '/shelf', load: () => import('./pages/Bookshelf'), guard: 'auth' },
  { path: '/history', load: () => import('./pages/History'), guard: 'auth' },
  { path: '/settings', load: () => import('./pages/Settings'), guard: 'auth' },
  { path: '/login', load: () => import('./pages/Login') },
  { path: '/register', load: () => import('./pages/Register') },
  { path: '/forgot-password', load: () => import('./pages/ForgotPassword') },
  { path: '/privacy', load: () => import('./pages/Privacy') },
  { path: '/terms', load: () => import('./pages/Terms') },
  { path: '/contact', load: () => import('./pages/Contact') },
  { path: '/admin', load: () => import('./pages/Admin'), guard: 'admin' },
  { path: '/admin/moderation', load: () => import('./pages/Moderation'), guard: 'admin' },
  { path: '*', load: () => import('./pages/NotFound') },
]

const requested = new Set<string>()

/** Start downloading the chunk for the page at `pathname` (a no-op once requested, or for unknown paths). */
export function prefetchPage(pathname: string): void {
  const route = PAGE_ROUTES.find((r) => r.path !== '*' && matchPath(r.path, pathname))
  if (!route || requested.has(route.path)) return
  requested.add(route.path)
  // A failed prefetch is harmless: the real navigation loads (and reports) it again.
  route.load().catch(() => requested.delete(route.path))
}
