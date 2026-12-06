import { Bell, CheckCheck, MessageCircle } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { api } from '../services/api'
import { NOTIFICATIONS_CHANGED } from '../services/notifications'
import { relativeTime } from '../utils/format'

export interface AppNotification {
  id: number
  kind: string
  title: string
  body: string | null
  link: string
  inquiry_id: number | null
  read: boolean
  updated_at: string
}

const POLL_MS = 60_000

export function NotificationBell() {
  const [unread, setUnread] = useState(0)
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<AppNotification[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()
  const location = useLocation()

  const refreshCount = useCallback(async () => {
    try {
      setUnread((await api.get<{ unread: number }>('/api/notifications/unread-count')).unread)
    } catch {
      /* keep the last known count */
    }
  }, [])

  // Check on every page change, on focus, when another view marks something read, and every minute.
  useEffect(() => {
    const tick = () => {
      if (document.visibilityState === 'visible') void refreshCount()
    }
    tick()
    const id = window.setInterval(tick, POLL_MS)
    window.addEventListener('focus', tick)
    window.addEventListener(NOTIFICATIONS_CHANGED, tick)
    return () => {
      window.clearInterval(id)
      window.removeEventListener('focus', tick)
      window.removeEventListener(NOTIFICATIONS_CHANGED, tick)
    }
  }, [refreshCount, location.pathname])

  // Close the panel when the reader moves to another page.
  const [seenPath, setSeenPath] = useState(location.pathname)
  if (seenPath !== location.pathname) {
    setSeenPath(location.pathname)
    setOpen(false)
  }

  useEffect(() => {
    if (!open) return
    function onClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  async function load() {
    setLoadFailed(false)
    try {
      const r = await api.get<{ items: AppNotification[]; unread: number }>('/api/notifications')
      setItems(r.items)
      setUnread(r.unread)
    } catch {
      setLoadFailed(true)
    }
  }

  function toggle() {
    const next = !open
    setOpen(next)
    if (next) void load()
  }

  async function openItem(n: AppNotification) {
    setOpen(false)
    if (!n.read) {
      setItems((all) => all?.map((x) => (x.id === n.id ? { ...x, read: true } : x)) ?? null)
      try {
        setUnread((await api.post<{ unread: number }>(`/api/notifications/${n.id}/read`)).unread)
      } catch {
        /* opening the conversation marks it read too */
      }
    }
    navigate(n.link)
  }

  async function readAll() {
    try {
      setUnread((await api.post<{ unread: number }>('/api/notifications/read', { all: true })).unread)
      setItems((all) => all?.map((x) => ({ ...x, read: true })) ?? null)
    } catch {
      /* nothing changed */
    }
  }

  const label = unread ? `Notifications, ${unread} unread` : 'Notifications'
  return (
    <div className="relative" ref={ref}>
      <button onClick={toggle} aria-expanded={open} aria-haspopup="true" aria-label={label} title={label}
        className="relative flex h-9 w-9 items-center justify-center rounded-full border border-line bg-paper text-ink-soft hover:border-ink-soft hover:text-ink">
        <Bell className="h-4 w-4" aria-hidden />
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-rust px-1 text-[10px] font-semibold leading-none text-white" aria-hidden>
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>
      {open && (
        <div role="dialog" aria-label="Notifications" className="absolute right-0 mt-2 w-[min(22rem,calc(100vw-2rem))] overflow-hidden rounded-xl border border-line bg-paper shadow-[var(--shadow-lift)]">
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
            <p className="text-sm font-semibold">Notifications</p>
            {unread > 0 && <button onClick={readAll} className="inline-flex items-center gap-1 text-xs text-forest hover:underline"><CheckCheck className="h-3.5 w-3.5" aria-hidden />Mark all as read</button>}
          </div>
          <div className="max-h-[min(24rem,70dvh)] overflow-y-auto">
            {loadFailed ? <p className="px-4 py-6 text-center text-sm text-muted">Couldn’t load notifications. Please try again.</p>
              : items === null ? <p className="px-4 py-6 text-center text-sm text-muted">Loading…</p>
                : items.length === 0 ? <p className="px-4 py-6 text-center text-sm text-muted">No notifications yet. Messages from buyers and sellers will appear here.</p>
                  : (
                    <ul className="divide-y divide-line">
                      {items.map((n) => (
                        <li key={n.id}>
                          <button onClick={() => openItem(n)} className={`flex w-full gap-3 px-4 py-3 text-left hover:bg-parchment ${n.read ? '' : 'bg-gold-soft/40'}`}>
                            <MessageCircle className={`mt-0.5 h-4 w-4 shrink-0 ${n.read ? 'text-muted' : 'text-gold-dark'}`} aria-hidden />
                            <span className="min-w-0 flex-1">
                              <span className={`user-text block text-sm ${n.read ? 'text-ink-soft' : 'font-semibold text-ink'}`}>{n.title}</span>
                              {n.body && <span className="user-text mt-0.5 block truncate text-xs text-muted">{n.body}</span>}
                              <span className="mt-0.5 block text-xs text-muted">{relativeTime(n.updated_at)}{!n.read && <span className="sr-only"> · unread</span>}</span>
                            </span>
                            {!n.read && <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-rust" aria-hidden />}
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
          </div>
        </div>
      )}
    </div>
  )
}
