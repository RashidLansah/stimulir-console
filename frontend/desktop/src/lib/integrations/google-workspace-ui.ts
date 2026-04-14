type GoogleWorkspaceStatusLike = {
  connected?: boolean | null;
  has_token?: boolean | null;
  connected_email?: string | null;
  scope_metadata_available?: boolean | null;
  missing_scopes?: readonly string[] | null;
  last_error?: string | null;
};

const GOOGLE_WORKSPACE_CAPABILITY_ORDER = ['Gmail', 'Calendar', 'Google Sheets', 'Google Docs'] as const;

function normalizeMissingScopes(missingScopes: readonly string[] | null | undefined): string[] {
  return Array.isArray(missingScopes)
    ? missingScopes.map((scope) => String(scope || '').trim()).filter(Boolean)
    : [];
}

export function googleWorkspaceMissingCapabilityLabels(
  missingScopes: readonly string[] | null | undefined,
): string[] {
  const labels = new Set<string>();
  for (const scope of normalizeMissingScopes(missingScopes)) {
    if (scope.includes('/gmail.')) {
      labels.add('Gmail');
      continue;
    }
    if (scope.includes('/calendar.')) {
      labels.add('Calendar');
      continue;
    }
    if (scope.includes('/spreadsheets')) {
      labels.add('Google Sheets');
      continue;
    }
    if (scope.includes('/drive.')) {
      labels.add('Google Docs');
      continue;
    }
    if (scope.includes('/documents')) {
      labels.add('Google Docs');
    }
  }
  return GOOGLE_WORKSPACE_CAPABILITY_ORDER.filter((label) => labels.has(label));
}

export function summarizeGoogleWorkspaceMissingCapabilities(
  missingScopes: readonly string[] | null | undefined,
): string {
  const labels = googleWorkspaceMissingCapabilityLabels(missingScopes);
  if (!labels.length) return 'additional Google Workspace access';
  if (labels.length === 1) return labels[0];
  if (labels.length === 2) return `${labels[0]} and ${labels[1]}`;
  return `${labels.slice(0, -1).join(', ')}, and ${labels[labels.length - 1]}`;
}

export function describeGoogleWorkspaceConnection(status: GoogleWorkspaceStatusLike | null | undefined): {
  label: 'Connected' | 'Needs reconnect' | 'Error' | 'Not connected';
  connected: boolean;
  needsReconnect: boolean;
  detail: string;
} {
  const connectedEmail = String(status?.connected_email || '').trim();
  const missingSummary = summarizeGoogleWorkspaceMissingCapabilities(status?.missing_scopes);
  const missingLabels = googleWorkspaceMissingCapabilityLabels(status?.missing_scopes);
  const hasConnection = Boolean(status?.connected ?? status?.has_token);
  const scopeMetadataAvailable = status?.scope_metadata_available !== false;
  const lastError = String(status?.last_error || '').trim();

  if (lastError) {
    return {
      label: 'Error',
      connected: false,
      needsReconnect: false,
      detail: lastError,
    };
  }

  if (!hasConnection) {
    return {
      label: 'Not connected',
      connected: false,
      needsReconnect: false,
      detail: 'Connect your own Google account for this workspace.',
    };
  }

  if (!scopeMetadataAvailable) {
    return {
      label: 'Needs reconnect',
      connected: false,
      needsReconnect: true,
      detail: connectedEmail
        ? `Connected as ${connectedEmail}, but this connection was saved without Google access metadata. Reconnect once to refresh Gmail, Calendar, Google Sheets, and Google Docs access.`
        : 'Google Workspace is connected, but this connection was saved without Google access metadata. Reconnect once to refresh Gmail, Calendar, Google Sheets, and Google Docs access.',
    };
  }

  if (missingLabels.length > 0) {
    return {
      label: 'Needs reconnect',
      connected: false,
      needsReconnect: true,
      detail: connectedEmail
        ? `Connected as ${connectedEmail}, but missing ${missingSummary}. Reconnect to finish chat, scheduling, and export actions.`
        : `Google Workspace is connected, but missing ${missingSummary}. Reconnect to finish chat, scheduling, and export actions.`,
    };
  }

  return {
    label: 'Connected',
    connected: true,
    needsReconnect: false,
    detail: connectedEmail
      ? `Connected as ${connectedEmail}.`
      : 'Ready for Gmail, Calendar, Google Sheets, and Google Docs.',
  };
}

function stripHtml(value: string): string {
  return value
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function extractApiErrorDetail(input: unknown, fallback = 'Request failed'): string {
  const candidate = input as {
    response?: { data?: unknown; status?: number; statusText?: string };
    message?: string;
    error?: string;
  } | null;

  const responseData = candidate?.response?.data;
  const nestedErrorDetail =
    typeof responseData === 'object' && responseData && !Array.isArray(responseData)
      ? (() => {
          const errorObject = (responseData as Record<string, unknown>).error;
          if (!errorObject || typeof errorObject !== 'object' || Array.isArray(errorObject)) return '';
          return String(
            (errorObject as Record<string, unknown>).detail ||
            (errorObject as Record<string, unknown>).message ||
            (errorObject as Record<string, unknown>).code ||
            ''
          ).trim();
        })()
      : '';
  const topLevelError =
    typeof responseData === 'object' &&
    responseData &&
    !Array.isArray(responseData) &&
    typeof (responseData as Record<string, unknown>).error === 'string'
      ? String((responseData as Record<string, unknown>).error || '').trim()
      : '';
  const directDetail =
    (typeof responseData === 'object' && responseData && !Array.isArray(responseData)
      ? String(
          (responseData as Record<string, unknown>).detail ||
          (responseData as Record<string, unknown>).message ||
          ''
        ).trim()
      : '') ||
    topLevelError ||
    nestedErrorDetail ||
    String(candidate?.error || '').trim() ||
    String(candidate?.message || '').trim();

  if (directDetail) return directDetail;

  if (typeof responseData === 'string') {
    const stripped = stripHtml(responseData);
    if (stripped) return stripped.slice(0, 240);
  }

  const status = Number(candidate?.response?.status || 0);
  const statusText = String(candidate?.response?.statusText || '').trim();
  if (status) return `${fallback} (HTTP ${status}${statusText ? ` ${statusText}` : ''})`;
  return fallback;
}
