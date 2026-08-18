export type DocumentStatus = 'unindexed' | 'queued' | 'processing' | 'ready' | 'failed' | 'deleting'

export interface KnowledgeBase {
  id: string
  name: string
  created_at: string
  updated_at: string
  document_count: number
  ready_document_count: number
}

export interface RagDocument {
  id: string
  knowledge_base_id: string
  original_name: string
  sha256: string
  size_bytes: number
  page_count: number
  status: DocumentStatus
  error_message: string | null
  created_at: string
  updated_at: string
}

export interface Citation {
  document_id: string
  document_name: string
  page_number: number
}

export interface GroundedBlock {
  text: string
  citations: Citation[]
}

export interface ChatResponse {
  mode: 'grounded' | 'mixed' | 'general'
  standalone_query: string
  grounded_blocks: GroundedBlock[]
  general_knowledge: string | null
}

export interface ChatTurn {
  id: string
  question: string
  response?: ChatResponse
  error?: string
  pending?: boolean
}

export interface EmbeddingVisualizationPoint {
  x: number
  y: number
  document_id: string
  document_name: string
  page_number: number
  chunk_index: number
  text_preview: string
}

export interface EmbeddingVisualization {
  projection: 'tsne' | 'linear'
  total_points: number
  displayed_points: number
  sampled: boolean
  original_dimensions: number
  perplexity: number | null
  points: EmbeddingVisualizationPoint[]
}

export interface HealthResponse {
  status: 'ok' | 'degraded'
  database: ComponentHealth
  vector_index: ComponentHealth
  generation: ComponentHealth
  embedding: ComponentHealth
}

interface ComponentHealth {
  status: 'ok' | 'unavailable' | 'incompatible'
  detail?: string | null
  provider?: 'ollama' | 'openai_compatible' | null
  model?: string | null
  location?: 'local' | 'external' | null
}
