import {
  type Dispatch,
  type DragEvent,
  FormEvent,
  lazy,
  Suspense,
  type SetStateAction,
  useEffect,
  useRef,
  useState,
} from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, Navigate, Route, Routes } from 'react-router-dom'
import { api, ApiError } from './api'
import type { ChatTurn, HealthResponse, KnowledgeBase, RagDocument } from './types'

const makeId = () => crypto.randomUUID()
const PdfViewer = lazy(() => import('./PdfViewer').then((module) => ({ default: module.PdfViewer })))
const EmbeddingVisualization = lazy(() => import('./EmbeddingVisualization').then((module) => ({ default: module.EmbeddingVisualization })))

function formatBytes(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function statusLabel(status: RagDocument['status']) {
  return status.charAt(0).toUpperCase() + status.slice(1)
}

function HealthBadge({ health }: { health?: HealthResponse }) {
  const detail = health?.status === 'ok'
    ? 'Configured models and storage are ready'
    : [health?.generation.detail, health?.embedding.detail, health?.vector_index.detail]
        .filter(Boolean)
        .join(' · ')
  return (
    <div className={`health-badge ${health?.status === 'ok' ? 'healthy' : 'degraded'}`} title={detail}>
      <span className="health-dot" />
      {health?.status === 'ok' ? 'System ready' : 'Setup required'}
    </div>
  )
}

function providerDisclosure(health?: HealthResponse) {
  const generationExternal = health?.generation.location === 'external'
  const embeddingExternal = health?.embedding.location === 'external'
  if (generationExternal && embeddingExternal) return 'Document chunks, questions, and retrieved passages may be sent to external providers.'
  if (generationExternal) return 'Questions and retrieved passages may be sent to the external generation provider.'
  if (embeddingExternal) return 'Document chunks and questions may be sent to the external embedding provider.'
  return 'Documents and questions stay on this computer.'
}

interface WorkspaceProps {
  selectedId: string | null
  setSelectedId: Dispatch<SetStateAction<string | null>>
  turns: ChatTurn[]
  setTurns: Dispatch<SetStateAction<ChatTurn[]>>
}

function Workspace({ selectedId, setSelectedId, turns, setTurns }: WorkspaceProps) {
  const queryClient = useQueryClient()
  const [newName, setNewName] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [question, setQuestion] = useState('')
  const [uiError, setUiError] = useState<string | null>(null)
  const [isDraggingFiles, setIsDraggingFiles] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const chatEnd = useRef<HTMLDivElement>(null)

  const kbQuery = useQuery({ queryKey: ['knowledge-bases'], queryFn: api.knowledgeBases })
  const healthQuery = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 15_000 })
  const knowledgeBases = kbQuery.data ?? []
  const selected = knowledgeBases.find((kb) => kb.id === selectedId) ?? null

  useEffect(() => {
    if (!selectedId && knowledgeBases[0]) setSelectedId(knowledgeBases[0].id)
    if (selectedId && !knowledgeBases.some((kb) => kb.id === selectedId)) {
      setSelectedId(knowledgeBases[0]?.id ?? null)
    }
  }, [knowledgeBases, selectedId])

  const documentsQuery = useQuery({
    queryKey: ['documents', selectedId],
    queryFn: () => api.documents(selectedId!),
    enabled: Boolean(selectedId),
    refetchInterval: (query) =>
      query.state.data?.some((doc) => ['queued', 'processing', 'deleting'].includes(doc.status))
        ? 1500
        : false,
  })
  const documents = documentsQuery.data ?? []
  const readyDocuments = documents.filter((document) => document.status === 'ready')
  const unindexedDocuments = documents.filter((document) => document.status === 'unindexed')
  const documentsAreProcessing = documents.some((document) =>
    ['queued', 'processing'].includes(document.status),
  )

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: 'smooth' })
  }, [turns])

  const createKb = useMutation({
    mutationFn: api.createKnowledgeBase,
    onSuccess: async (kb) => {
      await queryClient.invalidateQueries({ queryKey: ['knowledge-bases'] })
      setSelectedId(kb.id)
      setTurns([])
      setQuestion('')
      setNewName('')
      setShowCreate(false)
    },
    onError: (error: ApiError) => setUiError(error.message),
  })

  const deleteKb = useMutation({
    mutationFn: api.deleteKnowledgeBase,
    onSuccess: async () => {
      setSelectedId(null)
      setTurns([])
      setQuestion('')
      await queryClient.invalidateQueries({ queryKey: ['knowledge-bases'] })
    },
    onError: (error: ApiError) => setUiError(error.message),
  })

  const upload = useMutation({
    mutationFn: (files: File[]) => api.uploadDocuments(selectedId!, files),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['documents', selectedId] }),
        queryClient.invalidateQueries({ queryKey: ['knowledge-bases'] }),
      ])
      if (fileInput.current) fileInput.current.value = ''
    },
    onError: (error: ApiError) => setUiError(error.message),
  })

  const indexDocuments = useMutation({
    mutationFn: () => api.indexDocuments(selectedId!),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['documents', selectedId] }),
        queryClient.invalidateQueries({ queryKey: ['knowledge-bases'] }),
        queryClient.invalidateQueries({ queryKey: ['health'] }),
      ])
    },
    onError: (error: ApiError) => setUiError(error.message),
  })

  const deleteDocument = useMutation({
    mutationFn: api.deleteDocument,
    onSuccess: async () => {
      setTurns([])
      setQuestion('')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['documents', selectedId] }),
        queryClient.invalidateQueries({ queryKey: ['knowledge-bases'] }),
      ])
    },
    onError: (error: ApiError) => setUiError(error.message),
  })

  const ask = useMutation({
    mutationFn: async ({ id, text }: { id: string; text: string }) => {
      const history = turns.slice(-4).flatMap((turn) => {
        const items: { role: 'user' | 'assistant'; content: string }[] = [
          { role: 'user', content: turn.question },
        ]
        if (turn.response) {
          const grounded = turn.response.grounded_blocks.map((block) => block.text).join('\n')
          const answer = [grounded, turn.response.general_knowledge].filter(Boolean).join('\n')
          if (answer) items.push({ role: 'assistant', content: answer })
        }
        return items
      })
      const response = await api.query(selectedId!, text, history)
      return { id, response }
    },
    onSuccess: ({ id, response }) => {
      setTurns((current) => current.map((turn) => turn.id === id ? { ...turn, pending: false, response } : turn))
    },
    onError: (error: ApiError, variables) => {
      setTurns((current) => current.map((turn) => turn.id === variables.id
        ? { ...turn, pending: false, error: error.message }
        : turn))
    },
  })

  function uploadFiles(files: File[]) {
    if (!files.length || upload.isPending) return
    const pdfs = files.filter((file) => file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf'))
    if (pdfs.length !== files.length) setUiError('Only PDF files can be uploaded.')
    if (!pdfs.length) return
    upload.mutate(pdfs)
  }

  function handleFileDrop(event: DragEvent<HTMLElement>) {
    event.preventDefault()
    setIsDraggingFiles(false)
    uploadFiles(Array.from(event.dataTransfer.files))
  }

  function submitQuestion(event: FormEvent) {
    event.preventDefault()
    const text = question.trim()
    if (!text || ask.isPending || !selectedId) return
    const id = makeId()
    setTurns((current) => [...current, { id, question: text, pending: true }])
    setQuestion('')
    ask.mutate({ id, text })
  }

  function confirmDeleteKb(kb: KnowledgeBase) {
    if (window.confirm(`Permanently delete “${kb.name}” and all of its documents?`)) deleteKb.mutate(kb.id)
  }

  function confirmDeleteDocument(document: RagDocument) {
    if (window.confirm(`Permanently delete “${document.original_name}”?`)) deleteDocument.mutate(document.id)
  }

  function confirmIndexDocuments() {
    if (!selected || !unindexedDocuments.length || indexDocuments.isPending) return
    const externalWarning = healthQuery.data?.embedding.location === 'external'
      ? ' Document chunks will be sent to the configured external embedding provider and API charges may apply.'
      : ''
    const count = unindexedDocuments.length
    if (window.confirm(
      `Index ${count} stored document${count === 1 ? '' : 's'} in “${selected.name}” using the current embedding provider?${externalWarning}`,
    )) {
      indexDocuments.mutate()
    }
  }

  function selectKnowledgeBase(id: string) {
    if (id === selectedId) return
    setSelectedId(id)
    setTurns([])
    setQuestion('')
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">R</div>
          <div><strong>Local RAG</strong><span>Technical assistant</span></div>
        </div>
        <div className="sidebar-heading">
          <span>Knowledge bases</span>
          <button className="icon-button" aria-label="Create knowledge base" onClick={() => setShowCreate(true)}>+</button>
        </div>
        {showCreate && (
          <form className="create-kb" onSubmit={(event) => { event.preventDefault(); if (newName.trim()) createKb.mutate(newName) }}>
            <input autoFocus value={newName} maxLength={80} onChange={(event) => setNewName(event.target.value)} placeholder="Knowledge base name" />
            <div><button type="submit" disabled={createKb.isPending}>Create</button><button type="button" onClick={() => setShowCreate(false)}>Cancel</button></div>
          </form>
        )}
        <nav className="kb-list" aria-label="Knowledge bases">
          {knowledgeBases.map((kb) => (
            <button key={kb.id} className={`kb-item ${kb.id === selectedId ? 'active' : ''}`} onClick={() => selectKnowledgeBase(kb.id)}>
              <span className="kb-icon">⌂</span>
              <span><strong>{kb.name}</strong><small>{kb.document_count} document{kb.document_count === 1 ? '' : 's'}</small></span>
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <HealthBadge health={healthQuery.data} />
          <small>{providerDisclosure(healthQuery.data)}</small>
        </div>
      </aside>

      <main className="main-area">
        {!selected ? (
          <section className="empty-state welcome">
            <div className="empty-icon">⌂</div>
            <h1>Create your first knowledge base</h1>
            <p>Organize local technical PDFs into independent, searchable workspaces.</p>
            <button className="primary" onClick={() => setShowCreate(true)}>Create knowledge base</button>
          </section>
        ) : (
          <>
            <header className="topbar">
              <div><span className="eyebrow">Knowledge base</span><h1>{selected.name}</h1></div>
              <div className="top-actions">
                {unindexedDocuments.length > 0 && (
                  <button className="primary" onClick={confirmIndexDocuments} disabled={indexDocuments.isPending}>
                    {indexDocuments.isPending ? 'Starting…' : 'Index documents'}
                  </button>
                )}
                <Link className="top-action-link" to={`/knowledge-bases/${selected.id}/visualization`}>Visualize embeddings</Link>
                <button onClick={() => setTurns([])} disabled={!turns.length}>Clear chat</button>
                <button className="danger-subtle" onClick={() => confirmDeleteKb(selected)}>Delete knowledge base</button>
              </div>
            </header>

            <section
              className={`document-strip upload-dropzone ${isDraggingFiles ? 'dragging' : ''}`}
              data-testid="pdf-dropzone"
              onDragEnter={(event) => { event.preventDefault(); setIsDraggingFiles(true) }}
              onDragOver={(event) => event.preventDefault()}
              onDragLeave={(event) => { if (event.currentTarget === event.target) setIsDraggingFiles(false) }}
              onDrop={handleFileDrop}
            >
              <div className="document-summary">
                <div><strong>{readyDocuments.length}</strong><span>Ready documents</span></div>
                <div><strong>{documents.reduce((sum, doc) => sum + doc.page_count, 0)}</strong><span>Total pages</span></div>
              </div>
              <div className="drop-copy" aria-hidden="true"><strong>Drop PDFs here</strong><span>Multiple files supported</span></div>
              <label className={`upload-button ${upload.isPending ? 'disabled' : ''}`}>
                <input ref={fileInput} type="file" accept="application/pdf,.pdf" multiple disabled={upload.isPending} onChange={(event) => uploadFiles(Array.from(event.target.files ?? []))} />
                {upload.isPending ? 'Uploading…' : 'Choose PDFs'}
              </label>
            </section>

            {documents.length > 0 && (
              <details className="documents-panel">
                <summary>Manage documents <span>{documents.length}</span></summary>
                <div className="document-list">
                  {documents.map((document) => (
                    <div className="document-row" key={document.id}>
                      <div className="pdf-icon">PDF</div>
                      <div className="document-name"><strong>{document.original_name}</strong><span>{document.page_count} pages · {formatBytes(document.size_bytes)}</span>{document.error_message && <em>{document.error_message}</em>}</div>
                      <span className={`status ${document.status}`}>{statusLabel(document.status)}</span>
                      <button className="icon-button delete" aria-label={`Delete ${document.original_name}`} disabled={document.status === 'deleting'} onClick={() => confirmDeleteDocument(document)}>×</button>
                    </div>
                  ))}
                </div>
              </details>
            )}

            {readyDocuments.length === 0 ? (
              <section className="empty-state upload-empty">
                <div className="empty-icon">⇧</div>
                <h2>{documentsAreProcessing ? 'Preparing your documents' : unindexedDocuments.length ? 'Documents need indexing' : 'Upload technical PDFs'}</h2>
                <p>{documentsAreProcessing
                  ? 'Text is being extracted and indexed. This view updates automatically.'
                  : unindexedDocuments.length
                    ? 'Use Index documents above to embed only this knowledge base with the current provider.'
                    : providerDisclosure(healthQuery.data)}</p>
                {!documents.length && <button className="primary" onClick={() => fileInput.current?.click()}>Choose PDFs</button>}
              </section>
            ) : (
              <section className="chat-area">
                {turns.length === 0 && (
                  <div className="chat-intro">
                    <span className="spark">✦</span>
                    <h2>Ask your technical knowledge</h2>
                    <p>Answers cite the exact PDF pages used. Any model knowledge is clearly separated.</p>
                  </div>
                )}
                <div className="conversation">
                  {turns.map((turn) => (
                    <article className="turn" key={turn.id}>
                      <div className="user-message">{turn.question}</div>
                      <div className="assistant-message">
                        {turn.pending && <div className="thinking"><span /><span /><span /> Searching documents and composing an answer…</div>}
                        {turn.error && <div className="answer-error">{turn.error}</div>}
                        {turn.response?.grounded_blocks.map((block, index) => (
                          <div className="grounded-block" key={index}>
                            <p>{block.text}</p>
                            <div className="citations">
                              {block.citations.map((citation) => (
                                <Link key={`${citation.document_id}-${citation.page_number}`} to={`/documents/${citation.document_id}?page=${citation.page_number}`} className="citation-chip">
                                  <span>PDF</span>{citation.document_name} · page {citation.page_number}
                                </Link>
                              ))}
                            </div>
                          </div>
                        ))}
                        {turn.response?.general_knowledge && (
                          <aside className="general-knowledge">
                            <strong>General model knowledge</strong>
                            <span>Not supported by uploaded documents</span>
                            <p>{turn.response.general_knowledge}</p>
                          </aside>
                        )}
                      </div>
                    </article>
                  ))}
                  <div ref={chatEnd} />
                </div>
                <form className="composer" onSubmit={submitQuestion}>
                  <textarea value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={(event) => {
                    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submitQuestion(event) }
                  }} placeholder={`Ask a question about ${selected.name}…`} rows={1} disabled={ask.isPending} />
                  <button type="submit" className="send" disabled={!question.trim() || ask.isPending} aria-label="Send question">↑</button>
                  <small>Grounded answers include verifiable page citations.</small>
                </form>
              </section>
            )}
          </>
        )}
      </main>
      {uiError && <div className="toast" role="alert"><span>{uiError}</span><button onClick={() => setUiError(null)}>×</button></div>}
    </div>
  )
}

export default function App() {
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [turns, setTurns] = useState<ChatTurn[]>([])

  return (
    <Routes>
      <Route
        path="/"
        element={(
          <Workspace
            selectedId={selectedId}
            setSelectedId={setSelectedId}
            turns={turns}
            setTurns={setTurns}
          />
        )}
      />
      <Route
        path="/documents/:documentId"
        element={<Suspense fallback={<div className="viewer-message">Loading viewer…</div>}><PdfViewer /></Suspense>}
      />
      <Route
        path="/knowledge-bases/:knowledgeBaseId/visualization"
        element={<Suspense fallback={<div className="viewer-message">Preparing embedding map…</div>}><EmbeddingVisualization /></Suspense>}
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
