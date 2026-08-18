import type {
  ChatResponse,
  EmbeddingVisualization,
  HealthResponse,
  KnowledgeBase,
  RagDocument,
} from './types'

export class ApiError extends Error {
  code: string
  details?: unknown

  constructor(message: string, code = 'request_failed', details?: unknown) {
    super(message)
    this.code = code
    this.details = details
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  if (!response.ok) {
    let payload: { code?: string; message?: string; details?: unknown } = {}
    try {
      payload = await response.json()
    } catch {
      payload = {}
    }
    throw new ApiError(
      payload.message ?? `Request failed with status ${response.status}`,
      payload.code,
      payload.details,
    )
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  knowledgeBases: () => request<KnowledgeBase[]>('/api/knowledge-bases'),
  createKnowledgeBase: (name: string) =>
    request<KnowledgeBase>('/api/knowledge-bases', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    }),
  deleteKnowledgeBase: (id: string) =>
    request<void>(`/api/knowledge-bases/${id}`, { method: 'DELETE' }),
  documents: (knowledgeBaseId: string) =>
    request<RagDocument[]>(`/api/knowledge-bases/${knowledgeBaseId}/documents`),
  indexDocuments: (knowledgeBaseId: string) =>
    request<{ documents: RagDocument[] }>(`/api/knowledge-bases/${knowledgeBaseId}/index`, {
      method: 'POST',
    }),
  embeddingVisualization: (knowledgeBaseId: string) =>
    request<EmbeddingVisualization>(
      `/api/knowledge-bases/${knowledgeBaseId}/embedding-visualization`,
    ),
  uploadDocuments: (knowledgeBaseId: string, files: File[]) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    return request<{ documents: RagDocument[] }>(
      `/api/knowledge-bases/${knowledgeBaseId}/documents`,
      { method: 'POST', body: form },
    )
  },
  deleteDocument: (id: string) => request<void>(`/api/documents/${id}`, { method: 'DELETE' }),
  query: (
    knowledgeBaseId: string,
    question: string,
    history: { role: 'user' | 'assistant'; content: string }[],
  ) =>
    request<ChatResponse>('/api/chat/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ knowledge_base_id: knowledgeBaseId, question, history }),
    }),
  health: () => request<HealthResponse>('/api/health'),
}
