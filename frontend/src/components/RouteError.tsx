import { RefreshCw, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { isRouteErrorResponse, Link, useRouteError } from 'react-router'
import NotFound from '../pages/NotFound'
import { isChunkLoadError, reloadOnce } from '../utils/chunkReload'
import { EmptyState, Spinner } from './ui'

/** Shown in place of a page that failed to load or crashed. The header and footer stay usable. */
export function RouteError() {
  const error = useRouteError()
  const chunk = isChunkLoadError(error)
  const [reloading, setReloading] = useState(chunk)

  useEffect(() => {
    if (chunk) setReloading(reloadOnce())
    else console.error(error) // for whoever opens the console; users only see the friendly message
  }, [chunk, error])

  if (isRouteErrorResponse(error) && error.status === 404) return <NotFound />
  if (reloading) return <div className="py-24 text-center"><Spinner label="Updating BookWorm" /></div>
  return (
    <div className="mx-auto max-w-xl py-10" role="alert">
      <EmptyState icon={<TriangleAlert className="h-6 w-6" />} title={chunk ? 'This page couldn’t load' : 'Something went wrong on this page'}
        action={
          <div className="flex gap-2">
            <button type="button" className="btn-primary" onClick={() => window.location.reload()}><RefreshCw className="h-4 w-4" aria-hidden />Reload</button>
            <Link to="/" className="btn-outline">Go home</Link>
          </div>
        }>
        {chunk ? 'Check your connection, then reload the page.' : 'Reloading usually fixes it. If it keeps happening, please let us know.'}
      </EmptyState>
    </div>
  )
}
