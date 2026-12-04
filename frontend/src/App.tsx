import { createBrowserRouter, RouterProvider, type RouteObject } from 'react-router'
import { RequireAdmin, RequireAuth } from './components/guards'
import { RouteError } from './components/RouteError'
import { Spinner } from './components/ui'
import { AuthProvider } from './contexts/AuthContext'
import { ConfirmProvider } from './contexts/ConfirmContext'
import { ToastProvider } from './contexts/ToastContext'
import { AppLayout } from './layouts/AppLayout'
import { PAGE_ROUTES, type PageRoute } from './routeTable'

function PageSpinner() {
  return <div className="py-24 text-center"><Spinner /></div>
}

/**
 * Route-level `lazy` (not React.lazy + Suspense): the router fetches the page's chunk before it commits
 * the navigation, so the URL and the page change together, `useNavigation()` reports the wait (the
 * layout shows a progress bar), and a failed chunk reaches `errorElement` instead of leaving the old
 * page on screen with nothing happening.
 */
export function toRoute({ path, load, guard }: PageRoute): RouteObject {
  return {
    path,
    HydrateFallback: PageSpinner,
    lazy: async () => {
      const { default: Page } = await load()
      if (guard === 'auth') return { element: <RequireAuth><Page /></RequireAuth> }
      if (guard === 'admin') return { element: <RequireAdmin><Page /></RequireAdmin> }
      return { Component: Page }
    },
  }
}

export const routes: RouteObject[] = [
  {
    element: <AppLayout />,
    errorElement: <RouteError />,
    children: [
      // A pathless wrapper so a failing page is replaced by the error view inside the layout.
      { errorElement: <RouteError />, children: PAGE_ROUTES.map(toRoute) },
    ],
  },
]

const router = createBrowserRouter(routes)

export default function App() {
  return (
    <ToastProvider>
      <ConfirmProvider>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </ConfirmProvider>
    </ToastProvider>
  )
}
