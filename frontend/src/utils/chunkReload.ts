// After a new deployment the old page's chunk names no longer exist on the server. Loading one fails;
// the fix is to load the page again (which fetches the new index.html and chunk names). This reloads
// at most once per short window, so a genuinely broken network can't cause a reload loop.

const KEY = 'bookworm:chunk-reload-at'
const WINDOW_MS = 30_000

const CHUNK_ERROR = /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS|ChunkLoadError|Loading chunk [\w-]+ failed|is not a valid JavaScript MIME type|Expected a JavaScript/i

export function isChunkLoadError(error: unknown): boolean {
  if (!error) return false
  const text = error instanceof Error ? `${error.name}: ${error.message}` : String(error)
  return CHUNK_ERROR.test(text)
}

/** Indirection so tests can observe reloads (jsdom can't stub window.location.reload). */
export const browser = { reload: () => window.location.reload() }

// Set once this page has asked for a reload: the page is about to go away, so asking again (for example when the
// router re-renders the error with a new error object) must keep reporting "reloading", not a failure.
let reloadStarted = false

/** For tests: forget that this page already started a reload. */
export function resetReloadState(): void {
  reloadStarted = false
}

/** Reload the page unless that was already tried moments ago. Returns true when a reload was started. */
export function reloadOnce(): boolean {
  if (reloadStarted) return true
  try {
    const last = Number(window.sessionStorage.getItem(KEY) ?? 0)
    if (Date.now() - last < WINDOW_MS) return false
    window.sessionStorage.setItem(KEY, String(Date.now()))
  } catch {
    return false // no storage: we can't guard against loops, so let the error page offer a manual reload
  }
  reloadStarted = true
  browser.reload()
  return true
}
