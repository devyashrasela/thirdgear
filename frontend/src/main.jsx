import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router-dom'
import { ErrorBoundary } from './components/ErrorBoundary.jsx'
import { AuthProvider } from './features/auth/authContext.jsx'
import { AppRoutes } from './routes/index.jsx'
import './styles/app.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // A refusal (not found, not allowed) will not change on retry, so show it at once.
      retry: (failures, error) => !(error?.status >= 400 && error.status < 500) && failures < 3,
    },
  },
})

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ErrorBoundary>
          <AuthProvider>
            <AppRoutes />
          </AuthProvider>
        </ErrorBoundary>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
