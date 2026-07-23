import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'

function renderApp(initialEntries = ['/']) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={initialEntries}><App /></MemoryRouter>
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
  it('uploads every dropped PDF in one batch', async () => {
    const upload = { form: null as FormData | null }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.endsWith('/api/health')) {
        return new Response(JSON.stringify({
          status: 'ok', database: { status: 'ok' }, vector_index: { status: 'ok' },
          ollama: { status: 'ok' }, generator: { status: 'ok' }, embedding_model: { status: 'ok' },
        }), { status: 200 })
      }
      if (url.endsWith('/api/knowledge-bases')) {
        return new Response(JSON.stringify([{
          id: 'books', name: 'Books', created_at: '', updated_at: '', document_count: 0, ready_document_count: 0,
        }]), { status: 200 })
      }
      if (url.endsWith('/api/knowledge-bases/books/documents') && init?.method === 'POST') {
        upload.form = init.body instanceof FormData ? init.body : null
        return new Response(JSON.stringify({ documents: [] }), { status: 202 })
      }
      return new Response(JSON.stringify([]), { status: 200 })
    })

    renderApp()
    const dropzone = await screen.findByTestId('pdf-dropzone')
    const first = new File(['first'], 'first.pdf', { type: 'application/pdf' })
    const second = new File(['second'], 'second.pdf', { type: 'application/pdf' })

    fireEvent.dragEnter(dropzone, { dataTransfer: { files: [first, second] } })
    expect(dropzone).toHaveClass('dragging')
    fireEvent.drop(dropzone, { dataTransfer: { files: [first, second] } })

    await waitFor(() => expect(upload.form).not.toBeNull())
    expect(upload.form?.getAll('files')).toHaveLength(2)
  })

  it('shows the selected knowledge base embedding map', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/api/knowledge-bases')) {
        return new Response(JSON.stringify([{
          id: 'safety',
          name: 'Safety manuals',
          created_at: '',
          updated_at: '',
          document_count: 1,
          ready_document_count: 1,
        }]), { status: 200 })
      }
      if (url.endsWith('/api/knowledge-bases/safety/embedding-visualization')) {
        return new Response(JSON.stringify({
          projection: 'tsne',
          total_points: 2,
          displayed_points: 2,
          sampled: false,
          original_dimensions: 8,
          perplexity: 2,
          points: [
            {
              x: -1,
              y: 0,
              document_id: 'document-1',
              document_name: 'safety.pdf',
              page_number: 1,
              chunk_index: 0,
              text_preview: 'Grounding resistance requirements.',
            },
            {
              x: 1,
              y: 0,
              document_id: 'document-1',
              document_name: 'safety.pdf',
              page_number: 2,
              chunk_index: 1,
              text_preview: 'Protective equipment requirements.',
            },
          ],
        }), { status: 200 })
      }
      return new Response(JSON.stringify([]), { status: 200 })
    })

    const result = renderApp(['/knowledge-bases/safety/visualization'])

    expect(await screen.findByRole('heading', { name: 'Semantic neighborhood map' })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: /projection of 2 embedded chunks/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'safety.pdf' })).toBeInTheDocument()
    expect(result.container.querySelectorAll('.embedding-point')).toHaveLength(2)
    expect(screen.getByText(/not accuracy scores/i)).toBeInTheDocument()
  })
})

