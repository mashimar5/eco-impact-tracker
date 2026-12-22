import { Toaster } from './lib/shadcn/sonner'
import { Home } from './pages/Home'

export default function App() {
  return (
    <>
      <Home />
      <Toaster position="bottom-right" />
    </>
  )
}
