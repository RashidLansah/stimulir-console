import { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, ExternalLink, Link2, Loader2, ShieldCheck, Sparkles, X, Workflow } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import {
  capabilitiesApi,
  mergeRuntimeExtAppCards,
  toRuntimeExtAppCards,
  type CapabilityExecuteResponse,
  type RuntimeExtAppCard,
} from '@/lib/api/capabilities';
import { storeReturnTo } from '@/lib/navigation/continuity';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import {
  OAUTH_EVENT_KEY,
  isFreshOAuthEvent,
  readLatestOAuthEvent,
  readOAuthEvent,
  type OAuthEventPayload,
} from '@/lib/integrations/oauth-events';

function runtimeCardKey(card: RuntimeExtAppCard): string {
  return `${card.invocationId}:${card.cardId}`;
}

function statusBadgeClass(status: RuntimeExtAppCard['status']): string {
  if (status === 'complete') return 'bg-emerald-100 text-emerald-700';
  if (status === 'failed') return 'bg-rose-100 text-rose-700';
  if (status === 'dismissed') return 'bg-slate-100 text-slate-600';
  if (status === 'in_progress') return 'bg-amber-100 text-amber-700';
  return 'bg-secondary text-muted-foreground';
}

function cardIcon(card: RuntimeExtAppCard) {
  if (card.type === 'pending_confirmation') return ShieldCheck;
  if (card.type === 'integration_connect') return Link2;
  if (card.type === 'plan_selection') return Sparkles;
  if (card.type === 'domain_preferences') return Workflow;
  return CheckCircle2;
}

function primaryActionLabel(card: RuntimeExtAppCard): string | null {
  if (card.type === 'pending_confirmation') return 'Confirm';
  if (card.type === 'integration_connect') return 'Continue';
  if (card.type === 'plan_selection' && String(card.payload?.url || '').trim()) return 'Open checkout';
  return null;
}

export function ExtAppCardHost({
  cards,
  className,
}: {
  cards: RuntimeExtAppCard[];
  className?: string;
}) {
  const navigate = useNavigate();
  const { addToast } = useToast();
  const [localCards, setLocalCards] = useState<RuntimeExtAppCard[]>(cards);
  const [busyKeys, setBusyKeys] = useState<Record<string, boolean>>({});
  const processedOauthEventIdsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (cards.length === 0) {
      setLocalCards([]);
      return;
    }
    setLocalCards((prev) => mergeRuntimeExtAppCards(prev, cards));
  }, [cards]);

  useEffect(() => {
    const matchesIntegrationCard = (card: RuntimeExtAppCard, payload: OAuthEventPayload) => {
      if (card.type !== 'integration_connect') return false;
      const provider = String(card.payload?.provider || '').trim().toLowerCase();
      const eventProvider = String(payload.provider || '').trim().toLowerCase();
      if (provider && eventProvider && provider !== eventProvider) return false;
      const cardBusinessProfileId = String(card.payload?.businessProfileId || '').trim();
      const eventBusinessProfileId = String(payload.business_profile_id || '').trim();
      if (cardBusinessProfileId && eventBusinessProfileId && cardBusinessProfileId !== eventBusinessProfileId) {
        return false;
      }
      return true;
    };

    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {
      if (!payload || !isFreshOAuthEvent(payload)) return;
      if (payload.event_id && processedOauthEventIdsRef.current.has(payload.event_id)) return;
      const matchingCards = localCards.filter((card) => matchesIntegrationCard(card, payload));
      if (matchingCards.length === 0) return;

      if (payload.event_id) {
        processedOauthEventIdsRef.current.add(payload.event_id);
      }

      for (const card of matchingCards) {
        updateBusy(card, true);
        try {
          const response = await capabilitiesApi.uiEvent({
            invocationId: card.invocationId,
            scope: card.scope,
            eventType: 'oauth_callback',
            cardId: card.cardId,
            payload: {
              status: payload.type === 'OAUTH_SUCCESS' || payload.type === 'MCP_OAUTH_SUCCESS' ? 'success' : 'error',
              provider: payload.provider,
              source: payload.source,
              businessProfileId: payload.business_profile_id,
              connectionId: payload.connection_id,
              eventId: payload.event_id,
              error: payload.error,
            },
          });
          applyUiActions(response);
          replaceFromResponse(card, response);
        } catch (error: any) {
          addToast(error?.response?.data?.detail || error?.message || 'Failed to resume OAuth flow.', 'error');
        } finally {
          updateBusy(card, false);
        }
      }
    };

    void processOAuthEvent(readLatestOAuthEvent());

    const onStorage = (event: StorageEvent) => {
      if (event.key !== OAUTH_EVENT_KEY) return;
      void processOAuthEvent(readOAuthEvent(event.newValue));
    };

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data || {};
      const type = String(data.type || '').trim();
      if (type !== 'OAUTH_SUCCESS' && type !== 'OAUTH_ERROR' && type !== 'MCP_OAUTH_SUCCESS' && type !== 'MCP_OAUTH_ERROR') {
        return;
      }
      void processOAuthEvent({
        type: type as OAuthEventPayload['type'],
        event_id: String(data.event_id || `ext-app-${Date.now()}`),
        emitted_at: new Date().toISOString(),
        source: data.source,
        provider: data.provider,
        connection_id: data.connectionId || data.connection_id,
        business_profile_id: data.businessProfileId || data.business_profile_id,
        error: data.error,
      });
    };

    window.addEventListener('storage', onStorage);
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('message', onMessage);
    };
  }, [addToast, localCards, navigate]);

  const orderedCards = useMemo(
    () => [...localCards].sort((left, right) => left.title.localeCompare(right.title)),
    [localCards],
  );

  const applyUiActions = (response: CapabilityExecuteResponse) => {
    for (const action of response.result.uiActions || []) {
      if (action.type === 'toast' && action.message) {
        addToast(action.message, action.tone || 'info');
      }
      if (action.type === 'navigate' && action.path) {
        navigate(action.path);
      }
      if (action.type === 'refresh' && Array.isArray(action.targets) && action.targets.length > 0) {
        window.dispatchEvent(
          new CustomEvent('stimulir:capability-refresh', { detail: { targets: action.targets } }),
        );
      }
    }
  };

  const updateBusy = (card: RuntimeExtAppCard, busy: boolean) => {
    const key = runtimeCardKey(card);
    setBusyKeys((prev) => ({ ...prev, [key]: busy }));
  };

  const replaceFromResponse = (card: RuntimeExtAppCard, response: CapabilityExecuteResponse) => {
    const nextCards = toRuntimeExtAppCards(response, card.scope);
    setLocalCards((prev) => {
      const remaining = prev.filter((item) => runtimeCardKey(item) !== runtimeCardKey(card));
      return nextCards.length > 0 ? mergeRuntimeExtAppCards(remaining, nextCards) : remaining;
    });
  };

  const handleDismiss = async (card: RuntimeExtAppCard) => {
    updateBusy(card, true);
    try {
      const response = await capabilitiesApi.uiEvent({
        invocationId: card.invocationId,
        scope: card.scope,
        eventType: 'dismiss',
        cardId: card.cardId,
      });
      applyUiActions(response);
      setLocalCards((prev) => prev.filter((item) => runtimeCardKey(item) !== runtimeCardKey(card)));
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || 'Failed to dismiss card.', 'error');
    } finally {
      updateBusy(card, false);
    }
  };

  const handleConfirm = async (card: RuntimeExtAppCard) => {
    updateBusy(card, true);
    try {
      const response = await capabilitiesApi.confirm({
        invocationId: card.invocationId,
        scope: card.scope,
      });
      applyUiActions(response);
      replaceFromResponse(card, response);
      if (response.result.success && (!response.result.cards || response.result.cards.length === 0)) {
        addToast(response.result.data?.message || `${card.title} completed.`, 'success');
      }
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || 'Failed to confirm action.', 'error');
    } finally {
      updateBusy(card, false);
    }
  };

  const handleOpenExternal = async (card: RuntimeExtAppCard, urlValue: string) => {
    const target = String(urlValue || '').trim();
    if (!target) return;
    updateBusy(card, true);
    try {
      await capabilitiesApi.uiEvent({
        invocationId: card.invocationId,
        scope: card.scope,
        eventType: 'resume',
        cardId: card.cardId,
        payload: { action: 'open_external' },
      });
    } catch {
      // Non-blocking logging path only.
    } finally {
      updateBusy(card, false);
    }

    const currentPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    storeReturnTo(currentPath);
    const popup = window.open(target, '_blank', 'popup=yes,width=640,height=840');
    if (!popup) {
      window.location.assign(target);
      return;
    }
  };

  if (orderedCards.length === 0) return null;

  return (
    <div className={cn('border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 pt-4', className)}>
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-3">
        {orderedCards.map((card) => {
          const key = runtimeCardKey(card);
          const busy = Boolean(busyKeys[key]);
          const Icon = cardIcon(card);
          const primaryLabel = primaryActionLabel(card);
          const detail =
            card.type === 'pending_confirmation'
              ? String(card.payload?.message || '').trim()
              : card.type === 'integration_connect'
                ? `Continue the ${String(card.payload?.provider || 'integration')} connection flow.`
                : card.type === 'domain_preferences'
                  ? `Default workspace: ${String(card.payload?.defaultOpsDomain || '').trim() || 'finance'}`
                  : card.type === 'business_profile_confirm'
                    ? String(card.payload?.name || card.payload?.businessProfileName || '').trim() || 'Business profile ready.'
                    : card.type === 'plan_selection'
                      ? String(card.payload?.productId || '').trim() || 'Billing flow ready.'
                      : '';

          return (
            <div
              key={key}
              className="rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-4 shadow-[var(--chat-shadow-sm)]"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-start gap-3">
                  <div className="mt-0.5 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <Icon className="h-5 w-5" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold text-foreground">{card.title}</h3>
                      <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide', statusBadgeClass(card.status))}>
                        {card.status.replace('_', ' ')}
                      </span>
                    </div>
                    {detail ? (
                      <p className="mt-1 text-sm text-muted-foreground">{detail}</p>
                    ) : null}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void handleDismiss(card)}
                  disabled={busy}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-background text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
                  aria-label={`Dismiss ${card.title}`}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {primaryLabel ? (
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  {card.type === 'pending_confirmation' ? (
                    <button
                      type="button"
                      onClick={() => void handleConfirm(card)}
                      disabled={busy}
                      className="inline-flex items-center gap-2 rounded-xl bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                      {primaryLabel}
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void handleOpenExternal(card, String(card.payload?.authUrl || card.payload?.url || ''))}
                      disabled={busy}
                      className="inline-flex items-center gap-2 rounded-xl bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ExternalLink className="h-4 w-4" />}
                      {primaryLabel}
                    </button>
                  )}
                  {card.resumeToken ? (
                    <span className="text-xs text-muted-foreground">Resume token: {card.resumeToken}</span>
                  ) : null}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}
