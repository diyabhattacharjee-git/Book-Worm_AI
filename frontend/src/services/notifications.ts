import { api } from './api'

/** Fired after something marked notifications read elsewhere (e.g. a conversation was opened). */
export const NOTIFICATIONS_CHANGED = 'bookworm:notifications-changed'

/** Mark the notifications for these conversations read, then let the bell refresh. Failures are silent. */
export async function markConversationsRead(inquiryIds: number[]) {
  if (!inquiryIds.length) return
  try {
    await api.post('/api/notifications/read', { inquiry_ids: inquiryIds.slice(0, 100) })
    window.dispatchEvent(new Event(NOTIFICATIONS_CHANGED))
  } catch {
    /* the bell will catch up on its next check */
  }
}
