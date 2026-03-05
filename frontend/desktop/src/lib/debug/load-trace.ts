export type LoadTraceEntry = {
  ts: string;
  ms: number | null;
  stage: string;
  payload: Record<string, unknown>;
};

const TRACE_STORAGE_KEY = 'stimulir:debug:load-trace';
const TRACE_QUERY_KEYS = ['traceLoad', 'loadTrace', 'debugLoad'];
const TRACE_MAX_ENTRIES = 500;

function hasWindow(): boolean {
  return typeof window !== 'undefined';
}

function isQueryEnabled(): boolean {
  if (!hasWindow()) return false;
  try {
    const params = new URLSearchParams(window.location.search || '');
    return TRACE_QUERY_KEYS.some((key) => params.get(key) === '1' || params.get(key) === 'true');
  } catch {
    return false;
  }
}

function isStorageEnabled(): boolean {
  if (!hasWindow()) return false;
  try {
    return String(window.localStorage.getItem(TRACE_STORAGE_KEY) || '').trim() === '1';
  } catch {
    return false;
  }
}

export function isLoadTraceEnabled(): boolean {
  return isQueryEnabled() || isStorageEnabled();
}

function getTraceBuffer(): LoadTraceEntry[] {
  if (!hasWindow()) return [];
  const existing = (window as any).__stimulirLoadTrace;
  if (!Array.isArray(existing)) {
    (window as any).__stimulirLoadTrace = [];
    return (window as any).__stimulirLoadTrace as LoadTraceEntry[];
  }
  return existing as LoadTraceEntry[];
}

export function clearLoadTrace(): void {
  if (!hasWindow()) return;
  (window as any).__stimulirLoadTrace = [];
}

export function traceLoad(stage: string, payload: Record<string, unknown> = {}): void {
  if (!isLoadTraceEnabled()) return;

  const entry: LoadTraceEntry = {
    ts: new Date().toISOString(),
    ms: typeof performance !== 'undefined' ? Math.round(performance.now()) : null,
    stage,
    payload,
  };

  const buffer = getTraceBuffer();
  buffer.push(entry);
  if (buffer.length > TRACE_MAX_ENTRIES) {
    buffer.splice(0, buffer.length - TRACE_MAX_ENTRIES);
  }

  try {
    const msLabel = entry.ms == null ? 'na' : String(entry.ms);
    console.info(`[load-trace ${msLabel}ms] ${stage}`, payload);
  } catch {
    // ignore console errors
  }
}

declare global {
  interface Window {
    __stimulirLoadTrace?: LoadTraceEntry[];
  }
}
