import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, BriefcaseBusiness, Building2, CheckCircle2, CreditCard, Link2, Loader2, Sparkles } from 'lucide-react';
import { billingApi, type BillingCustomerResponse, type BillingProduct } from '@/lib/api/billing';
import {
  capabilitiesApi,
  toRuntimeExtAppCards,
  type CapabilityExecuteResponse,
  type RuntimeExtAppCard,
} from '@/lib/api/capabilities';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useToast } from '@/components/ui/toaster';
import { getActiveProfileIntegrations, type BusinessProfile } from '@/components/profile/BusinessProfileCard';
import { useBusiness } from '@/lib/business-context';
import { hasCompletedPlanOnboarding, useAuth } from '@/lib/auth/auth-context';
import {
  getDefaultOpsWorkspace,
  getOnboardingGoal,
  hasCompletedSetupCheckpoint,
  hasCompletedFreeTierBootstrap,
  hasExplicitDefaultOpsWorkspace,
  isDraftBusinessProfile,
  type OnboardingOpsWorkspace,
  type SetupStepDescriptor,
} from '@/lib/onboarding';
import { SETUP_TUTOR_TARGET_IDS } from '@/lib/onboarding-tutor';
import { toCapabilityOpsDomain } from '@/lib/capabilities/scope';
import { cn } from '@/lib/utils';
import {
  OAUTH_EVENT_KEY,
  type OAuthEventPayload,
  isFreshOAuthEvent,
  markOAuthEventHandled,
  readLatestOAuthEvent,
  readOAuthEvent,
} from '@/lib/integrations/oauth-events';
import { storeReturnTo } from '@/lib/navigation/continuity';
import apiClient from '@/lib/api/client';

export type SetupFlowState = {
  status: 'draft' | 'ready';
  checklist: SetupStepDescriptor[];
  defaultOpsWorkspace: OnboardingOpsWorkspace;
  defaultOpsDomain: OnboardingOpsWorkspace;
  sessionId?: string;
};

function getActiveCorePlanId(customer: Record<string, unknown> | null): string | null {
  if (!customer) return null;
  const products = customer.products;
  if (!Array.isArray(products)) return null;
  const active = products
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .find((item) => {
      const status = String(item.status || '').toLowerCase();
      const isAddOn = Boolean(item.is_add_on);
      return (status === 'active' || status === 'scheduled') && !isAddOn;
    });
  if (!active) return null;
  const id = String(active.id || '').trim();
  return id || null;
}

function getRecurringPriceLabel(product: BillingProduct | null): string | null {
  if (!product) return null;
  const priceItem = (product.items || []).find((item) => {
    const amount = Number(item?.price);
    return Number.isFinite(amount) && amount > 0;
  });
  if (!priceItem) return null;
  const amount = Number(priceItem.price);
  const interval = String(priceItem.interval || '').toLowerCase();
  const cycle = interval === 'year' ? 'year' : interval === 'month' ? 'month' : interval;
  const formatted = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(amount);
  return cycle ? `${formatted} / ${cycle}` : formatted;
}

function resolveSetupProfile(profile: BusinessProfile | null, profiles: BusinessProfile[]): BusinessProfile | null {
  return profile || profiles[0] || null;
}

function StepShell({
  title,
  description,
  icon,
  status,
  optional = false,
  targetId,
  children,
}: {
  title: string;
  description: string;
  icon: React.ReactNode;
  status: 'pending' | 'in_progress' | 'complete';
  optional?: boolean;
  targetId?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className="rounded-2xl border border-border bg-card/95 p-4 shadow-sm"
      data-tutor-target-id={targetId}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <div className="mt-0.5 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
            {icon}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-foreground">{title}</h3>
              <span
                className={cn(
                  'rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                  status === 'complete'
                    ? 'bg-emerald-100 text-emerald-700'
                    : status === 'in_progress'
                      ? 'bg-amber-100 text-amber-700'
                      : 'bg-secondary text-muted-foreground',
                )}
              >
                {status === 'complete' ? 'Complete' : status === 'in_progress' ? 'In progress' : 'Pending'}
              </span>
              {optional ? (
                <span className="rounded-full bg-secondary/70 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Optional
                </span>
              ) : null}
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{description}</p>
          </div>
        </div>
      </div>
      <div className="mt-4">{children}</div>
    </div>
  );
}

export function SetupFlowCards({
  sessionId,
  onStateChange,
  onEnterWorkspace,
  onExtAppCards,
  onSuggestedPrompt,
}: {
  sessionId?: string;
  onStateChange?: (state: SetupFlowState) => void;
  onEnterWorkspace: (workspace: OnboardingOpsWorkspace) => Promise<void> | void;
  onExtAppCards?: (cards: RuntimeExtAppCard[]) => void;
  onSuggestedPrompt?: (prompt: string) => void;
}) {
  const processedEventIdsRef = useRef<Set<string>>(new Set());
  const draftCreationAttemptedRef = useRef(false);
  const seededProfileCardKeyRef = useRef('');
  const { user, updateUserMetadata, completePlanOnboarding } = useAuth();
  const { activeProfile, profiles, loading: businessLoading, refreshProfiles, setActiveProfile } = useBusiness();
  const { addToast } = useToast();
  const { confirm } = useAppDialog();

  const profile = resolveSetupProfile(activeProfile, profiles);
  const [loadingProfileCard, setLoadingProfileCard] = useState(false);
  const [loadingBilling, setLoadingBilling] = useState(false);
  const [products, setProducts] = useState<BillingProduct[]>([]);
  const [customerSnapshot, setCustomerSnapshot] = useState<BillingCustomerResponse | null>(null);
  const [actingPlanId, setActingPlanId] = useState<string | null>(null);
  const [defaultDomain, setDefaultDomain] = useState<OnboardingOpsWorkspace>(() => getDefaultOpsWorkspace(user));
  const [savingDomain, setSavingDomain] = useState(false);
  const [enteringWorkspace, setEnteringWorkspace] = useState(false);
  const [connectingProvider, setConnectingProvider] = useState<'attio' | 'stripe' | null>(null);
  const [savingGoal, setSavingGoal] = useState(false);
  const [goal, setGoal] = useState<string>(() => getOnboardingGoal(user) || '');
  const [firstTaskCardLoaded, setFirstTaskCardLoaded] = useState(false);
  const [subscriptionCardLoaded, setSubscriptionCardLoaded] = useState(false);

  const profileIsDraft = profile ? isDraftBusinessProfile(profile) : true;
  const profileConfirmed = Boolean(profile && !profileIsDraft);
  const planSelected = Boolean(user && (hasCompletedPlanOnboarding(user) || hasCompletedFreeTierBootstrap(user) || !user.signup_requested_at));
  const onboardingGoal = goal || getOnboardingGoal(user) || '';
  const goalSelected = Boolean(onboardingGoal);
  const explicitDefaultDomain = hasExplicitDefaultOpsWorkspace(user);
  const activeCorePlanId = useMemo(
    () => getActiveCorePlanId(customerSnapshot?.customer || null),
    [customerSnapshot?.customer],
  );
  const providerConnections = useMemo(() => {
    if (!profile) return [];
    return getActiveProfileIntegrations(profile).filter(
      (row) => row.provider === 'attio' || row.provider === 'stripe',
    );
  }, [profile]);
  const profileDraftName = String(profile?.name || user?.signup_business_name || '').trim();
  const profileDraftIndustry = String(profile?.industry || user?.signup_industry || '').trim();
  const setupReady = profileConfirmed && planSelected && goalSelected && explicitDefaultDomain;
  const setupCapabilityScope = useMemo(
    () => ({
      businessProfileId: profile?.id || undefined,
      opsWorkspace: toCapabilityOpsDomain(defaultDomain),
      opsDomain: toCapabilityOpsDomain(defaultDomain),
      sessionId,
      mode: 'chat' as const,
      modeContext: 'setup' as const,
    }),
    [defaultDomain, profile?.id, sessionId],
  );

  const emitExtAppCards = useCallback((response: CapabilityExecuteResponse | null | undefined) => {
    if (!onExtAppCards || !response) return;
    const cards = toRuntimeExtAppCards(response, setupCapabilityScope);
    if (cards.length > 0) {
      onExtAppCards(cards);
    }
  }, [onExtAppCards, setupCapabilityScope]);

  useEffect(() => {
    setDefaultDomain(getDefaultOpsWorkspace(user));
  }, [user]);

  useEffect(() => {
    setGoal(getOnboardingGoal(user) || '');
  }, [user]);

  useEffect(() => {
    if (!user || hasCompletedFreeTierBootstrap(user)) return;
    void updateUserMetadata({
      signup_plan_selected_at: new Date().toISOString(),
      signup_plan_selected_id: 'free',
      stimulir_subscription_tier: 'free',
    }).catch((error) => {
      console.error('Failed to mark free tier bootstrap:', error);
    });
  }, [updateUserMetadata, user]);

  useEffect(() => {
    if (!user || user.signup_status !== 'approved') return;
    if (businessLoading || profile || draftCreationAttemptedRef.current) return;
    draftCreationAttemptedRef.current = true;

    void (async () => {
      try {
        const response = await capabilitiesApi.execute({
          key: 'create_business_profile',
          scope: {
            ...setupCapabilityScope,
            businessProfileId: undefined,
          },
          args: {
            name: user.signup_business_name || user.user_metadata?.full_name || 'My Business',
            industry: user.signup_industry || undefined,
            metadata: {
              setup_draft: true,
              onboarding_status: 'draft',
              setup_source: 'chat_first_onboarding',
            },
          },
          confirmed: true,
        });
        emitExtAppCards(response);
        const created = response.result.data?.businessProfile as BusinessProfile | undefined;
        if (!created) {
          throw new Error(response.result.error || 'Capability gateway did not return a business profile');
        }
        setActiveProfile(created);
        await refreshProfiles();
        addToast('Draft business profile created for setup.', 'success', 1800);
      } catch (error: any) {
        console.error('Failed to create draft business profile:', error);
        addToast(error?.response?.data?.detail || 'Failed to create your draft business profile.', 'error');
      }
    })();
  }, [addToast, businessLoading, emitExtAppCards, profile, refreshProfiles, setActiveProfile, setupCapabilityScope, user]);

  useEffect(() => {
    if (!onExtAppCards) return;
    if (profileConfirmed) {
      setLoadingProfileCard(false);
      return;
    }

    const profileId = String(profile?.id || '').trim();
    if (!profileId) {
      setLoadingProfileCard(false);
      return;
    }

    const seedKey = `${sessionId || 'setup'}:${profileId}`;
    if (seededProfileCardKeyRef.current === seedKey) return;
    seededProfileCardKeyRef.current = seedKey;

    let cancelled = false;
    setLoadingProfileCard(true);

    void capabilitiesApi.execute({
      key: 'get_business_profile_confirmation_card',
      scope: {
        ...setupCapabilityScope,
        businessProfileId: profileId,
      },
      args: {
        profileId,
      },
      confirmed: true,
    }).then((response) => {
      if (cancelled) return;
      emitExtAppCards(response);
    }).catch((error) => {
      if (cancelled) return;
      seededProfileCardKeyRef.current = '';
      console.error('Failed to seed setup business profile confirmation card:', error);
    }).finally(() => {
      if (!cancelled) setLoadingProfileCard(false);
    });

    return () => {
      cancelled = true;
    };
  }, [emitExtAppCards, onExtAppCards, profile?.id, profileConfirmed, sessionId, setupCapabilityScope]);

  useEffect(() => {
    let mounted = true;
    const businessProfileId = profile?.id || '';
    if (!businessProfileId) {
      setProducts([]);
      setCustomerSnapshot(null);
      return;
    }

    void (async () => {
      try {
        setLoadingBilling(true);
        const params = { business_profile_id: businessProfileId };
        const [nextProducts, nextCustomer] = await Promise.all([
          billingApi.listProducts(params),
          billingApi.getCustomer(params),
        ]);
        if (!mounted) return;
        setProducts(nextProducts);
        setCustomerSnapshot(nextCustomer);
      } catch (error) {
        if (!mounted) return;
        console.error('Failed to load setup billing data:', error);
        setProducts([]);
        setCustomerSnapshot(null);
      } finally {
        if (mounted) setLoadingBilling(false);
      }
    })();

    return () => {
      mounted = false;
    };
  }, [profile?.id]);

  useEffect(() => {
    if (!user || hasCompletedPlanOnboarding(user)) return;
    if (!activeCorePlanId) return;
    void completePlanOnboarding(activeCorePlanId).catch((error) => {
      console.error('Failed to finalize plan onboarding from setup flow:', error);
    });
  }, [activeCorePlanId, completePlanOnboarding, user]);

  useEffect(() => {
    if (!profile?.id) return;

    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {
      if (!payload || !isFreshOAuthEvent(payload)) return;
      if (payload.event_id && processedEventIdsRef.current.has(payload.event_id)) return;
      if (String(payload.source || '').trim() !== 'finance_oauth') return;
      if (String(payload.business_profile_id || '').trim() && String(payload.business_profile_id) !== profile.id) return;
      processedEventIdsRef.current.add(payload.event_id);
      if (payload.event_id) markOAuthEventHandled(payload.event_id);

      setConnectingProvider(null);
      if (payload.type === 'OAUTH_SUCCESS') {
        await refreshProfiles();
        addToast('Integration connected. Setup status refreshed.', 'success', 1800);
        return;
      }
      if (payload.type === 'OAUTH_ERROR') {
        addToast(String(payload.error || 'OAuth failed'), 'error');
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
      if (type !== 'OAUTH_SUCCESS' && type !== 'OAUTH_ERROR') return;
      void processOAuthEvent({
        type,
        event_id: String(data.event_id || `setup-${Date.now()}`),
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
  }, [addToast, profile?.id, refreshProfiles]);

  const freeProduct = useMemo(
    () => products.find((product) => String(product.id || '').toLowerCase() === 'free') || null,
    [products],
  );
  const proMonthlyProduct = useMemo(
    () => products.find((product) => String(product.id || '').toLowerCase() === 'pro') || null,
    [products],
  );
  const proAnnualProduct = useMemo(
    () => products.find((product) => String(product.id || '').toLowerCase() === 'pro-annual') || null,
    [products],
  );

  const checklist = useMemo<SetupStepDescriptor[]>(() => {
    return [
      {
        type: 'business_profile_confirm',
        status: profileConfirmed ? 'complete' : profile ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:business_profile_confirm`,
        payload: {
          businessProfileId: profile?.id || null,
          name: profileDraftName,
          industry: profileDraftIndustry,
        },
        requiresConfirmation: true,
      },
      {
        type: 'free_tier_active',
        status: planSelected ? 'complete' : loadingBilling ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:free_tier_active`,
        payload: { activePlanId: activeCorePlanId || 'free' },
        requiresConfirmation: false,
      },
      {
        type: 'onboarding_goal_select',
        status: goalSelected ? 'complete' : savingGoal ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:onboarding_goal_select`,
        payload: { onboardingGoal },
        requiresConfirmation: true,
      },
      {
        type: 'integration_connect',
        status: providerConnections.length > 0 ? 'complete' : connectingProvider ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:integration_connect`,
        payload: {
          providers: providerConnections.map((item) => item.provider),
        },
        requiresConfirmation: false,
      },
      {
        type: 'domain_preferences',
        status: explicitDefaultDomain ? 'complete' : savingDomain ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:domain_preferences`,
        payload: {
          defaultOpsWorkspace: defaultDomain,
          defaultOpsDomain: defaultDomain,
        },
        requiresConfirmation: true,
      },
      {
        type: 'first_task_launcher',
        status: goalSelected && providerConnections.length > 0 ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:first_task_launcher`,
        payload: { onboardingGoal },
        requiresConfirmation: false,
      },
      {
        type: 'enter_workspace',
        status: hasCompletedSetupCheckpoint(user) ? 'complete' : setupReady ? 'in_progress' : 'pending',
        resumeToken: `${sessionId || 'setup'}:enter_workspace`,
        payload: {
          sessionId,
          defaultOpsWorkspace: defaultDomain,
          defaultOpsDomain: defaultDomain,
        },
        requiresConfirmation: true,
      },
    ];
  }, [
    activeCorePlanId,
    connectingProvider,
    defaultDomain,
    explicitDefaultDomain,
    goalSelected,
    loadingBilling,
    planSelected,
    profile,
    profileConfirmed,
    profileDraftIndustry,
    profileDraftName,
    providerConnections,
    savingGoal,
    savingDomain,
    sessionId,
    setupReady,
    user,
  ]);

  useEffect(() => {
    onStateChange?.({
      status: setupReady ? 'ready' : 'draft',
      checklist,
      defaultOpsWorkspace: defaultDomain,
      defaultOpsDomain: defaultDomain,
      sessionId,
    });
  }, [checklist, defaultDomain, onStateChange, sessionId, setupReady]);

  const saveDomainPreference = useCallback(async () => {
    setSavingDomain(true);
    try {
      const response = await capabilitiesApi.execute({
        key: 'set_default_ops_workspace',
        scope: setupCapabilityScope,
        args: { defaultOpsWorkspace: defaultDomain, defaultOpsDomain: defaultDomain },
        confirmed: true,
      });
      emitExtAppCards(response);
      await updateUserMetadata({
        default_ops_workspace: defaultDomain,
        stimulir_default_ops_workspace: defaultDomain,
        default_ops_domain: defaultDomain,
        stimulir_default_ops_domain: defaultDomain,
        stimulir_onboarding_stage: 'default_workspace_selected',
      });
      try {
        localStorage.setItem('stimulir_last_ops_workspace', defaultDomain);
        localStorage.setItem('stimulir_last_ops_domain', defaultDomain);
      } catch {
        // ignore
      }
      addToast('Default workspace saved.', 'success', 1500);
    } catch (error: any) {
      addToast(error?.message || 'Failed to save default workspace.', 'error');
    } finally {
      setSavingDomain(false);
    }
  }, [addToast, defaultDomain, emitExtAppCards, setupCapabilityScope, updateUserMetadata]);

  const saveGoalPreference = useCallback(async (nextGoal: string) => {
    setGoal(nextGoal);
    setSavingGoal(true);
    try {
      const response = await capabilitiesApi.execute({
        key: 'set_onboarding_goal',
        scope: setupCapabilityScope,
        args: { goal: nextGoal },
        confirmed: true,
      });
      emitExtAppCards(response);
      await updateUserMetadata({
        onboarding_goal: nextGoal,
        stimulir_onboarding_goal: nextGoal,
        stimulir_onboarding_stage: 'goal_selected',
      });
      addToast('Onboarding goal saved.', 'success', 1200);
    } catch (error: any) {
      addToast(error?.message || 'Failed to save onboarding goal.', 'error');
    } finally {
      setSavingGoal(false);
    }
  }, [addToast, emitExtAppCards, setupCapabilityScope, updateUserMetadata]);

  useEffect(() => {
    if (!goalSelected || providerConnections.length === 0 || firstTaskCardLoaded) return;
    void capabilitiesApi.execute({
      key: 'get_first_task_launcher',
      scope: setupCapabilityScope,
      args: { goal: onboardingGoal },
      confirmed: true,
    }).then((response) => {
      emitExtAppCards(response);
      setFirstTaskCardLoaded(true);
    }).catch(() => undefined);
  }, [emitExtAppCards, firstTaskCardLoaded, goalSelected, onboardingGoal, providerConnections.length, setupCapabilityScope]);

  useEffect(() => {
    if (subscriptionCardLoaded || !user || !hasCompletedFreeTierBootstrap(user)) return;
    void capabilitiesApi.execute({
      key: 'get_subscription_nudge',
      scope: setupCapabilityScope,
      args: { tier: 'free', usageRemaining: 100, limitReached: false, trigger: 'onboarding' },
      confirmed: true,
    }).then((response) => {
      emitExtAppCards(response);
      setSubscriptionCardLoaded(true);
    }).catch(() => undefined);
  }, [emitExtAppCards, setupCapabilityScope, subscriptionCardLoaded, user]);

  const startFinanceOAuth = useCallback(
    async (providerKey: 'attio' | 'stripe') => {
      if (!profile?.id) {
        addToast('Confirm your business profile before connecting integrations.', 'warning');
        return;
      }
      setConnectingProvider(providerKey);
      try {
        const currentPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
        storeReturnTo(currentPath);
        const callbackParams = new URLSearchParams({
          source: 'finance_oauth',
          business_profile_id: profile.id,
          return_to: currentPath,
        });
        const redirectUri = `${window.location.origin}/integrations/callback?${callbackParams.toString()}`;
        const response = await capabilitiesApi.execute({
          key: 'connect_integration',
          scope: setupCapabilityScope,
          args: {
            provider: providerKey,
            redirectUri,
          },
          confirmed: true,
        });
        emitExtAppCards(response);
        const authUrl = String(response.result.data?.authUrl || '').trim();
        if (!authUrl) {
          throw new Error('No auth URL returned');
        }
        const popup = window.open(authUrl, '_blank', 'popup=yes,width=640,height=840');
        if (!popup) {
          window.location.assign(authUrl);
          return;
        }
        addToast(`Continue ${providerKey === 'attio' ? 'Attio' : 'Stripe'} OAuth in the new window.`, 'info');
      } catch (error: any) {
        console.error(`Failed to start ${providerKey} OAuth:`, error);
        addToast(error?.response?.data?.detail || error?.message || 'Failed to start integration OAuth.', 'error');
        setConnectingProvider(null);
      }
    },
    [addToast, emitExtAppCards, profile?.id, setupCapabilityScope],
  );

  const selectFreePlan = useCallback(async () => {
    if (!profile?.id || !freeProduct) return;
    setActingPlanId('free');
    try {
      const response = await capabilitiesApi.execute({
        key: 'select_plan',
        scope: setupCapabilityScope,
        args: {
          productId: freeProduct.id,
          checkout: false,
        },
        confirmed: true,
      });
      emitExtAppCards(response);
      await completePlanOnboarding(freeProduct.id);
      await refreshProfiles();
      addToast('Free plan selected.', 'success');
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || 'Failed to select free plan.', 'error');
    } finally {
      setActingPlanId(null);
    }
  }, [addToast, completePlanOnboarding, emitExtAppCards, freeProduct, profile?.id, refreshProfiles, setupCapabilityScope]);

  const selectPaidPlan = useCallback(
    async (product: BillingProduct | null) => {
      if (!profile?.id || !product) return;
      setActingPlanId(product.id);
      try {
        const successUrl = `${window.location.origin}/setup/chat?source=checkout`;
        const checkoutResult = await capabilitiesApi.execute({
          key: 'select_plan',
          scope: setupCapabilityScope,
          args: {
            productId: product.id,
            checkout: true,
            successUrl,
          },
          confirmed: true,
        });
        emitExtAppCards(checkoutResult);
        const checkoutUrl = String(checkoutResult.result.data?.url || '').trim();
        if (checkoutUrl) {
          window.location.assign(checkoutUrl);
          return;
        }
        const approved = await confirm({
          title: 'Start paid plan',
          message: `Confirm ${product.name} for this business profile.`,
          confirmText: 'Confirm',
        });
        if (!approved) return;
        const response = await capabilitiesApi.execute({
          key: 'select_plan',
          scope: setupCapabilityScope,
          args: {
            productId: product.id,
            checkout: false,
          },
          confirmed: true,
        });
        emitExtAppCards(response);
        await completePlanOnboarding(product.id);
        addToast(`${product.name} selected.`, 'success');
      } catch (error: any) {
        addToast(error?.response?.data?.detail || error?.message || 'Failed to start paid plan.', 'error');
      } finally {
        setActingPlanId(null);
      }
    },
    [addToast, completePlanOnboarding, confirm, emitExtAppCards, profile?.id, setupCapabilityScope],
  );

  const enterWorkspace = useCallback(async () => {
    if (!setupReady) return;
    setEnteringWorkspace(true);
    try {
      await updateUserMetadata({
        default_ops_workspace: defaultDomain,
        stimulir_default_ops_workspace: defaultDomain,
        default_ops_domain: defaultDomain,
        stimulir_default_ops_domain: defaultDomain,
        stimulir_setup_completed_at: new Date().toISOString(),
        setup_workspace_entered_at: new Date().toISOString(),
        stimulir_setup_version: 'chat-first-v1',
        stimulir_onboarding_stage: 'ready',
      });
      if (profile?.id) {
        try {
          await apiClient.post(`/api/v1/business-profiles/${profile.id}/onboarding-complete`, {
            source: 'chat_first_onboarding',
            default_ops_workspace: defaultDomain,
            default_ops_domain: defaultDomain,
          });
        } catch (error) {
          console.warn('Failed to record onboarding completion:', error);
        }
      }
      await onEnterWorkspace(defaultDomain);
    } catch (error: any) {
      addToast(error?.message || 'Failed to enter workspace.', 'error');
    } finally {
      setEnteringWorkspace(false);
    }
  }, [addToast, defaultDomain, onEnterWorkspace, profile?.id, setupReady, updateUserMetadata]);

  return (
    <div className="mx-auto w-full max-w-3xl px-6 pb-3 pt-4">
      <div className="rounded-[28px] border border-border/80 bg-background/80 p-4 shadow-[0_24px_80px_-48px_rgba(0,0,0,0.35)] backdrop-blur">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.28em] text-primary/80">Setup Flow</p>
            <h2 className="mt-1 text-lg font-semibold text-foreground">Finish your workspace in chat</h2>
          </div>
          <div className="rounded-full bg-secondary px-3 py-1 text-xs font-medium text-muted-foreground">
            {checklist.filter((item) => item.status === 'complete').length}/{checklist.length} tracked steps
          </div>
        </div>

        <div className="space-y-3">
          <StepShell
            title="Confirm business profile"
            description="We created a draft business profile from your signup details. Confirm it before entering the workspace."
            icon={<Building2 className="h-5 w-5" />}
            status={profileConfirmed ? 'complete' : profile ? 'in_progress' : 'pending'}
            targetId={SETUP_TUTOR_TARGET_IDS.businessProfileSection}
          >
            <div className="rounded-2xl border border-border bg-card/70 p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <span className="text-xs font-medium text-muted-foreground">Business name</span>
                  <div
                    className="min-h-11 rounded-xl border border-border bg-background px-3 py-3 text-sm text-foreground"
                    data-tutor-target-id={SETUP_TUTOR_TARGET_IDS.businessProfileNameInput}
                  >
                    {profileDraftName || 'Waiting for draft details'}
                  </div>
                </div>
                <div className="space-y-1">
                  <span className="text-xs font-medium text-muted-foreground">Industry</span>
                  <div
                    className="min-h-11 rounded-xl border border-border bg-background px-3 py-3 text-sm text-foreground"
                    data-tutor-target-id={SETUP_TUTOR_TARGET_IDS.businessProfileIndustryInput}
                  >
                    {profileDraftIndustry || 'Add this in the confirmation mini-app'}
                  </div>
                </div>
              </div>
              <div className="mt-3 flex items-center justify-between gap-3">
                <p className="text-xs text-muted-foreground">
                  {profileConfirmed
                    ? 'This profile is ready for setup.'
                    : loadingProfileCard
                      ? 'Opening the confirmation mini-app in the chat flow below.'
                      : 'Review and save this draft in the confirmation mini-app below.'}
                </p>
                {loadingProfileCard ? (
                  <div className="inline-flex items-center gap-2 rounded-full bg-secondary px-3 py-1 text-xs font-semibold text-muted-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>Loading</span>
                  </div>
                ) : null}
              </div>
            </div>
          </StepShell>

          <StepShell
            title="Start on the free tier"
            description="Your workspace starts on Free so you can get to value immediately. Upgrade later when you need more automation or usage."
            icon={<CreditCard className="h-5 w-5" />}
            status={planSelected ? 'complete' : loadingBilling ? 'in_progress' : 'pending'}
            targetId={SETUP_TUTOR_TARGET_IDS.freeTierSection}
          >
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-foreground">Free tier active</p>
                  <p className="mt-1 text-xs text-muted-foreground">Use the product now. Subscription nudges will appear only when you hit usage pressure or want more power.</p>
                </div>
                <div className="inline-flex rounded-full bg-emerald-100 px-2 py-1 text-[10px] font-semibold uppercase tracking-wide text-emerald-700">
                  {planSelected ? 'Active' : 'Provisioning'}
                </div>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {proMonthlyProduct ? (
                  <button type="button" onClick={() => void selectPaidPlan(proMonthlyProduct)} className="rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold text-foreground hover:bg-secondary/40">
                    Upgrade to {proMonthlyProduct.name || 'Pro'}
                  </button>
                ) : null}
                {!planSelected && freeProduct ? (
                  <button type="button" onClick={() => void selectFreePlan()} className="rounded-xl bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground">
                    Confirm free tier
                  </button>
                ) : null}
              </div>
            </div>
          </StepShell>

          <StepShell
            title="What are you here to do?"
            description="Pick the main job for this workspace so the agent can route you to the fastest first result."
            icon={<Sparkles className="h-5 w-5" />}
            status={goalSelected ? 'complete' : savingGoal ? 'in_progress' : 'pending'}
            targetId={SETUP_TUTOR_TARGET_IDS.onboardingGoalSection}
          >
            <div className="flex flex-wrap gap-2">
              {[
                {
                  key: 'chase_invoices',
                  label: 'Chase invoices / AP',
                  tutorTargetId: SETUP_TUTOR_TARGET_IDS.onboardingGoalChaseInvoices,
                },
                {
                  key: 'reconcile_books',
                  label: 'Reconcile / bookkeeping',
                  tutorTargetId: SETUP_TUTOR_TARGET_IDS.onboardingGoalReconcileBooks,
                },
                {
                  key: 'reporting_insights',
                  label: 'Reporting & insights',
                  tutorTargetId: SETUP_TUTOR_TARGET_IDS.onboardingGoalReportingInsights,
                },
              ].map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => void saveGoalPreference(item.key)}
                  disabled={savingGoal}
                  data-tutor-target-id={item.tutorTargetId}
                  className={cn(
                    'rounded-xl border px-4 py-2 text-sm font-medium transition-colors',
                    onboardingGoal === item.key
                      ? 'border-primary bg-primary/10 text-primary'
                      : 'border-border bg-card text-muted-foreground hover:bg-secondary/40 hover:text-foreground'
                  )}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </StepShell>

          <StepShell
            title="Connect integrations"
            description="Optional for setup completion. Connect a provider now or keep it pending and finish later."
            icon={<Link2 className="h-5 w-5" />}
            status={providerConnections.length > 0 ? 'complete' : connectingProvider ? 'in_progress' : 'pending'}
            optional
            targetId={SETUP_TUTOR_TARGET_IDS.integrationsSection}
          >
            <div className="grid gap-3 md:grid-cols-2">
              {[
                {
                  key: 'attio' as const,
                  title: 'Attio',
                  blurb: 'Sync business CRM context into the finance workspace.',
                  tutorTargetId: SETUP_TUTOR_TARGET_IDS.integrationsAttio,
                },
                {
                  key: 'stripe' as const,
                  title: 'Stripe',
                  blurb: 'Connect revenue data and customer payment activity.',
                  tutorTargetId: SETUP_TUTOR_TARGET_IDS.integrationsStripe,
                },
              ].map((providerOption) => {
                const connected = providerConnections.some((item) => item.provider === providerOption.key);
                return (
                  <button
                    key={providerOption.key}
                    type="button"
                    onClick={() => void startFinanceOAuth(providerOption.key)}
                    disabled={!profile?.id || Boolean(connectingProvider)}
                    data-tutor-target-id={providerOption.tutorTargetId}
                    className="rounded-2xl border border-border bg-card p-4 text-left transition-colors hover:border-primary/35 hover:bg-secondary/30 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div>
                        <p className="text-sm font-semibold text-foreground">{providerOption.title}</p>
                        <p className="mt-1 text-xs text-muted-foreground">{providerOption.blurb}</p>
                      </div>
                      {connectingProvider === providerOption.key ? (
                        <Loader2 className="h-4 w-4 animate-spin text-primary" />
                      ) : connected ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      ) : null}
                    </div>
                  </button>
                );
              })}
            </div>
          </StepShell>

          <StepShell
            title="Choose your default workspace"
            description="This becomes the default Chat Agent workspace after setup. You can still switch workspaces later."
            icon={<BriefcaseBusiness className="h-5 w-5" />}
            status={explicitDefaultDomain ? 'complete' : savingDomain ? 'in_progress' : 'pending'}
            targetId={SETUP_TUTOR_TARGET_IDS.defaultWorkspaceSection}
          >
            <div className="flex flex-wrap gap-2">
              {([
                { domain: 'finance', tutorTargetId: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceFinance },
                { domain: 'engineering', tutorTargetId: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceEngineering },
                { domain: 'growth', tutorTargetId: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceGrowth },
              ] as const).map(({ domain, tutorTargetId }) => (
                <button
                  key={domain}
                  type="button"
                  onClick={() => setDefaultDomain(domain)}
                  data-tutor-target-id={tutorTargetId}
                  className={cn(
                    'rounded-xl border px-4 py-2 text-sm font-medium transition-colors',
                    defaultDomain === domain
                      ? 'border-primary bg-primary/10 text-primary'
                      : 'border-border bg-card text-muted-foreground hover:bg-secondary/40 hover:text-foreground',
                  )}
                >
                  {domain === 'finance' ? 'Finance' : domain === 'engineering' ? 'Engineering' : 'Growth'}
                </button>
              ))}
            </div>
            <div className="mt-3 flex items-center justify-between gap-3">
              <p className="text-xs text-muted-foreground">The primary route will open Chat Agent for this workspace.</p>
              <button
                type="button"
                onClick={() => void saveDomainPreference()}
                disabled={savingDomain}
                data-tutor-target-id={SETUP_TUTOR_TARGET_IDS.defaultWorkspaceSaveButton}
                className="inline-flex h-10 items-center gap-2 rounded-xl border border-border bg-card px-4 text-sm font-semibold text-foreground transition-colors hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {savingDomain ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4 text-primary" />}
                <span>Save default</span>
              </button>
            </div>
          </StepShell>

          <StepShell
            title="Enter workspace"
            description="Finish setup and promote this chat into your default workspace."
            icon={<ArrowRight className="h-5 w-5" />}
            status={hasCompletedSetupCheckpoint(user) ? 'complete' : setupReady ? 'in_progress' : 'pending'}
            targetId={SETUP_TUTOR_TARGET_IDS.enterWorkspaceSection}
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs text-muted-foreground">
                {setupReady
                  ? 'Required setup steps are complete. This chat will continue in your workspace.'
                  : 'Confirm the business profile, choose a plan, and save a default workspace first.'}
              </p>
              <button
                type="button"
                onClick={() => void enterWorkspace()}
                disabled={!setupReady || enteringWorkspace}
                data-tutor-target-id={SETUP_TUTOR_TARGET_IDS.enterWorkspaceButton}
                className="inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-primary-foreground transition-colors hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {enteringWorkspace ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />}
                <span>Enter workspace</span>
              </button>
            </div>
          </StepShell>

          <StepShell
            title="Choose your first task"
            description="Pick the first task you want Stimulir to run in under two minutes."
            icon={<Sparkles className="h-5 w-5" />}
            status={goalSelected && providerConnections.length > 0 ? 'in_progress' : 'pending'}
            optional
          >
            <div className="grid gap-2 md:grid-cols-3">
              {[
                { label: 'Show unpaid invoices', prompt: 'Show me unpaid invoices for this workspace' },
                { label: 'Draft a chase email', prompt: 'Draft a message to chase my latest unpaid invoice' },
                { label: 'Summarize cash position', prompt: 'Summarize my current cash position' },
              ].map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => onSuggestedPrompt?.(item.prompt)}
                  disabled={!onSuggestedPrompt}
                  className="rounded-2xl border border-border bg-card p-4 text-left transition-colors hover:border-primary/35 hover:bg-secondary/30 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <p className="text-sm font-semibold text-foreground">{item.label}</p>
                  <p className="mt-1 text-xs text-muted-foreground">Run this with one click</p>
                </button>
              ))}
            </div>
          </StepShell>
        </div>
      </div>
    </div>
  );
}
