import { useEffect } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { storeLastRoute, toPathWithSearchAndHash } from '@/lib/navigation/continuity'
import { traceLoad } from '@/lib/debug/load-trace'

function App() {
  const location = useLocation();

  useEffect(() => {
    const route = toPathWithSearchAndHash(location);
    traceLoad('app.route.change', { route });
    storeLastRoute(route);
  }, [location]);

  return (
    <div className="min-h-screen bg-background font-sans antialiased overflow-x-hidden">
      <Outlet />
    </div>
  )
}

export default App
