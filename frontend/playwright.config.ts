import { defineConfig, devices } from '@playwright/test'

const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:5174'
const useExternalServer = Boolean(process.env.PLAYWRIGHT_BASE_URL)

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: useExternalServer
    ? undefined
    : [
        {
          command: 'python tests/e2e/e2e_server.py',
          url: 'http://127.0.0.1:8001/',
          reuseExistingServer: false,
          timeout: 60000,
        },
        {
          command: 'npx vite --host 127.0.0.1 --port 5174',
          url: 'http://127.0.0.1:5174/',
          reuseExistingServer: false,
          timeout: 60000,
          env: {
            VITE_API_BASE_URL: 'http://127.0.0.1:8001',
            VITE_BACKEND_PROXY_URL: 'http://127.0.0.1:8001',
          },
        },
      ],
})
