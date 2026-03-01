import { useEffect } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { storeLastRoute, toPathWithSearchAndHash } from '@/lib/navigation/continuity'

function App() {
  const location = useLocation();

  useEffect(() => {
    storeLastRoute(toPathWithSearchAndHash(location));
  }, [location]);

  return (
    <div className="min-h-screen bg-background font-sans antialiased overflow-x-hidden">
      <Outlet />
    </div>
  )
}

export default App
