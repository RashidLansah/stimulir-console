import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Loader2, Plus, RefreshCw } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import {
  describeInferenceMode,
  describeLicenseStatus,
  formatExpiryCountdown,
  formatRelativeTime,
  listLicenses,
  type License,
  type LicenseStatus,
} from '@/lib/api/licenses';

const STATUS_BADGE_CLASS: Record<LicenseStatus, string> = {
  pending: 'border-yellow-300 bg-yellow-100 text-yellow-900 dark:border-yellow-700 dark:bg-yellow-950 dark:text-yellow-200',
  active: 'border-green-300 bg-green-100 text-green-900 dark:border-green-700 dark:bg-green-950 dark:text-green-200',
  suspended: 'border-orange-300 bg-orange-100 text-orange-900 dark:border-orange-700 dark:bg-orange-950 dark:text-orange-200',
  revoked: 'border-red-300 bg-red-100 text-red-900 dark:border-red-700 dark:bg-red-950 dark:text-red-200',
  expired: 'border-zinc-300 bg-zinc-100 text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300',
};

interface LicensesListPageProps {
  /**
   * Optional override used by tests so the page can render with provided
   * data without hitting the network. Production callers should not pass
   * this — the page fetches via `listLicenses()` itself.
   */
  initialLicenses?: License[];
  initialState?: 'idle' | 'loading' | 'error';
  initialError?: string | null;
  loader?: () => Promise<License[]>;
}

export function LicensesListPage({
  initialLicenses,
  initialState,
  initialError = null,
  loader,
}: LicensesListPageProps = {}) {
  const navigate = useNavigate();
  const [licenses, setLicenses] = useState<License[]>(initialLicenses || []);
  const [loading, setLoading] = useState<boolean>(initialState === 'loading');
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(initialError);

  useEffect(() => {
    // Skip auto-fetch if tests injected initial data.
    if (initialLicenses !== undefined || initialState === 'loading' || initialState === 'error') return;
    let cancelled = false;
    setLoading(true);
    (loader ? loader() : listLicenses())
      .then((rows) => {
        if (!cancelled) setLicenses(rows);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load licenses');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initialLicenses, initialState, loader]);

  const handleRefresh = async () => {
    setRefreshing(true);
    setError(null);
    try {
      const rows = await (loader ? loader() : listLicenses());
      setLicenses(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to refresh licenses');
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="finance-ops-theme h-screen overflow-y-auto bg-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card px-6 py-4">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => navigate('/ops/engineering/chat')}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-secondary"
              aria-label="Back to chat"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <div>
              <h1 className="text-lg font-semibold text-foreground">Hybrie licenses</h1>
              <p className="text-xs text-muted-foreground">Manage issued licenses, JWTs and api keys.</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleRefresh}
              disabled={refreshing}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:bg-secondary disabled:opacity-50"
              aria-label="Refresh"
            >
              <RefreshCw className={cn('h-4 w-4', refreshing && 'animate-spin')} />
            </button>
            <button
              type="button"
              onClick={() => navigate('/ops/engineering/licenses/new')}
              data-testid="licenses-list-new-license"
              className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90"
            >
              <Plus className="h-4 w-4" />
              Issue license
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-6">
        {error ? (
          <div data-testid="licenses-list-error" className="mb-4 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700">
            {error}
          </div>
        ) : null}

        {loading ? (
          <div data-testid="licenses-list-loading" className="flex items-center gap-2 py-12 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading licenses...
          </div>
        ) : licenses.length === 0 ? (
          <Card data-testid="licenses-list-empty" className="border-dashed">
            <CardContent className="flex flex-col items-start gap-3 p-8">
              <h2 className="text-base font-semibold text-foreground">No licenses yet</h2>
              <p className="max-w-md text-sm text-muted-foreground">
                Start a chat with the engineering agent — the &quot;Integrate Hybrie&quot; prompt walks you through the setup
                conversationally and lands you on the issuance wizard.
              </p>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => navigate('/ops/engineering/chat')}
                  className="rounded-md border border-border bg-card px-3 py-2 text-sm font-medium text-foreground hover:bg-secondary"
                >
                  Open engineering chat
                </button>
                <button
                  type="button"
                  onClick={() => navigate('/ops/engineering/licenses/new')}
                  className="rounded-md bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90"
                >
                  Skip the chat, fill the form
                </button>
              </div>
            </CardContent>
          </Card>
        ) : (
          <ul data-testid="licenses-list-rows" className="space-y-3">
            {licenses.map((license) => (
              <li key={license.id}>
                <button
                  type="button"
                  onClick={() => navigate(`/ops/engineering/licenses/${encodeURIComponent(license.id)}`)}
                  className="block w-full rounded-lg border border-border bg-card px-4 py-3 text-left transition-colors hover:bg-secondary/40"
                  data-testid={`licenses-list-row-${license.id}`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-sm font-semibold text-foreground">
                          {license.customer_label || license.id}
                        </span>
                        <Badge
                          variant="outline"
                          className={cn('border', STATUS_BADGE_CLASS[license.status] || '')}
                        >
                          {describeLicenseStatus(license.status)}
                        </Badge>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                        <span>{describeInferenceMode(license.inference_mode)}</span>
                        <span className="hidden sm:inline">·</span>
                        <span className="capitalize">{license.tier}</span>
                        {typeof license.max_qps === 'number' ? (
                          <>
                            <span className="hidden sm:inline">·</span>
                            <span>{license.max_qps} qps</span>
                          </>
                        ) : null}
                      </div>
                    </div>
                    <div className="flex flex-col items-end text-right">
                      {(() => {
                        const countdown = formatExpiryCountdown(license.expires_at);
                        if (!countdown) {
                          return <span className="text-xs text-muted-foreground">No expiry</span>;
                        }
                        const isExpired = countdown === 'Expired';
                        return (
                          <span
                            className={cn(
                              'text-xs font-medium',
                              isExpired ? 'text-red-600' : 'text-foreground'
                            )}
                          >
                            {countdown}
                          </span>
                        );
                      })()}
                      <span className="text-[11px] text-muted-foreground">
                        Last used {formatRelativeTime(license.last_used_at)}
                      </span>
                    </div>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}

export default LicensesListPage;
