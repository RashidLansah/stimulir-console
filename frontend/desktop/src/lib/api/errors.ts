type ApiErrorLike = {
  response?: {
    status?: number;
    statusText?: string;
    data?: unknown;
  };
  message?: unknown;
};

function readString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function readErrorObject(value: unknown): string {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return '';

  const record = value as Record<string, unknown>;
  return (
    readString(record.detail) ||
    readString(record.message) ||
    readString(record.error) ||
    readString(record.code)
  );
}

function readResponseData(value: unknown): string {
  if (typeof value === 'string') return value.trim();
  if (!value || typeof value !== 'object' || Array.isArray(value)) return '';

  const record = value as Record<string, unknown>;
  return (
    readString(record.detail) ||
    readErrorObject(record.detail) ||
    readString(record.message) ||
    readString(record.error) ||
    readErrorObject(record.error)
  );
}

export function extractApiErrorMessage(error: unknown, fallback = 'Request failed'): string {
  const candidate = error as ApiErrorLike | null;
  const responseMessage = readResponseData(candidate?.response?.data);
  if (responseMessage) return responseMessage;

  const directMessage = readString(candidate?.message);
  if (directMessage) return directMessage;

  const status = Number(candidate?.response?.status || 0);
  const statusText = readString(candidate?.response?.statusText);
  if (status) return `${fallback} (HTTP ${status}${statusText ? ` ${statusText}` : ''})`;

  return fallback;
}
