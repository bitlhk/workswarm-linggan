const AGENT_ARCHIVE_EXTENSIONS = ['.zip', '.tar'] as const;
const AGENT_GROUP_ARCHIVE_EXTENSIONS = ['.zip', '.tar', '.tar.gz'] as const;

export function isAgentUploadFilename(name: string): boolean {
  const lower = name.toLowerCase();
  return AGENT_ARCHIVE_EXTENSIONS.some((extension) => lower.endsWith(extension));
}

export function extractRpcErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message.trim();
  }
  if (error && typeof error === 'object' && 'payload' in error) {
    const payload = (error as { payload?: unknown }).payload;
    if (payload && typeof payload === 'object') {
      const apiError = (payload as { error?: unknown }).error;
      if (typeof apiError === 'string' && apiError.trim()) {
        return apiError.trim();
      }
    }
  }
  return fallback;
}

// Match the old server's exact messages only when no stable RPC code is available.
const pluginImportFailures = [
  ['PLUGIN_NPM_NOT_FOUND', /^The npm package or version was not found\.?$/i, 'npmNotFound'],
  ['PLUGIN_NPM_DOWNLOAD_FAILED', /^Could not download the npm plugin from the registry\.?$/i, 'npmDownloadFailed'],
  ['PLUGIN_LOCAL_ID_CONFLICT', /^plugin package already exists in local:/i, 'localIdConflict'],
  ['PLUGIN_BUILTIN_ID_CONFLICT', /^plugin package already exists in (?:built_in|resources):/i, 'builtinIdConflict'],
] as const;

export function pluginImportErrorKey(code: string | undefined, message: string): string | undefined {
  const failure = pluginImportFailures.find(([id, legacy]) => code ? id === code : legacy.test(message.trim()));
  return failure ? 'connectorMarket.upload.' + failure[2] : undefined;
}

export function mapLocalPackageImportError(
  message: string,
  translate: (key: string) => string,
  keys: {
    readme: string;
    manifest: string;
    persona?: string;
    skillPathNotRelative?: string;
    alreadyInstalled?: string;
  },
): string {
  const text = message.trim();
  if (!text) return message;
  if (/missing README\.md/i.test(text)) {
    return translate(keys.readme);
  }
  if (/missing\/corrupt manifest\.json/i.test(text)) {
    return translate(keys.manifest);
  }
  if (keys.persona && /persona/i.test(text)) {
    return translate(keys.persona);
  }
  if (
    keys.skillPathNotRelative
    && /(?:agent_template|agent_group|plugin) skill dir must be package-relative/i.test(text)
  ) {
    return translate(keys.skillPathNotRelative);
  }
  if (keys.alreadyInstalled && /already (?:installed|active)/i.test(text)) {
    return translate(keys.alreadyInstalled);
  }
  return message;
}

export function isAgentGroupUploadFilename(name: string): boolean {
  const lower = name.toLowerCase();
  return AGENT_GROUP_ARCHIVE_EXTENSIONS.some(extension => lower.endsWith(extension));
}
