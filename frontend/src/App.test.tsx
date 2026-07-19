import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter><App /></MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('App', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows the first knowledge base empty state', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/api/health')) {
        return new Response(JSON.stringify({
          status: 'ok', database: { status: 'ok' }, vector_index: { status: 'ok' },
          ollama: { status: 'ok' }, generator: { status: 'ok' }, embedding_model: { status: 'ok' },
        }), { status: 200 })
      }
      return new Response(JSON.stringify([]), { status: 200 })
    })
    renderApp()
    expect(await screen.findByText('Create your first knowledge base')).toBeInTheDocument()
    expect(screen.getByText('Everything stays on this computer')).toBeInTheDocument()
  })
})

