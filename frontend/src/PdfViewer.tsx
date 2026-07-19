import { useMemo, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import 'react-pdf/dist/Page/AnnotationLayer.css'
import 'react-pdf/dist/Page/TextLayer.css'

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString()

export function PdfViewer() {
  const { documentId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedPage = Math.max(1, Number(searchParams.get('page')) || 1)
  const [numPages, setNumPages] = useState(0)
  const [scale, setScale] = useState(1.15)
  const file = useMemo(() => ({ url: `/api/documents/${documentId}/file` }), [documentId])
  const page = numPages ? Math.min(requestedPage, numPages) : requestedPage

  function navigate(nextPage: number) {
    setSearchParams({ page: String(Math.max(1, Math.min(numPages || nextPage, nextPage))) })
  }

  return (
    <div className="viewer-shell">
      <header className="viewer-toolbar">
        <Link to="/" className="back-link">← Back to chat</Link>
        <div className="page-controls">
          <button onClick={() => navigate(page - 1)} disabled={page <= 1}>Previous</button>
          <span>Page <strong>{page}</strong>{numPages ? ` of ${numPages}` : ''}</span>
          <button onClick={() => navigate(page + 1)} disabled={Boolean(numPages) && page >= numPages}>Next</button>
        </div>
        <div className="zoom-controls">
          <button onClick={() => setScale((value) => Math.max(0.6, value - 0.15))} aria-label="Zoom out">−</button>
          <span>{Math.round(scale * 100)}%</span>
          <button onClick={() => setScale((value) => Math.min(2.5, value + 0.15))} aria-label="Zoom in">+</button>
        </div>
      </header>
      <main className="pdf-stage">
        <Document file={file} onLoadSuccess={({ numPages: count }) => setNumPages(count)} loading={<div className="viewer-message">Loading local PDF…</div>} error={<div className="viewer-message error">This PDF could not be displayed.</div>}>
          <Page pageNumber={page} scale={scale} loading={<div className="viewer-message">Rendering page {page}…</div>} />
        </Document>
      </main>
    </div>
  )
}

