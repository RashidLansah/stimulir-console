import React from 'react';

type Props = {
  name?: string;
  children: React.ReactNode;
};

type State = {
  error?: Error;
  errorInfo?: React.ErrorInfo;
  incidentId?: string;
};

function buildIncidentId(): string {
  try {
    // crypto.randomUUID is supported in modern browsers; fall back for older.
    return typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? (crypto as any).randomUUID()
      : `incident-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  } catch {
    return `incident-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  }
}

export class ErrorBoundary extends React.Component<Props, State> {
  state: State = {};

  static getDerivedStateFromError(error: Error): State {
    return { error, incidentId: buildIncidentId() };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    // Keep logs minimal; no secrets.
    console.error('[ErrorBoundary]', this.props.name || 'App', error, errorInfo);
    this.setState({ errorInfo });
  }

  render() {
    if (!this.state.error) return this.props.children;

    const title = this.props.name ? `${this.props.name} crashed` : 'Page crashed';
    const incidentId = this.state.incidentId || 'unknown';

    return (
      <div className="flex h-screen w-full items-center justify-center bg-[hsl(var(--chat-bg,30_25%_98%))] p-6">
        <div className="w-full max-w-xl rounded-2xl border border-border bg-card p-6 shadow-sm">
          <div className="text-lg font-semibold text-foreground">{title}</div>
          <div className="mt-1 text-sm text-muted-foreground">
            Something went wrong while rendering this screen.
          </div>
          <div className="mt-3 text-xs text-muted-foreground">
            Incident ID: <span className="font-mono">{incidentId}</span>
          </div>
          <div className="mt-5 flex gap-2">
            <button
              type="button"
              className="rounded-lg bg-[hsl(var(--primary,28_41%_63%))] px-3 py-2 text-sm font-semibold text-white"
              onClick={() => window.location.reload()}
            >
              Reload
            </button>
            <button
              type="button"
              className="rounded-lg border border-border px-3 py-2 text-sm font-semibold text-foreground"
              onClick={() => this.setState({})}
            >
              Try again
            </button>
          </div>

          {import.meta.env.DEV && (
            <pre className="mt-5 max-h-64 overflow-auto rounded-lg border border-border bg-background p-3 text-[11px] text-foreground/80">
{String(this.state.error?.stack || this.state.error?.message || this.state.error)}
            </pre>
          )}
        </div>
      </div>
    );
  }
}

