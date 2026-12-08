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

type StartupContext = {
  isCurrent?: () => boolean;
  hasUsableDeclarations?: () => boolean;
  waitForRetry?: (delayMs: number) => Promise<void>;
};

export async function readDesktopStartupConfig<T>(
  readConfig: (timeoutMs: number) => Promise<T>,
  context: StartupContext = {},
): Promise<T> {
  const deadline = Date.now() + STARTUP_RETRY_WINDOW_MS;
  const assertCurrent = () => {
    if (context.isCurrent && !context.isCurrent()) {
      const error = new Error('Startup context changed');
      error.name = 'AbortError';
      throw error;
    }
  };
  for (;;) {
    assertCurrent();
    try {
      const result = await readConfig(Math.min(STARTUP_REQUEST_TIMEOUT_MS, deadline - Date.now()));
      assertCurrent();
      return result;
    } catch (error) {
      assertCurrent();
      const code = (error as { code?: string } | null)?.code;
      const awaitingDeclarations = context.hasUsableDeclarations && !context.hasUsableDeclarations();
      if ((!awaitingDeclarations && (!code || !STARTUP_RETRY_CODES.has(code)))
        || deadline - Date.now() <= STARTUP_RETRY_DELAY_MS) {
        throw error;
      }
      if (context.waitForRetry) await context.waitForRetry(STARTUP_RETRY_DELAY_MS);
      else await new Promise<void>((resolve) => setTimeout(resolve, STARTUP_RETRY_DELAY_MS));
      assertCurrent();
      if (deadline - Date.now() <= 0) throw error;
    }
  }
}
