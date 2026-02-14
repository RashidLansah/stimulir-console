import { Outlet } from 'react-router-dom'

function App() {
  return (
    <div className="min-h-screen bg-background font-sans antialiased overflow-x-hidden">
      <Outlet />
    </div>
  )
}

export default App
