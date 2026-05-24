import { CheckCircle2, CircleDashed, Layers, Settings2, AlertTriangle, XCircle } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import { CopyableInline } from './CopyableInline';

export type BYOKProviderKey = 'openai' | 'anthropic' | 'gemini' | 'mistral';
export type BYOKProviderStatus = 'active' | 'disabled' | 'invalid' | 'not_configured';

export interface BYOKProviderTile {
  provider: BYOKProviderKey;
  label?: string;
  status: BYOKProviderStatus;
  last_verified_at: string | null;
  last_error?: string | null;
  /** Optional override for the static SVG logo. Falls back to a lucide placeholder. */
  logo_url?: string | null;
  /** Optional encrypted-store credential id (e.g. `cred_abc123`). When
   *  present we surface it as a click-to-copy chip so support flows can
   *  reference the row without exposing the secret. */
  credential_id?: string | null;
}

export interface BYOKGridProps {
  title?: string;
  description?: string;
  providers: BYOKProviderTile[];
  className?: string;
  /** Called when a tile's "Configure" button is clicked. Receives the
   *  provider slug so the parent can open a `BYOKAddForm` pre-filled
   *  for that vendor. When omitted, the button shows a P0 fallback
   *  toast so the component remains self-contained in chat contexts
   *  where there's no parent to handle the click. */
  onConfigure?: (provider: BYOKProviderKey, tile: BYOKProviderTile) => void;
}

const PROVIDER_LABELS: Record<BYOKProviderKey, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  gemini: 'Google Gemini',
  mistral: 'Mistral',
};

function statusBadgeClass(status: BYOKProviderStatus): string {
  if (status === 'active') return 'bg-primary/10 text-primary';
  if (status === 'disabled') return 'bg-muted text-muted-foreground';
  if (status === 'invalid') return 'bg-destructive/10 text-destructive';
  return 'bg-secondary text-muted-foreground';
}

function statusIcon(status: BYOKProviderStatus) {
  if (status === 'active') return CheckCircle2;
  if (status === 'disabled') return CircleDashed;
  if (status === 'invalid') return XCircle;
  return AlertTriangle;
}

function statusLabel(status: BYOKProviderStatus): string {
  if (status === 'not_configured') return 'not configured';
  return status;
}

function formatTimestamp(value: string | null): string {
  if (!value) return 'Never';
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleString();
}

export function BYOKGrid({
  title = 'BYOK providers',
  description = 'Configure vendor credentials. Requests route directly from your HybrIE SDK to the provider.',
  providers,
  className,
  onConfigure,
}: BYOKGridProps) {
  const { addToast } = useToast();

  const handleConfigure = (tile: BYOKProviderTile) => {
    if (onConfigure) {
      onConfigure(tile.provider, tile);
      return;
    }
    // Chat-context fallback: no parent handler wired, so surface a hint
    // that the action lives in the Adaptive Inference tab.
    addToast(
      `Open Business Profiles → Adaptive Inference to configure ${PROVIDER_LABELS[tile.provider]}.`,
      'info',
    );
  };

  return (
    <Card className={cn('border-border bg-card text-card-foreground', className)}>
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Layers className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">{title}</CardTitle>
          {description ? (
            <CardDescription className="text-xs text-muted-foreground">{description}</CardDescription>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {providers.map((tile) => {
            const StatusIcon = statusIcon(tile.status);
            const label = tile.label || PROVIDER_LABELS[tile.provider] || tile.provider;
            return (
              <div
                key={tile.provider}
                className="flex flex-col gap-3 rounded-lg border border-border bg-background p-3"
              >
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-md bg-muted text-muted-foreground">
                    {tile.logo_url ? (
                      <img src={tile.logo_url} alt={label} className="h-6 w-6 object-contain" />
                    ) : (
                      <Layers className="h-4 w-4" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <div className="truncate text-sm font-semibold text-foreground">{label}</div>
                      <span
                        className={cn(
                          'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase',
                          statusBadgeClass(tile.status),
                        )}
                      >
                        <StatusIcon className="h-3 w-3" />
                        {statusLabel(tile.status)}
                      </span>
                    </div>
                    <div className="mt-1 text-[11px] text-muted-foreground">
                      Last verified: {formatTimestamp(tile.last_verified_at)}
                    </div>
                    {tile.credential_id ? (
                      <div className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground">
                        <span>id:</span>
                        <CopyableInline
                          value={tile.credential_id}
                          revealed={true}
                          toggleable={false}
                          ariaLabel={`Copy credential id ${tile.credential_id}`}
                          className="text-[11px]"
                        />
                      </div>
                    ) : null}
                    {tile.last_error ? (
                      <div className="mt-1 truncate text-[11px] text-destructive">{tile.last_error}</div>
                    ) : null}
                  </div>
                </div>
                <div className="flex items-center justify-end">
                  <button
                    type="button"
                    onClick={() => handleConfigure(tile)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary"
                  >
                    <Settings2 className="h-3 w-3" />
                    Configure
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}
