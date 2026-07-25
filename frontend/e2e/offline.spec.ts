import { expect, test } from '@playwright/test'

test('upload, query, citation viewer, chat memory, and deletion work locally', async ({ page }) => {
  test.setTimeout(60_000)
  const knowledgeBase = `E2E ${Date.now()}`
  await page.goto('/')
  await page.locator('.sidebar-heading').getByRole('button', { name: 'Create knowledge base' }).click()
  await page.getByPlaceholder('Knowledge base name').fill(knowledgeBase)
  await page.locator('form.create-kb').getByRole('button', { name: 'Create', exact: true }).click()
  await expect(page.getByRole('heading', { name: knowledgeBase })).toBeVisible()

  await page.locator('input[type="file"]').setInputFiles(
    '../eval/fixtures/electrical_safety.pdf',
  )
  await expect(page.getByRole('heading', { name: 'Ask your technical knowledge' })).toBeVisible({
    timeout: 15_000,
  })

  await page.getByRole('link', { name: 'Visualize embeddings' }).click()
  await expect(page.getByRole('heading', { name: 'Semantic neighborhood map' })).toBeVisible()
  const embeddingPoint = page.locator('.embedding-point').last()
  const embeddingDetail = page.locator('.embedding-detail')
  await expect(embeddingPoint).toBeVisible({ timeout: 20_000 })

  await embeddingPoint.hover()
  await expect(embeddingDetail).toContainText('electrical_safety.pdf')
  await expect(embeddingDetail).toContainText('page')
  await expect(embeddingDetail).toContainText('chunk')

  await embeddingPoint.click()
  await page.mouse.move(0, 0)
  await expect(embeddingDetail).toContainText('electrical_safety.pdf')
  const openPageLink = embeddingDetail.getByRole('link', { name: 'Open cited page' })
  await expect(openPageLink).toHaveAttribute('href', /\/documents\/[^?]+\?page=\d+/)
  const citedPage = new URL(await openPageLink.getAttribute('href') ?? '', 'http://127.0.0.1').searchParams.get('page')
  expect(citedPage).not.toBeNull()
  await openPageLink.click()
  await expect(page).toHaveURL(/\/documents\/[^?]+\?page=\d+/)
  await expect(page.getByText(`Physical page ${citedPage}`, { exact: true })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('heading', { name: 'Semantic neighborhood map' })).toBeVisible()

  await page.getByRole('button', { name: 'Recompute map' }).click()
  await expect(page.locator('.embedding-point').first()).toBeVisible({ timeout: 20_000 })
  await page.getByRole('link', { name: '← Back to chat' }).click()
  await page.getByPlaceholder(`Ask a question about ${knowledgeBase}…`).fill(
    'What is the protective grounding resistance target?',
  )
  await page.getByRole('button', { name: 'Send question' }).click()
  await expect(page.getByText('The manual states that protective grounding resistance must be 5 ohms or less.')).toBeVisible()

  await page.getByRole('link', { name: 'PDF electrical_safety.pdf · page 3' }).click()
  await expect(page).toHaveURL(/\/documents\/[^?]+\?page=3/)
  await expect(page.getByText('Physical page 3')).toBeVisible()
  await page.getByRole('link', { name: '← Back to chat' }).click()
  await expect(page.getByText('What is the protective grounding resistance target?')).toBeVisible()

  await page.locator('details.documents-panel summary').click()
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: 'Delete electrical_safety.pdf' }).click()
  await expect(page.getByRole('heading', { name: 'Upload technical PDFs' })).toBeVisible()
  await expect(page.getByText('Manage documents', { exact: true })).not.toBeVisible()
})

test('production UI makes no requests to non-loopback hosts', async ({ page }) => {
  const external: string[] = []
  page.on('request', (request) => {
    const host = new URL(request.url()).hostname
    if (!['127.0.0.1', 'localhost'].includes(host)) external.push(request.url())
  })
  await page.goto('/')
  await expect(page.getByText('Local RAG')).toBeVisible()
  expect(external).toEqual([])
})
