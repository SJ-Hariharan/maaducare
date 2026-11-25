import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { I18nProvider } from './i18n'
import { AuthProvider } from './lib/auth'
import './index.css'

const qc = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (n, e) => {
        const status = (e as unknown as { status?: number }).status ?? 0
        return n < 2 && (status === 0 || status >= 500)
      },
      staleTime: 10_000,
      refetchOnWindowFocus: true,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <I18nProvider>
      <QueryClientProvider client={qc}>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </I18nProvider>
  </StrictMode>,
)
