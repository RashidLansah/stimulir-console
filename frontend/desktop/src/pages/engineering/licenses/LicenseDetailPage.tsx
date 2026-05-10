import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Check, Copy, Loader2, RefreshCw, ShieldAlert } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import {
  describeInferenceMode,
  describeLicenseStatus,
  formatExpiryCountdown,
  formatRelativeTime,
  getLicense,
  revokeLicense,
  type License,
  type LicenseStatus,
} from '@/lib/api/licenses';
import { IntegrationSnippet } from './IntegrationSnippet';
import { LicenseApprovalSnippet } from './LicenseApprovalSnippet';
import { RotateKeyDialog } from './RotateKeyDialog';

const STATUS_BADGE_CLASS: Record<LicenseStatus, string> = {
  pending: 'border-yellow-300 bg-yellow-100 text-yellow-900',
  active: 'border-green-300 bg-green-100 text-green-900',
  suspended: 'border-orange-300 bg-orange-100 text-orange-900',
  revoked: 'border-red-300 bg-red-100 text-red-900',
  expired: 'border-zinc-300 bg-zinc-100 text-zinc-700',
};

interface LocationState {
  freshApiKey?: string;
  freshLicense?: License;
}

export function LicenseDetailPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { id } = useParams<{ id: string }>();
  const { confirm } = useAppDialog();
  const { addToast } = useToast();

  const initialState = (location.state || null) as LocationState | null;

  const [license, setLicense] = useState<License | null>(initialState?.freshLicense || null);
  const [loading, setLoading] = useState<boolean>(!initialState?.freshLicense);
  const [error, setError] = useState<string | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const [rotateOpen, setRotateOpen] = useState(false);
  const [copiedJwt, setCopiedJwt] = useState(false);

  // Plaintext api_key. Stored in component state ONLY for one render cycle —
  // dropped on confirmation. Never persisted anywhere.
  const [pendingApiKey, setPendingApiKey] = useState<string | null>(initialState?.freshApiKey || null);

  // Once we've consumed router state, scrub it so a refresh wouldn't re-show
  // the api_key (state is in-memory but a deep-link reload would clear it).
  useEffect(() => {
    if (initialState && (initialState.freshApiKey || initialState.freshLicense)) {
      try {
        window.history.replaceState({}, '', location.pathname + location.search);
      } catch {
        // no-op
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!id) return;
    if (license && license.id === id) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    getLicense(id)
      .then((row) => {
        if (!cancelled) setLicense(row);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load license');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const expiry = useMemo(() => formatExpiryCountdown(license?.expires_at), [license?.expires_at]);

  const copyJwt = async () => {
    if (!license?.jwt) return;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard) {
        await navigator.clipboard.writeText(license.jwt);
      }
      setCopiedJwt(true);
      setTimeout(() => setCopiedJwt(false), 1800);
    } catch {
      // best-effort
    }
  };

  const handleRevoke = async () => {
    if (!license) return;
    const confirmed = await confirm({
      title: 'Revoke this license?',
      message: 'Once revoked, the JWT and api_key both stop working. This action cannot be undone.',
      confirmText: 'Revoke',
      destructive: true,
    });
    if (!confirmed) return;
    setRevokeBusy(true);
    try {
      const updated = await revokeLicense(license.id);
      setLicense(updated);
      addToast(`License revoked — ${license.customer_label || license.id}`, 'success');
    } catch (err) {
      addToast(
        `Revoke failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
        'error'
      );
    } finally {
      setRevokeBusy(false);
    }
  };

  const handleApprovalAcknowledged = () => {
    setPendingApiKey(null);
  };

  const handleRotateCompleted = (updated: License) => {
    setLicense(updated);
    setRotateOpen(false);
    addToast('Key rotated — update HYBRIE_API_KEY in your deployments.', 'success');
  };

  return (
    <div className="finance-ops-theme h-screen overflow-y-auto bg-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card px-6 py-4">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => navigate('/ops/engineering/licenses')}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-secondary"
              aria-label="Back to licenses"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <div className="min-w-0">
              <h1 className="truncate text-lg font-semibold text-foreground">
                {license?.customer_label || (loading ? 'Loading...' : 'License')}
              </h1>
              <p className="truncate text-xs text-muted-foreground">
                {license ? <>License id <span className="font-mono">{license.id}</span></> : null}
              </p>
            </div>
          </div>
          {license ? (
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline" className={cn('border', STATUS_BADGE_CLASS[license.status] || '')}>
                {describeLicenseStatus(license.status)}
              </Badge>
              <button
                type="button"
                onClick={() => setRotateOpen(true)}
                disabled={license.status === 'revoked'}
                data-testid="license-detail-rotate-button"
                className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-sm font-medium text-foreground hover:bg-secondary disabled:opacity-50"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Rotate api_key
              </button>
              <button
                type="button"
                onClick={handleRevoke}
                disabled={license.status === 'revoked' || revokeBusy}
                data-testid="license-detail-revoke-button"
                className="inline-flex items-center gap-1.5 rounded-md border border-[hsl(var(--destructive)/0.4)] bg-[hsl(var(--destructive)/0.1)] px-3 py-1.5 text-sm font-medium text-[hsl(var(--destructive))] hover:opacity-90 disabled:opacity-50"
              >
                <ShieldAlert className="h-3.5 w-3.5" />
                {revokeBusy ? 'Revoking...' : 'Revoke'}
              </button>
            </div>
          ) : null}
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-6 px-6 py-6">
        {error ? (
          <div className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
        ) : null}

        {loading && !license ? (
          <div className="flex items-center gap-2 py-12 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading license...
          </div>
        ) : null}

        {pendingApiKey && license ? (
          <LicenseApprovalSnippet
            apiKey={pendingApiKey}
            jwt={license.jwt || null}
            onConfirmed={handleApprovalAcknowledged}
            title="License approved — copy your api_key"
          />
        ) : null}

        {license ? (
          <>
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">Overview</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
                <Field label="Inference mode" value={describeInferenceMode(license.inference_mode)} />
                <Field label="Tier" value={license.tier} capitalize />
                <Field label="Max QPS" value={license.max_qps != null ? String(license.max_qps) : '—'} />
                <Field
                  label="Monthly request quota"
                  value={
                    license.monthly_request_quota != null
                      ? license.monthly_request_quota.toLocaleString()
                      : '—'
                  }
                />
                <Field
                  label="Allowed providers"
                  value={
                    license.allowed_providers?.length
                      ? license.allowed_providers.join(', ')
                      : '—'
                  }
                />
                <Field
                  label="Capabilities"
                  value={license.capabilities?.length ? license.capabilities.join(', ') : '—'}
                />
                <Field label="Expires" value={expiry || 'No expiry'} />
                <Field label="Last used" value={formatRelativeTime(license.last_used_at)} />
                {license.stripe_customer_id ? (
                  <Field label="Stripe customer" value={license.stripe_customer_id} mono />
                ) : null}
                {license.use_case ? <Field label="Use case" value={license.use_case} /> : null}
              </CardContent>
            </Card>

            {license.jwt ? (
              <Card>
                <CardHeader className="flex-row items-center justify-between pb-3">
                  <CardTitle className="text-base">License JWT</CardTitle>
                  <button
                    type="button"
                    onClick={copyJwt}
                    data-testid="license-detail-copy-jwt"
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors',
                      copiedJwt
                        ? 'border-primary bg-primary text-primary-foreground'
                        : 'border-border bg-card text-foreground hover:bg-secondary'
                    )}
                  >
                    {copiedJwt ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    {copiedJwt ? 'Copied' : 'Copy'}
                  </button>
                </CardHeader>
                <CardContent>
                  <code className="block break-all rounded-md border border-border bg-muted/40 p-3 font-mono text-xs">
                    {license.jwt}
                  </code>
                  <p className="mt-2 text-xs text-muted-foreground">
                    The JWT is safe to keep — only the <code className="font-mono">api_key</code> requires one-time
                    handling.
                  </p>
                </CardContent>
              </Card>
            ) : null}

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">Integration snippet</CardTitle>
              </CardHeader>
              <CardContent>
                <IntegrationSnippet license={license} />
              </CardContent>
            </Card>
          </>
        ) : null}
      </main>

      {license ? (
        <RotateKeyDialog
          license={license}
          open={rotateOpen}
          onClose={() => setRotateOpen(false)}
          onCompleted={handleRotateCompleted}
        />
      ) : null}
    </div>
  );
}

interface FieldProps {
  label: string;
  value: string;
  mono?: boolean;
  capitalize?: boolean;
}

function Field({ label, value, mono, capitalize }: FieldProps) {
  return (
    <div className="flex flex-col">
      <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
      <span
        className={cn(
          'text-sm text-foreground',
          mono && 'font-mono',
          capitalize && 'capitalize'
        )}
      >
        {value}
      </span>
    </div>
  );
}

export default LicenseDetailPage;
