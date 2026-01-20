import { Outlet } from 'react-router-dom'
import { FloatingChatButton } from './components/agent-chat'

function App() {
  return (
    <div className="min-h-screen bg-background font-sans antialiased">
      <Outlet />
      <FloatingChatButton />
    </div>
  )
}

export default App
