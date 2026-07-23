import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from './api'
import type { EmbeddingVisualizationPoint } from './types'

const PLOT_WIDTH = 1000
const PLOT_HEIGHT = 590
const PLOT_PADDING = 34

function documentColor(index: number) {
  return `hsl(${Math.round((index * 137.508) % 360)} 58% 42%)`
}

function pointPosition(point: EmbeddingVisualizationPoint) {
  return {
    x: PLOT_PADDING + ((point.x + 1) / 2) * (PLOT_WIDTH - PLOT_PADDING * 2),
    y: PLOT_PADDING + ((1 - point.y) / 2) * (PLOT_HEIGHT - PLOT_PADDING * 2),
  }
}

export function EmbeddingVisualization() {
  const { knowledgeBaseId = '' } = useParams()
  const [activeDocument, setActiveDocument] = useState<string | null>(null)
  const [hovered, setHovered] = useState<EmbeddingVisualizationPoint | null>(null)
  const [selected, setSelected] = useState<EmbeddingVisualizationPoint | null>(null)

  const knowledgeBasesQuery = useQuery({
    queryKey: ['knowledge-bases'],
    queryFn: api.knowledgeBases,
  })
  const visualizationQuery = useQuery({
    queryKey: ['embedding-visualization', knowledgeBaseId],
    queryFn: () => api.embeddingVisualization(knowledgeBaseId),
    enabled: Boolean(knowledgeBaseId),
    staleTime: 60_000,
  })

  const knowledgeBase = knowledgeBasesQuery.data?.find((item) => item.id === knowledgeBaseId)
  const visualization = visualizationQuery.data
  const documentNames = useMemo(
    () => [...new Set(visualization?.points.map((point) => point.document_name) ?? [])].sort(),
    [visualization],
  )
  const colorByDocument = useMemo(
    () => new Map(documentNames.map((name, index) => [name, documentColor(index)])),
    [documentNames],
  )
  const visiblePoints = visualization?.points.filter(
    (point) => !activeDocument || point.document_name === activeDocument,
  ) ?? []
  const detail = hovered ?? selected

  return (
    <div className="embedding-shell">
      <header className="embedding-toolbar">
        <div>
          <Link to="/" className="back-link">← Back to chat</Link>
          <span className="eyebrow">Embedding visualization</span>
          <h1>{knowledgeBase?.name ?? 'Knowledge base'}</h1>
        </div>
        <button type="button" onClick={() => visualizationQuery.refetch()} disabled={visualizationQuery.isFetching}>
          {visualizationQuery.isFetching ? 'Computing…' : 'Recompute map'}
        </button>
      </header>

      <main className="embedding-content">
        <div className="embedding-intro">
          <div>
            <h2>Semantic neighborhood map</h2>
            <p>Each point is one indexed PDF chunk. Color represents its source document.</p>
          </div>
          {visualization && (
            <dl className="embedding-stats">
              <div><dt>Shown</dt><dd>{visualization.displayed_points}</dd></div>
              <div><dt>Total</dt><dd>{visualization.total_points}</dd></div>
              <div><dt>Dimensions</dt><dd>{visualization.original_dimensions}</dd></div>
            </dl>
          )}
        </div>

        <aside className="embedding-notice">
          Nearby points have similar embedding neighborhoods. t-SNE axes, cluster sizes, and distances
          between far-away groups are not accuracy scores; use the evaluation suite to measure retrieval quality.
        </aside>

        {visualizationQuery.isLoading && <div className="embedding-state">Loading stored vectors and computing t-SNE…</div>}
        {visualizationQuery.isError && <div className="embedding-state error">The embedding map could not be generated.</div>}
        {visualization && visualization.points.length === 0 && (
          <div className="embedding-state">No ready document chunks are available in this knowledge base.</div>
        )}

        {visualization && visualization.points.length > 0 && (
          <>
            <div className="embedding-layout">
              <section className="embedding-plot-panel">
                <svg
                  className="embedding-plot"
                  viewBox={`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`}
                  role="img"
                  aria-label={`Two-dimensional ${visualization.projection} projection of ${visiblePoints.length} embedded chunks`}
                >
                  <rect className="embedding-plot-background" x="1" y="1" width={PLOT_WIDTH - 2} height={PLOT_HEIGHT - 2} rx="16" />
                  <path className="embedding-grid-line" d={`M ${PLOT_WIDTH / 2} ${PLOT_PADDING} V ${PLOT_HEIGHT - PLOT_PADDING}`} />
                  <path className="embedding-grid-line" d={`M ${PLOT_PADDING} ${PLOT_HEIGHT / 2} H ${PLOT_WIDTH - PLOT_PADDING}`} />
                  {visiblePoints.map((point) => {
                    const position = pointPosition(point)
                    const isSelected = selected === point
                    return (
                      <circle
                        key={`${point.document_id}-${point.page_number}-${point.chunk_index}`}
                        className={`embedding-point ${isSelected ? 'selected' : ''}`}
                        cx={position.x}
                        cy={position.y}
                        r={isSelected ? 7 : 4.5}
                        fill={colorByDocument.get(point.document_name)}
                        onMouseEnter={() => setHovered(point)}
                        onMouseLeave={() => setHovered(null)}
                        onClick={() => setSelected(point)}
                      >
                        <title>{`${point.document_name}, page ${point.page_number}: ${point.text_preview}`}</title>
                      </circle>
                    )
                  })}
                </svg>
                <p className="embedding-caption">
                  {visualization.projection === 'tsne'
                    ? `Cosine t-SNE${visualization.perplexity ? ` · perplexity ${visualization.perplexity}` : ''} · deterministic seed 42`
                    : 'At least three chunks are required for t-SNE; a simple linear layout is shown.'}
                  {visualization.sampled && ` · displaying a ${visualization.displayed_points}-point sample`}
                </p>
              </section>

              <aside className="embedding-legend" aria-label="Document colors">
                <button
                  type="button"
                  className={!activeDocument ? 'active' : ''}
                  onClick={() => setActiveDocument(null)}
                >
                  <span className="legend-all" />All documents
                </button>
                {documentNames.map((name) => (
                  <button
                    type="button"
                    key={name}
                    className={activeDocument === name ? 'active' : ''}
                    onClick={() => setActiveDocument(activeDocument === name ? null : name)}
                  >
                    <span style={{ background: colorByDocument.get(name) }} />{name}
                  </button>
                ))}
              </aside>
            </div>

            <section className={`embedding-detail ${detail ? '' : 'empty'}`} aria-live="polite">
              {detail ? (
                <>
                  <div>
                    <span className="eyebrow">Selected chunk</span>
                    <strong>{detail.document_name} · page {detail.page_number} · chunk {detail.chunk_index + 1}</strong>
                    <p>{detail.text_preview || 'No text preview is available.'}</p>
                  </div>
                  <Link to={`/documents/${detail.document_id}?page=${detail.page_number}`}>Open cited page</Link>
                </>
              ) : (
                <p>Hover over a point to preview its chunk. Click a point to keep it selected.</p>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  )
}
