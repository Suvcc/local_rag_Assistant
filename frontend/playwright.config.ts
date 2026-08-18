import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  use: {
    baseURL: 'http://127.0.0.1:8000',
    channel: 'chrome',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: '.\\.venv\\Scripts\\python.exe -m uvicorn tests.fake_ollama_api:app --host 127.0.0.1 --port 11436',
      cwd: '..',
      url: 'http://127.0.0.1:11436/api/tags',
      reuseExistingServer: true,
    },
    {
      command: '.\\.venv\\Scripts\\python.exe tests/run_e2e_backend.py',
      cwd: '..',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: true,
    },
  ],
})
