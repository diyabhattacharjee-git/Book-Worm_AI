// Covers from the catalogue's image hosts load through BookWorm's own /api/covers, which checks the URL,
// caches the image at the CDN and turns a missing cover into a 404 the page replaces with a placeholder.
// Seller photos (our own storage) and anything else are used as they are.

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''
const PROXIED = /^https?:\/\/(covers\.openlibrary\.org|books\.google\.com|books\.googleusercontent\.com)\//i
const OPEN_LIBRARY_LARGE = /^(https?:\/\/covers\.openlibrary\.org\/.+)-L\.jpg$/i

export type CoverSize = 'sm' | 'md' | 'lg'

export function coverSrc(url: string | null | undefined, size: CoverSize = 'md'): string | null {
  if (!url) return null
  // Open Library's large covers are several times the bytes; cards only need the medium one.
  const sized = size === 'lg' ? url : url.replace(OPEN_LIBRARY_LARGE, '$1-M.jpg')
  return PROXIED.test(sized) ? `${BASE}/api/covers?url=${encodeURIComponent(sized)}` : sized
}
