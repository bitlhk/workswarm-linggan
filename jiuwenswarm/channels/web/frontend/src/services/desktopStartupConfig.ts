const STARTUP_RETRY_WINDOW_MS = 30_000;
const STARTUP_RETRY_DELAY_MS = 1_000;
const STARTUP_REQUEST_TIMEOUT_MS = 10_000;
const STARTUP_RETRY_CODES = new Set([
  'AGENT_SERVER_TIMEOUT',
  'REQUEST_TIMEOUT',
  'RUNTIME_WARMING',
  'SERVICE_UNAVAILABLE',
  'WS_DISCONNECTED',
  'WS_ERROR',
  'WS_NOT_READY',
]);

export async function readDesktopStartupConfig<T>(readConfig: (timeoutMs: number) => Promise<T>): Promise<T> {
  const deadline = Date.now() + STARTUP_RETRY_WINDOW_MS;
  let remainingMs = STARTUP_RETRY_WINDOW_MS;
  for (;;) {
    try {
      return await readConfig(Math.min(STARTUP_REQUEST_TIMEOUT_MS, remainingMs));
    } catch (error) {
      const code = (error as { code?: string } | null)?.code;
      if (!code || !STARTUP_RETRY_CODES.has(code) || deadline - Date.now() <= STARTUP_RETRY_DELAY_MS) {
        throw error;
      }
      await new Promise<void>((resolve) => setTimeout(resolve, STARTUP_RETRY_DELAY_MS));
      remainingMs = deadline - Date.now();
      if (remainingMs <= 0) throw error;
    }
  }
}
