import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, Link, Outlet, RouterProvider, useParams, type RouteObject } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { routes, toRoute } from '../App'
import { RouteError } from '../components/RouteError'
import { AuthProvider } from '../contexts/AuthContext'
import { ConfirmProvider } from '../contexts/ConfirmContext'
import { ToastProvider } from '../contexts/ToastContext'
import { useGet } from '../hooks/useApi'
import { clearCache } from '../services/queryCache'
import { browser, isChunkLoadError, resetReloadState } from '../utils/chunkReload'

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function withProviders(router: ReturnType<typeof createMemoryRouter>) {
  return render(<ToastProvider><ConfirmProvider><AuthProvider><RouterProvider router={router} /></AuthProvider></ConfirmProvider></ToastProvider>)
}

beforeEach(() => {
  vi.restoreAllMocks()
  clearCache()
  window.sessionStorage.clear()
  resetReloadState()
})

describe('navigating the real app routes', () => {
  function signedOut() {
    return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) =>
      String(input).endsWith('/api/auth/session') ? json(200, { user: null }) : json(404, { detail: 'not mocked' }))
  }

  it('changes the page on every click, without a refresh', async () => {
    signedOut()
    const router = createMemoryRouter(routes, { initialEntries: ['/privacy'] })
    withProviders(router)
    expect(await screen.findByRole('heading', { name: 'Privacy policy' })).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(screen.getAllByRole('link', { name: 'Terms of service' })[0])
    expect(await screen.findByRole('heading', { name: 'Terms of service' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Privacy policy' })).toBeNull()
    await user.click(screen.getAllByRole('link', { name: 'Contact' })[0])
    expect(await screen.findByRole('heading', { name: 'Contact us' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/contact')
  })

  it('supports back and forward', async () => {
    signedOut()
    const router = createMemoryRouter(routes, { initialEntries: ['/privacy'] })
    withProviders(router)
    await screen.findByRole('heading', { name: 'Privacy policy' })
    await act(() => router.navigate('/terms'))
    expect(await screen.findByRole('heading', { name: 'Terms of service' })).toBeInTheDocument()
    await act(() => router.navigate(-1))
    expect(await screen.findByRole('heading', { name: 'Privacy policy' })).toBeInTheDocument()
    await act(() => router.navigate(1))
    expect(await screen.findByRole('heading', { name: 'Terms of service' })).toBeInTheDocument()
  })

  it('opens a direct URL and sends signed-out visitors of a protected page to log in', async () => {
    signedOut()
    const router = createMemoryRouter(routes, { initialEntries: ['/shelf'] })
    withProviders(router)
    await waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    expect(router.state.location.search).toBe(`?next=${encodeURIComponent('/shelf')}`)
  })

  it('shows the not-found page for unknown URLs', async () => {
    signedOut()
    withProviders(createMemoryRouter(routes, { initialEntries: ['/no/such/page'] }))
    expect(await screen.findByText('This page isn’t on our shelves')).toBeInTheDocument()
  })

  it('marks the old page busy while the next page loads, then swaps both together', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    const router = createMemoryRouter([{
      element: <><Outlet /><Link to="/slow">go</Link></>,
      children: [
        toRoute({ path: '/', load: async () => ({ default: () => <h1>Home</h1> }) }),
        toRoute({ path: '/slow', load: async () => { await gate; return { default: () => <h1>Slow page</h1> } } }),
      ],
    }])
    render(<RouterProvider router={router} />)
    await screen.findByRole('heading', { name: 'Home' })
    await userEvent.setup().click(screen.getByRole('link', { name: 'go' }))
    await waitFor(() => expect(router.state.navigation.state).toBe('loading'))
    expect(router.state.location.pathname).toBe('/') // the URL doesn't run ahead of the page
    await act(async () => { release() })
    expect(await screen.findByRole('heading', { name: 'Slow page' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/slow')
    expect(router.state.navigation.state).toBe('idle')
  })
})

describe('a page whose code fails to load (e.g. after a new deployment)', () => {
  const stale = () => Promise.reject(new TypeError('Failed to fetch dynamically imported module: https://x/assets/Page-abc.js'))

  function app(): RouteObject[] {
    return [{
      element: <Outlet />,
      children: [{ errorElement: <RouteError />, children: [toRoute({ path: '/', load: stale })] }],
    }]
  }

  it('recognises chunk errors but not ordinary ones', () => {
    expect(isChunkLoadError(new TypeError('Failed to fetch dynamically imported module: /a.js'))).toBe(true)
    expect(isChunkLoadError(new TypeError('Importing a module script failed.'))).toBe(true)
    expect(isChunkLoadError(new Error('Cannot read properties of undefined'))).toBe(false)
  })

  it('reloads once to fetch the new version', async () => {
    const reload = vi.spyOn(browser, 'reload').mockImplementation(() => undefined)
    render(<RouterProvider router={createMemoryRouter(app())} />)
    expect(await screen.findByText(/Updating BookWorm/)).toBeInTheDocument()
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('does not loop: a second failure right after shows a manual reload instead', async () => {
    window.sessionStorage.setItem('bookworm:chunk-reload-at', String(Date.now()))
    const reload = vi.spyOn(browser, 'reload').mockImplementation(() => undefined)
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    render(<RouterProvider router={createMemoryRouter(app())} />)
    expect(await screen.findByText('This page couldn’t load')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
    expect(reload).not.toHaveBeenCalled()
  })
})

describe('stale responses', () => {
  it('never lets a slow answer for the previous URL replace the current page', async () => {
    const pending = new Map<string, (body: unknown) => void>()
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => new Promise((resolve) => {
      pending.set(String(input), (body) => resolve(json(200, body)))
    }))
    function Book() {
      const { id } = useParams()
      const q = useGet<{ title: string }>(`/api/books/${id}`)
      return <h1>{q.loading ? 'loading' : q.data?.title}</h1>
    }
    const router = createMemoryRouter([{ path: '/books/:id', element: <Book /> }], { initialEntries: ['/books/1'] })
    render(<RouterProvider router={router} />)
    await waitFor(() => expect(pending.has('/api/books/1')).toBe(true))
    await act(() => router.navigate('/books/2'))
    await waitFor(() => expect(pending.has('/api/books/2')).toBe(true))
    await act(async () => { pending.get('/api/books/2')!({ title: 'Second' }) })
    expect(await screen.findByRole('heading', { name: 'Second' })).toBeInTheDocument()
    await act(async () => { pending.get('/api/books/1')!({ title: 'First' }) })
    expect(screen.getByRole('heading', { name: 'Second' })).toBeInTheDocument()
    expect(screen.queryByText('First')).toBeNull()
  })
})
