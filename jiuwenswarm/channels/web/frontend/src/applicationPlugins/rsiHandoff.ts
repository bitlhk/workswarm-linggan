import type { ApplicationPluginContribution } from './types';

export const FLASH_RSI_PLUGIN_ID = 'flash-rsi-lab';
export const GEAR_RSI_PLUGIN_ID = 'gear-rsi-lab';
export const FLASH_RSI_OPEN_NEW_CHAT_MESSAGE_TYPE = 'flashrsi:open-new-chat';

const LOOPBACK_HOSTNAMES = new Set(['127.0.0.1', 'localhost', '::1', '[::1]']);

function parseHttpOrigin(raw: string | null | undefined): URL | null {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed || trimmed === 'null') return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    if (parsed.origin !== trimmed) return null;
    return parsed;
  } catch {
    return null;
  }
}

function isLoopbackHttpUrl(parsed: URL): boolean {
  return LOOPBACK_HOSTNAMES.has(parsed.hostname.toLowerCase());
}

export function resolveExpectedPluginOrigin(
  entryUrl: string | null | undefined,
  hostOrigin: string | null | undefined,
): string | null {
  if (typeof entryUrl !== 'string') return null;
  const trimmed = entryUrl.trim();
  if (!trimmed) return null;
  try {
    const hasAbsoluteScheme = /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed);
    if (hasAbsoluteScheme) {
      const parsed = new URL(trimmed);
      return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.origin : null;
    }
    const hostUrl = parseHttpOrigin(hostOrigin);
    if (!hostUrl) return null;
    const resolved = new URL(trimmed, hostUrl.origin);
    return resolved.protocol === 'http:' || resolved.protocol === 'https:' ? resolved.origin : null;
  } catch {
    return null;
  }
}

export interface FlashRsiOriginCheckOptions {
  eventOrigin: string;
  hostOrigin: string;
  hostProtocol?: string;
  expectedPluginOrigin?: string | null;
}

export function isTrustedFlashRsiMessageOrigin({
  eventOrigin,
  hostOrigin,
  hostProtocol,
  expectedPluginOrigin,
}: FlashRsiOriginCheckOptions): boolean {
  const parsedEvent = parseHttpOrigin(eventOrigin);
  if (!parsedEvent) return false;

  const parsedExpected = parseHttpOrigin(expectedPluginOrigin);
  if (parsedExpected && parsedEvent.origin === parsedExpected.origin) {
    return true;
  }

  const parsedHost = parseHttpOrigin(hostOrigin);
  if (parsedHost && parsedEvent.origin === parsedHost.origin) {
    return true;
  }

  const hostIsLocal =
    (parsedHost !== null && isLoopbackHttpUrl(parsedHost))
    || hostProtocol === 'file:';
  if (hostIsLocal && isLoopbackHttpUrl(parsedEvent)) {
    return true;
  }

  return false;
}

export interface FlashRsiOpenNewChatMessage {
  type: typeof FLASH_RSI_OPEN_NEW_CHAT_MESSAGE_TYPE;
  pluginId?: string;
  version?: string;
}

export interface FlashRsiMessageEventLike {
  origin: string;
  data: unknown;
  source?: unknown;
}

export interface FlashRsiMessageParseOptions {
  hostOrigin: string;
  hostProtocol?: string;
  expectedPluginOrigin?: string | null;
  expectedSource?: unknown;
}

export function parseFlashRsiOpenNewChatMessage(
  event: FlashRsiMessageEventLike,
  options: FlashRsiMessageParseOptions,
): FlashRsiOpenNewChatMessage | null {
  if (
    !isTrustedFlashRsiMessageOrigin({
      eventOrigin: event.origin,
      hostOrigin: options.hostOrigin,
      hostProtocol: options.hostProtocol,
      expectedPluginOrigin: options.expectedPluginOrigin,
    })
  ) {
    return null;
  }

  if (options.expectedSource !== undefined) {
    if (options.expectedSource === null || event.source !== options.expectedSource) {
      return null;
    }
  }

  const data = event.data;
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    return null;
  }

  const record = data as Record<string, unknown>;
  if (record.type !== FLASH_RSI_OPEN_NEW_CHAT_MESSAGE_TYPE) {
    return null;
  }

  const result: FlashRsiOpenNewChatMessage = {
    type: FLASH_RSI_OPEN_NEW_CHAT_MESSAGE_TYPE,
  };
  if (typeof record.pluginId === 'string' && record.pluginId.trim()) {
    result.pluginId = record.pluginId.trim();
  }
  if (typeof record.version === 'string' && record.version.trim()) {
    result.version = record.version.trim();
  }
  return result;
}

export const ENTERPRISE_ALLOWED_APP_PLUGINS = new Set<string>([
  FLASH_RSI_PLUGIN_ID,
]);

export function filterSidebarApplicationPlugins(
  plugins: ApplicationPluginContribution[],
  enterprise: boolean,
): ApplicationPluginContribution[] {
  if (!enterprise) return plugins;
  return plugins.filter((plugin) => ENTERPRISE_ALLOWED_APP_PLUGINS.has(plugin.plugin_id));
}

export function resolvePreferredRsiPlugin(
  plugins: ApplicationPluginContribution[],
): ApplicationPluginContribution | null {
  const flash = plugins.find((plugin) => plugin.plugin_id === FLASH_RSI_PLUGIN_ID);
  if (flash) return flash;
  const gear = plugins.find((plugin) => plugin.plugin_id === GEAR_RSI_PLUGIN_ID);
  return gear ?? null;
}

export function buildRsiPluginEntryUrl(
  plugin: ApplicationPluginContribution,
  sourceSessionId: string,
  nowMs: number = Date.now(),
): string | null {
  const baseEntry = typeof plugin.entry_url === 'string' ? plugin.entry_url.trim() : '';
  const sid = typeof sourceSessionId === 'string' ? sourceSessionId.trim() : '';
  if (!baseEntry) return null;
  if (!sid) return baseEntry;

  const isAbsolute = /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(baseEntry);
  const url = new URL(baseEntry, 'http://localhost');
  if (plugin.plugin_id === FLASH_RSI_PLUGIN_ID) {
    url.searchParams.set('source_session', sid);
  } else {
    url.searchParams.set('session_id', sid);
  }
  url.searchParams.set('source', 'chat');
  url.searchParams.set('ts', String(nowMs));
  url.hash = '#/new';

  return isAbsolute ? url.toString() : `${url.pathname}${url.search}${url.hash}`;
}

export function applyApplicationPluginQueryOverride(
  plugin: ApplicationPluginContribution,
  overrides: Record<string, string>,
): ApplicationPluginContribution {
  const overrideUrl = overrides[plugin.plugin_id];
  if (!overrideUrl) return plugin;
  return {
    ...plugin,
    entry_url: overrideUrl,
  };
}
