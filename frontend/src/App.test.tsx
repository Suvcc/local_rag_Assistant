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
          generation: { status: 'ok', provider: 'ollama', model: 'test', location: 'local' }, embedding: { status: 'ok', provider: 'ollama', model: 'embed', location: 'local' },
        }), { status: 200 })
      }
      return new Response(JSON.stringify([]), { status: 200 })
    })
    renderApp()
    expect(await screen.findByText('Create your first knowledge base')).toBeInTheDocument()
    expect(screen.getByText('Documents and questions stay on this computer.')).toBeInTheDocument()
  })
  it('uploads every dropped PDF in one batch', async () => {
    const upload = { form: null as FormData | null }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.endsWith('/api/health')) {
        return new Response(JSON.stringify({
          status: 'ok', database: { status: 'ok' }, vector_index: { status: 'ok' },
          generation: { status: 'ok', provider: 'ollama', model: 'test', location: 'local' }, embedding: { status: 'ok', provider: 'ollama', model: 'embed', location: 'local' },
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

  it('selectively indexes unindexed documents in the current knowledge base', async () => {
    let documentStatus: 'unindexed' | 'queued' = 'unindexed'
    let indexRequests = 0
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.endsWith('/api/health')) {
        return new Response(JSON.stringify({
          status: 'ok', database: { status: 'ok' }, vector_index: { status: 'ok' },
          generation: { status: 'ok', provider: 'openai_compatible', model: 'chat', location: 'external' },
          embedding: { status: 'ok', provider: 'openai_compatible', model: 'embed', location: 'external' },
        }), { status: 200 })
      }
      if (url.endsWith('/api/knowledge-bases')) {
        return new Response(JSON.stringify([{
          id: 'old-books', name: 'Old books', created_at: '', updated_at: '', document_count: 1, ready_document_count: 0,
        }]), { status: 200 })
      }
      if (url.endsWith('/api/knowledge-bases/old-books/index') && init?.method === 'POST') {
        indexRequests += 1
        documentStatus = 'queued'
        return new Response(JSON.stringify({ documents: [] }), { status: 202 })
      }
      if (url.endsWith('/api/knowledge-bases/old-books/documents')) {
        return new Response(JSON.stringify([{
          id: 'old-document', knowledge_base_id: 'old-books', original_name: 'old.pdf', sha256: 'abc',
          size_bytes: 1024, page_count: 10, status: documentStatus, error_message: null,
          created_at: '', updated_at: '',
        }]), { status: 200 })
      }
      return new Response(JSON.stringify([]), { status: 200 })
    })

    renderApp()
    const button = await screen.findByRole('button', { name: 'Index documents' })
    fireEvent.click(button)

    await waitFor(() => expect(indexRequests).toBe(1))
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('API charges may apply'))
    expect(await screen.findByText('Queued')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Index documents' })).not.toBeInTheDocument()
  })

  it('supports embedding-map hover, selection, filtering, recompute, and cited-page links', async () => {
    let visualizationRequests = 0
    const visualization = {
      projection: 'tsne',
      total_points: 3,
      displayed_points: 3,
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
          x: 0,
          y: 1,
          document_id: 'document-1',
          document_name: 'safety.pdf',
          page_number: 2,
          chunk_index: 1,
          text_preview: 'Protective equipment requirements.',
        },
        {
          x: 1,
          y: -1,
          document_id: 'document-2',
          document_name: 'network.pdf',
          page_number: 4,
          chunk_index: 0,
          text_preview: 'Network failover requirements.',
        },
      ],
    }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/api/knowledge-bases')) {
        return new Response(JSON.stringify([{
          id: 'safety',
          name: 'Safety manuals',
          created_at: '',
          updated_at: '',
          document_count: 2,
          ready_document_count: 2,
        }]), { status: 200 })
      }
      if (url.endsWith('/api/knowledge-bases/safety/embedding-visualization')) {
        visualizationRequests += 1
        return new Response(JSON.stringify(visualization), { status: 200 })
      }
      return new Response(JSON.stringify([]), { status: 200 })
    })

    const result = renderApp(['/knowledge-bases/safety/visualization'])

    expect(await screen.findByRole('heading', { name: 'Semantic neighborhood map' })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: /projection of 3 embedded chunks/i })).toBeInTheDocument()
    expect(result.container.querySelectorAll('.embedding-point')).toHaveLength(3)

    const firstPoint = result.container.querySelector<SVGCircleElement>('.embedding-point')
    expect(firstPoint).not.toBeNull()
    fireEvent.mouseEnter(firstPoint!)
    expect(await screen.findByText('safety.pdf · page 1 · chunk 1')).toBeInTheDocument()
    expect(screen.getByText('Grounding resistance requirements.')).toBeInTheDocument()

    fireEvent.mouseLeave(firstPoint!)
    expect(screen.getByText('Hover over a point to preview its chunk. Click a point to keep it selected.')).toBeInTheDocument()

    fireEvent.click(firstPoint!)
    fireEvent.mouseLeave(firstPoint!)
    expect(screen.getByText('safety.pdf · page 1 · chunk 1')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open cited page' })).toHaveAttribute(
      'href',
      '/documents/document-1?page=1',
    )

    fireEvent.click(screen.getByRole('button', { name: 'network.pdf' }))
    await waitFor(() => expect(result.container.querySelectorAll('.embedding-point')).toHaveLength(1))
    expect(screen.getByRole('img', { name: /projection of 1 embedded chunks/i })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'network.pdf' }))
    await waitFor(() => expect(result.container.querySelectorAll('.embedding-point')).toHaveLength(3))

    fireEvent.click(screen.getByRole('button', { name: 'Recompute map' }))
    await waitFor(() => expect(visualizationRequests).toBe(2))
    expect(result.container.querySelectorAll('.embedding-point')).toHaveLength(3)
    expect(screen.getByText(/not accuracy scores/i)).toBeInTheDocument()
  })
})
