import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NotificationBell } from '../components/NotificationBell'
import { Tabs } from '../components/ui'
import { AuthProvider } from '../contexts/AuthContext'
import { ConfirmProvider } from '../contexts/ConfirmContext'
import { ToastProvider } from '../contexts/ToastContext'
import SellerDashboard from '../pages/SellerDashboard'
import { clearCache } from '../services/queryCache'

const USER = { id: 1, email: 'a@b.com', username: 'ana', display_name: 'Ana', role: 'user', is_seller: true, location_city: null, preferences: {} }

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function server(handler: (url: string, method: string, body: unknown) => Response | undefined) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    if (url.endsWith('/api/auth/session')) return json(200, { user: USER })
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    return handler(url, method, body) ?? json(404, { detail: `unhandled ${method} ${url}` })
  })
}

function show(path: string, routes: { path: string; element: ReactNode }[]) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(<ToastProvider><ConfirmProvider><AuthProvider><RouterProvider router={router} /></AuthProvider></ConfirmProvider></ToastProvider>)
}

const posts = (spy: ReturnType<typeof server>, fragment: string) =>
  spy.mock.calls.filter(([u, i]) => String(u).includes(fragment) && i?.method === 'POST').map(([, i]) => JSON.parse(String(i?.body ?? '{}')))

beforeEach(() => {
  vi.restoreAllMocks()
  clearCache()
  Element.prototype.scrollIntoView ??= function scrollIntoView() {}
})

const inquiry = (id: number, status = 'open') => ({
  id, listing_id: 5, listing_title: 'Chokher Bali', listing_status: 'active', buyer: { id: 2, display_name: 'Mallory' },
  seller: { id: 1, display_name: 'Ana' }, message: `Is it available? (${id})`, seller_reply: null, replied_at: null, status,
  created_at: '2026-12-06T10:00:00Z', role: 'seller',
})

describe('Seller messages', () => {
  const dashboard = (inquiries: unknown[]) => ({ listings: [], counts: {}, total_views: 0, open_inquiries: 1, inquiries, disclaimer: 'x' })

  it('offers only "Send reply": the Reply & close option is gone', async () => {
    const spy = server((url, method, body) => {
      if (url.includes('/api/marketplace/seller-dashboard')) return json(200, dashboard([inquiry(7)]))
      if (url.includes('/api/notifications/read')) return json(200, { unread: 0 })
      if (url.includes('/api/marketplace/inquiries/7/reply') && method === 'POST') return json(200, { ...inquiry(7, 'answered'), seller_reply: (body as { reply: string }).reply })
      return undefined
    })
    show('/seller?tab=messages', [{ path: '/seller', element: <SellerDashboard /> }])
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Reply'), 'Yes, still here.')
    expect(screen.queryByRole('button', { name: /close/i })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Send reply' }))
    await waitFor(() => expect(posts(spy, '/inquiries/7/reply')).toEqual([{ reply: 'Yes, still here.' }]))
  })

  it('a legacy closed conversation can still be answered', async () => {
    server((url) => {
      if (url.includes('/api/marketplace/seller-dashboard')) return json(200, dashboard([inquiry(8, 'closed')]))
      if (url.includes('/api/notifications/read')) return json(200, { unread: 0 })
      return undefined
    })
    show('/seller?tab=messages', [{ path: '/seller', element: <SellerDashboard /> }])
    expect(await screen.findByRole('button', { name: 'Send reply' })).toBeInTheDocument()
  })

  it('a notification link opens the conversation, highlights it and marks it read', async () => {
    const spy = server((url) => {
      if (url.includes('/api/marketplace/seller-dashboard')) return json(200, dashboard([inquiry(7), inquiry(9)]))
      if (url.includes('/api/notifications/read')) return json(200, { unread: 0 })
      return undefined
    })
    show('/seller?tab=messages&inquiry=9', [{ path: '/seller', element: <SellerDashboard /> }])
    const item = await screen.findByText('Is it available? (9)')
    expect(item.closest('li')).toHaveClass('ring-2')
    await waitFor(() => expect(posts(spy, '/api/notifications/read')).toContainEqual({ inquiry_ids: [7, 9] }))
  })
})

describe('Notification bell', () => {
  const note = { id: 3, kind: 'message', title: 'Mallory sent you a message about “Chokher Bali”', body: 'Is it available?', link: '/seller?tab=messages&inquiry=9', inquiry_id: 9, read: false, updated_at: '2026-12-06T10:00:00Z' }

  it('shows the unread count, lists notifications and opens the conversation', async () => {
    const spy = server((url, method) => {
      if (url.includes('/api/notifications/unread-count')) return json(200, { unread: 2 })
      if (url.endsWith('/api/notifications') && method === 'GET') return json(200, { items: [note], unread: 2 })
      if (url.includes('/api/notifications/3/read')) return json(200, { unread: 1 })
      return undefined
    })
    show('/', [{ path: '/', element: <NotificationBell /> }, { path: '/seller', element: <p>Seller messages page</p> }])
    const user = userEvent.setup()
    const bell = await screen.findByRole('button', { name: 'Notifications, 2 unread' })
    await user.click(bell)
    const panel = await screen.findByRole('dialog', { name: 'Notifications' })
    await user.click(await within(panel).findByText(/sent you a message/))
    expect(await screen.findByText('Seller messages page')).toBeInTheDocument()
    expect(posts(spy, '/api/notifications/3/read')).toHaveLength(1)
  })

  it('marks everything read', async () => {
    const spy = server((url, method) => {
      if (url.includes('/api/notifications/unread-count')) return json(200, { unread: 1 })
      if (url.endsWith('/api/notifications') && method === 'GET') return json(200, { items: [note], unread: 1 })
      if (url.endsWith('/api/notifications/read')) return json(200, { unread: 0 })
      return undefined
    })
    show('/', [{ path: '/', element: <NotificationBell /> }])
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Notifications, 1 unread' }))
    await user.click(await screen.findByRole('button', { name: 'Mark all as read' }))
    expect(await screen.findByRole('button', { name: 'Notifications' })).toBeInTheDocument()
    expect(posts(spy, '/api/notifications/read')).toEqual([{ all: true }])
  })
})

describe('Tabs', () => {
  it('never overflows vertically, so no scrollbar appears under the tab strip', () => {
    render(<Tabs label="Listing status" value="a" onChange={() => {}} tabs={[{ value: 'a', label: 'Active', count: 1 }, { value: 'b', label: 'Messages', count: 1 }]} />)
    const strip = screen.getByRole('tablist')
    expect(strip).toHaveClass('overflow-y-hidden')
    for (const tab of screen.getAllByRole('tab')) expect(tab.className).not.toMatch(/-mb-px/)
  })
})
