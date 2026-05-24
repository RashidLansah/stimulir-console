import { Cloud, Cpu, Key, Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useAppDialog } from '@/components/ui/app-dialog';
import { cn } from '@/lib/utils';

export interface DeploymentModesOverviewProps {
  /**
   * When true, render with reduced padding and smaller text — used for the
   * inline ext-app card variant in agent chat. The desktop billing panel uses
   * the default (non-compact) variant.
   */
  compact?: boolean;
  className?: string;
}

type DeploymentModeId = 'byok' | 'mi' | 'byoc';

interface DeploymentMode {
  id: DeploymentModeId;
  name: string;
  tagline: string;
  price: string;
  priceDetail: string;
  bullets: string[];
  cta: string;
  icon: typeof Key;
  disabled?: boolean;
}

const MODES: DeploymentMode[] = [
  {
    id: 'byok',
    name: 'BYOK',
    tagline: 'Bring your own keys',
    price: '£50 / month',
    priceDetail: '+ vendor direct billing',
    bullets: [
      'Plug in your OpenAI, Anthropic, Gemini, or Mistral keys',
      'Requests route directly from HybrIE to your chosen vendor',
      'You stay on each vendor’s native pricing and quotas',
      'Best for teams already paying upstream providers',
    ],
    cta: 'Manage providers',
    icon: Key,
  },
  {
    id: 'mi',
    name: 'MI',
    tagline: 'Managed Inference',
    price: '£50 / month',
    // Billing infrastructure (Autumn / Stripe / etc.) is implementation
    // detail — never surface it in customer-facing copy. The user pays
    // the £50/month + per-token MI rate; how we record + invoice is
    // ours to manage.
    priceDetail: '+ per-token usage at MI rates',
    bullets: [
      'Stimulir manages routing across pooled capacity',
      'Adaptive provider failover and cost-aware selection',
      'Single bill, single contract, blended unit economics',
      'Ideal for teams that want zero vendor admin',
    ],
    cta: 'View usage',
    icon: Cpu,
  },
  {
    id: 'byoc',
    name: 'BYOC',
    tagline: 'Bring your own cloud',
    price: '£200 / month',
    priceDetail: '+ £2,500 one-time setup',
    bullets: [
      'Dedicated cloud isolation in customer-owned AWS/GCP/Azure',
      'Adaptive routing across customer’s reserved capacity',
      'Custom SLA + dedicated support',
      'Setup fee covers IaC provisioning + onboarding',
    ],
    cta: 'Join waitlist',
    icon: Cloud,
    disabled: true,
  },
];

function ModeCard({
  mode,
  compact,
  onWaitlist,
  onNavigate,
}: {
  mode: DeploymentMode;
  compact: boolean;
  onWaitlist?: () => void;
  onNavigate?: (modeId: DeploymentMode['id']) => void;
}) {
  const Icon = mode.icon;
  const isDisabled = Boolean(mode.disabled);
  const padding = compact ? 'p-3' : 'p-5';
  const bulletText = compact ? 'text-xs' : 'text-sm';
  const titleSize = compact ? 'text-sm' : 'text-base';
  const ctaPadding = compact ? 'px-2.5 py-1.5 text-xs' : 'px-3 py-2 text-sm';

  const handleCtaClick = () => {
    if (isDisabled) {
      onWaitlist?.();
      return;
    }
    onNavigate?.(mode.id);
  };

  return (
    <Card
      className={cn(
        'flex h-full flex-col border-border bg-card text-card-foreground transition-colors',
        isDisabled && 'opacity-60',
      )}
      aria-disabled={isDisabled || undefined}
      data-mode-id={mode.id}
    >
      <CardHeader className={cn('flex flex-col gap-2 space-y-0', padding)}>
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <span
              className={cn(
                'flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10 text-primary',
                compact && 'h-7 w-7',
              )}
            >
              <Icon className={cn('h-4 w-4', compact && 'h-3.5 w-3.5')} />
            </span>
            <div className="min-w-0">
              <CardTitle className={cn('font-semibold leading-tight', titleSize)}>
                {mode.name}
              </CardTitle>
              <CardDescription className="text-xs text-muted-foreground">
                {mode.tagline}
              </CardDescription>
            </div>
          </div>
          {isDisabled ? (
            <Badge
              variant="secondary"
              className="shrink-0 text-[10px] uppercase tracking-wide"
            >
              <Sparkles className="mr-1 h-3 w-3" />
              Coming soon
            </Badge>
          ) : null}
        </div>
        <div className="mt-1">
          <div className={cn('font-semibold text-foreground', compact ? 'text-sm' : 'text-base')}>
            {mode.price}
          </div>
          <div className="text-xs text-muted-foreground">{mode.priceDetail}</div>
        </div>
      </CardHeader>
      <CardContent
        className={cn(
          'flex flex-1 flex-col gap-3',
          padding,
          'pt-0',
          isDisabled && 'cursor-not-allowed',
        )}
      >
        <ul className={cn('flex flex-col gap-1.5 text-muted-foreground', bulletText)}>
          {mode.bullets.map((bullet) => (
            <li key={bullet} className="flex gap-2">
              <span aria-hidden className="mt-1 inline-block h-1.5 w-1.5 shrink-0 rounded-full bg-primary/60" />
              <span className="leading-snug">{bullet}</span>
            </li>
          ))}
        </ul>
        <div className="mt-auto flex items-center justify-end">
          <button
            type="button"
            onClick={handleCtaClick}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md border border-border bg-background font-medium text-foreground transition-colors',
              ctaPadding,
              isDisabled
                ? 'hover:bg-secondary'
                : 'hover:bg-secondary',
            )}
          >
            {mode.cta}
          </button>
        </div>
      </CardContent>
    </Card>
  );
}

export function DeploymentModesOverview({
  compact = false,
  className,
}: DeploymentModesOverviewProps) {
  const dialog = useAppDialog();
  const navigate = useNavigate();

  // Map each active mode's CTA to the right Adaptive Inference subtab.
  // - BYOK "Manage providers" → /profiles?tab=adaptive-inference&sub=byok
  // - MI   "View usage"       → /profiles?tab=adaptive-inference&sub=usage
  // BYOC stays on the waitlist dialog (no inference surface yet).
  const handleNavigate = (modeId: DeploymentModeId) => {
    const subtab = modeId === 'byok' ? 'byok' : modeId === 'mi' ? 'usage' : 'api-keys';
    navigate(`/profiles?tab=adaptive-inference&sub=${subtab}`);
  };

  const handleWaitlist = () => {
    void dialog.alert({
      title: 'BYOC is coming soon',
      message: (
        <div className="space-y-2">
          <p>
            Bring Your Own Cloud lets you run HybrIE inside your own AWS, GCP, or Azure
            account with dedicated isolation, adaptive routing across reserved capacity,
            and a custom SLA.
          </p>
          <p>
            We&rsquo;re onboarding design partners now. Tell us a bit about your stack and
            we&rsquo;ll reach out with a tailored setup plan.
          </p>
          <p>
            Email{' '}
            <a
              href="mailto:hello@stimulir.com?subject=BYOC%20waitlist"
              className="font-medium text-primary underline underline-offset-2"
            >
              hello@stimulir.com
            </a>{' '}
            with the subject line &ldquo;BYOC waitlist&rdquo;.
          </p>
        </div>
      ),
      confirmText: 'Got it',
    });
  };

  return (
    <section
      className={cn('w-full', className)}
      aria-label="HybrIE deployment modes overview"
    >
      <div className={cn('mb-3', compact && 'mb-2')}>
        <h3
          className={cn(
            'font-semibold text-foreground',
            compact ? 'text-sm' : 'text-base',
          )}
        >
          HybrIE deployment modes
        </h3>
        <p className="text-xs text-muted-foreground">
          Choose how inference is provisioned, billed, and isolated for this workspace.
        </p>
      </div>
      <div
        className={cn(
          'grid grid-cols-1 gap-3 md:grid-cols-3',
          compact && 'gap-2',
        )}
      >
        {MODES.map((mode) => (
          <ModeCard
            key={mode.id}
            mode={mode}
            compact={compact}
            onWaitlist={mode.id === 'byoc' ? handleWaitlist : undefined}
            onNavigate={mode.id === 'byoc' ? undefined : handleNavigate}
          />
        ))}
      </div>
    </section>
  );
}
