import { useState, useCallback, useEffect, useRef } from 'react'
import { ChevronRight, Loader2, Plus } from 'lucide-react'
import { useLocation } from 'react-router-dom'
import { cn } from '@/lib/utils'
import { PeerTopology } from '@/components/topology/PeerTopology'
import { usePeerTopology } from '@/hooks/usePeerTopology'
import apiClient from '@/lib/api/client'
import { useBusiness } from '@/lib/business-context'
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess'
import { useToast } from '@/components/ui/toaster'
import { useAppDialog } from '@/components/ui/app-dialog'
import {
  getHybrieStatus,
  approveHybrieInstall,
  prepareHybrieDependencies,
  startHybrie,
  stopHybrie,
  hybrieRuntimeSupported,
  type HybrieRuntimeStatus,
} from '@/lib/native/hybrie-bridge'

type ComputeState = 'cloud' | 'connected' | 'disconnected' | 'installing'

const AUTO_HEAL_COOLDOWN_MS = 30_000

function resolveState(
  enabled: boolean,
  installing: boolean,
  status: HybrieRuntimeStatus | null,
): ComputeState {
  if (installing) return 'installing'
  if (!enabled) return 'cloud'
  if (status?.running && status.endpointId && status.readiness?.d2lReady) return 'connected'
  return 'disconnected'
}

export function shouldAutoHealRuntime(status: HybrieRuntimeStatus | null): boolean {
  if (!status) return false
  if (!status.supported || !status.installed || !status.desiredEnabled) return false
  if (!status.running) return true
  if (!status.readiness?.mountReady || !status.readiness?.d2lReady) return true
  if (!status.endpointId) return true
  return false
}

const dotColor: Record<ComputeState, string> = {
  cloud: 'bg-amber-400',
  connected: 'bg-emerald-500',
  disconnected: 'bg-red-400',
  installing: 'bg-zinc-400 animate-pulse',
}

const stateLabel: Record<ComputeState, string> = {
  cloud: 'Adaptive Compute',
  connected: 'Adaptive Compute · Connected',
  disconnected: 'Adaptive Compute · Disconnected',
  installing: 'Adaptive Compute · Setting up...',
}

function bytesToGiB(value: number | null | undefined): number | null {
  if (!Number.isFinite(Number(value)) || Number(value) <= 0) return null
  return Math.round((Number(value) / (1024 ** 3)) * 10) / 10
}

function describeDesktopRuntime(state: ComputeState, status: HybrieRuntimeStatus | null): string | null {
  if (state === 'cloud') {
    return 'Toggle on to enable local GPU, mount, native adapter generation, and adaptive compute.'
  }
  if (state === 'installing') {
    return 'Preparing runtime, mount, and native adapter generation.'
  }
  if (!status) return null
  if (state === 'connected') {
    return 'GPU active · Mount ready · Native adapter ready · Peer connected'
  }

  const blockers: string[] = []
  if (!status.running) blockers.push('Runtime offline')
  if (!status.readiness?.mountReady) blockers.push('Mount not ready')
  if (status.readiness?.mountReady && !status.readiness?.nativeCheckpointReady) {
    blockers.push('Native adapter checkpoint not ready')
  } else if (status.readiness?.mountReady && !status.readiness?.d2lReady) {
    blockers.push('Adapter runtime not ready')
  }
  if (status.running && !status.endpointId) blockers.push('Peer pending')
  return blockers.join(' · ') || 'Adaptive compute not ready'
}

/**
 * Compact compute indicator for the bottom-left corner of the app.
 * Shows: status dot, expand chevron, on/off toggle — all inline.
 */
export function ComputeStatusDot({
  placement = 'desktop-bottom-left',
}: {
  placement?: 'desktop-bottom-left' | 'mobile-top-center'
}) {
  const isDesktop = hybrieRuntimeSupported()
  const [enabled, setEnabled] = useState(false)
  const [status, setStatus] = useState<HybrieRuntimeStatus | null>(null)
  const [installing, setInstalling] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const lastRegistrationRef = useRef<{ endpointId: string; at: number } | null>(null)
  const lastAutoHealRef = useRef(0)
  const location = useLocation()
  const { activeProfile } = useBusiness()
  const {
    data: aiAccessData,
    getFeature,
  } = useBusinessAiAccess({
    businessProfileId: activeProfile?.id ?? null,
    enabled: Boolean(activeProfile?.id),
  })
  const { addToast } = useToast()
  const { alert, prompt, select } = useAppDialog()
  const adaptiveComputeFeature = getFeature('adaptive_compute')
  const activeBusinessProfileId = activeProfile?.id ?? null
  const adaptiveComputeAccessResolved = Boolean(
    activeProfile?.id &&
      aiAccessData?.business_profile_id &&
      String(aiAccessData.business_profile_id) === String(activeProfile.id)
  )
  const adaptiveComputeAccessible = Boolean(adaptiveComputeFeature?.accessible)
  const shouldRenderAdaptiveCompute = adaptiveComputeAccessResolved && adaptiveComputeAccessible
  // Desktop: poll when toggle is on. Web/mobile: always poll to see connected peers.
  const { peers } = usePeerTopology(shouldRenderAdaptiveCompute && (isDesktop ? enabled : true))
  const hasDesktopPeer = peers.some((p) => p.role === 'desktop' && p.status === 'online')

  const state = resolveState(enabled, installing, status)
  const desktopRuntimeSummary = describeDesktopRuntime(state, status)
  const isMobileTopCenter = placement === 'mobile-top-center'

  const syncRuntimePeer = useCallback(async (
    runtimeStatus: HybrieRuntimeStatus,
    options?: { force?: boolean },
  ) => {
    const endpointId = String(runtimeStatus.endpointId || '').trim()
    if (!runtimeStatus.supported || !runtimeStatus.desiredEnabled || !runtimeStatus.running || !endpointId) return
    const lastRegistration = lastRegistrationRef.current
    const now = Date.now()
    if (
      !options?.force &&
      lastRegistration?.endpointId === endpointId &&
      now - lastRegistration.at < 30_000
    ) {
      return
    }
    try {
      const capacityProfile = runtimeStatus.capacityProfile
      const totalMemoryGb = bytesToGiB(capacityProfile?.memory?.totalBytes) ?? 0
      const hasGpu = Boolean(capacityProfile?.gpu?.count)
      await apiClient.post('/api/v1/devices/register', {
        peer_id: endpointId,
        endpoint_id: endpointId,
        hostname:
          runtimeStatus.hostname ||
          capacityProfile?.host.hostname ||
          window.location.hostname ||
          'desktop',
        role: 'desktop',
        business_profile_id: activeProfile?.id || undefined,
        has_gpu: hasGpu,
        has_adapter_runtime: Boolean(runtimeStatus.readiness?.d2lReady),
        has_embedded_llm: false,
        total_memory_gb: totalMemoryGb,
        capabilities: capacityProfile
          ? {
              ...capacityProfile,
              adaptive_compute: {
                ...(runtimeStatus.readiness ?? {}),
                adapterRuntimeReady: Boolean(runtimeStatus.readiness?.d2lReady),
              },
            }
          : {
              adaptive_compute: {
                ...(runtimeStatus.readiness ?? {}),
                adapterRuntimeReady: Boolean(runtimeStatus.readiness?.d2lReady),
              },
            },
      })
      lastRegistrationRef.current = { endpointId, at: now }
    } catch (error) {
      console.warn('Device registration failed:', error)
    }
  }, [activeProfile?.id])

  const refreshRuntimeStatus = useCallback(async (options?: { forceRegister?: boolean }) => {
    if (!shouldRenderAdaptiveCompute) return null
    const nextStatus = await getHybrieStatus()
    setStatus(nextStatus)
    setEnabled(nextStatus.desiredEnabled)
    if (isDesktop) {
      await syncRuntimePeer(nextStatus, { force: options?.forceRegister })
    }
    return nextStatus
  }, [isDesktop, shouldRenderAdaptiveCompute, syncRuntimePeer])

  useEffect(() => {
    let cancelled = false

    const syncNow = async (forceRegister = false) => {
      if (!shouldRenderAdaptiveCompute) return
      let nextStatus = await getHybrieStatus()
      const shouldRebindTenantArtifactScope = Boolean(
        isDesktop &&
          activeBusinessProfileId &&
          nextStatus.desiredEnabled &&
          String(nextStatus.businessProfileId || '') !== String(activeBusinessProfileId)
      )
      const shouldAutoHealNow =
        isDesktop &&
        !installing &&
        (shouldRebindTenantArtifactScope || shouldAutoHealRuntime(nextStatus)) &&
        Date.now() - lastAutoHealRef.current >= AUTO_HEAL_COOLDOWN_MS

      if (shouldAutoHealNow) {
        lastAutoHealRef.current = Date.now()
        try {
          nextStatus = await startHybrie({ businessProfileId: activeBusinessProfileId })
        } catch (error) {
          console.warn('[adaptive-compute] Auto-heal failed:', error)
        }
      }
      if (cancelled) return
      setStatus(nextStatus)
      setEnabled(nextStatus.desiredEnabled)
      if (isDesktop) {
        await syncRuntimePeer(nextStatus, { force: forceRegister })
      }
    }

    if (!shouldRenderAdaptiveCompute) {
      setExpanded(false)
      return () => {
        cancelled = true
      }
    }

    void syncNow()

    if (!isDesktop) {
      return () => {
        cancelled = true
      }
    }

    const intervalId = window.setInterval(() => {
      void syncNow()
    }, 5_000)

    return () => {
      cancelled = true
      window.clearInterval(intervalId)
    }
  }, [activeBusinessProfileId, installing, isDesktop, shouldRenderAdaptiveCompute, syncRuntimePeer])

  useEffect(() => {
    if (!adaptiveComputeAccessResolved || adaptiveComputeAccessible || !isDesktop) return
    let cancelled = false

    const stopRuntimeIfFeatureDisabled = async () => {
      try {
        const current = await getHybrieStatus()
        if (cancelled) return
        setStatus(current)
        setEnabled(Boolean(current.desiredEnabled))
        if (!current.desiredEnabled && !current.running) return

        const stopped = await stopHybrie()
        if (cancelled) return
        setStatus(stopped)
        setEnabled(Boolean(stopped.desiredEnabled))
      } catch (error) {
        console.warn('Failed to stop Adaptive Compute after access was disabled:', error)
      }
    }

    void stopRuntimeIfFeatureDisabled()

    return () => {
      cancelled = true
    }
  }, [adaptiveComputeAccessResolved, adaptiveComputeAccessible, isDesktop])

  useEffect(() => {
    if (!expanded) return
    function onClickOutside(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setExpanded(false)
      }
    }
    document.addEventListener('mousedown', onClickOutside)
    return () => document.removeEventListener('mousedown', onClickOutside)
  }, [expanded])

  const requestPeerAdmission = useCallback(async () => {
    if (!shouldRenderAdaptiveCompute) {
      await alert({
        title: 'Adaptive Compute disabled',
        message: 'Adaptive Compute is disabled for this business by the platform controls.',
      })
      return
    }
    if (!activeProfile?.id) {
      await alert({
        title: 'Select a workspace first',
        message: 'Peer admission requests need an active workspace so adapter access and compute policy stay tenant-scoped.',
      })
      return
    }

    const peerIdentity = await prompt({
      title: 'Peer identity',
      message: 'Enter the HybrIE peer ID / endpoint ID for the machine you want to admit into this workspace.',
      inputLabel: 'Peer ID',
      placeholder: '12D3KooW...',
      confirmText: 'Continue',
    })
    if (!peerIdentity) return

    const normalizedPeerId = peerIdentity.trim()
    if (!normalizedPeerId) return

    if (status?.desiredEnabled && status?.running && normalizedPeerId === status.endpointId) {
      await alert({
        title: 'Current desktop already connected',
        message: 'This desktop peer auto-registers when Adaptive Compute is connected. Enter a different peer ID to admit another machine.',
      })
      return
    }

    const computeProfile = await select({
      title: 'Request peer admission',
      message: `Choose how peer ${normalizedPeerId} should participate in Adaptive Compute.`,
      inputLabel: 'Compute profile',
      confirmText: 'Continue',
      options: [
        {
          value: 'overflow_inference',
          label: 'Overflow compute',
          description: 'Use a trusted peer when local inference capacity is missing or saturated.',
        },
        {
          value: 'adapter_generation',
          label: 'Adapter generation',
          description: 'Reserve the peer for mount-backed adapter builds and heterogenous prep work.',
        },
        {
          value: 'hybrid_compute',
          label: 'Hybrid compute',
          description: 'Allow both overflow inference and adapter generation on the admitted peer.',
        },
      ],
    })
    if (!computeProfile) return

    const peerLabel = await prompt({
      title: 'Peer label',
      message: 'Choose the display label that will appear in notifications and topology review flows.',
      inputLabel: 'Peer label',
      defaultValue: normalizedPeerId,
      placeholder: 'Mac Studio in office',
      confirmText: 'Create request',
    })
    if (!peerLabel) return

    try {
      await apiClient.post('/api/v1/devices/admission-requests', {
        business_profile_id: activeProfile.id,
        peer_id: normalizedPeerId,
        peer_label: peerLabel,
        peer_role: 'desktop',
        compute_profile: computeProfile,
        deep_link_path: `${location.pathname}${location.search}${location.hash}`,
      })
      addToast('Peer admission request added to notifications.', 'success', 3000, undefined, {
        dedupeKey: `peer-admission:${activeProfile.id}:${normalizedPeerId}:${computeProfile}`,
        dedupeMs: 5000,
      })
    } catch (error) {
      console.error('Peer admission request failed:', error)
      addToast('Failed to create peer admission request.', 'error')
    }
  }, [
    activeProfile?.id,
    activeProfile?.name,
    addToast,
    alert,
    location.hash,
    location.pathname,
    location.search,
    prompt,
    select,
    shouldRenderAdaptiveCompute,
  ])

  const renderPeerAdmissionButton = useCallback((compact: boolean) => (
    <button
      type="button"
      onClick={() => {
        void requestPeerAdmission()
      }}
      className={cn(
        'inline-flex items-center gap-1 rounded-full border border-border bg-background text-muted-foreground transition-colors hover:bg-muted hover:text-foreground',
        compact ? 'h-6 px-2 text-[10px]' : 'h-7 px-2.5 text-[11px]',
      )}
      title="Request peer admission"
      aria-label="Request peer admission"
    >
      <Plus className={compact ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
      <span>Peer</span>
    </button>
  ), [requestPeerAdmission])

  const toggle = useCallback(async () => {
    console.log('[adaptive-compute] toggle clicked', { enabled, installing, isDesktop, state })
    if (!shouldRenderAdaptiveCompute) return
    try {
      if (enabled) {
        const prevEndpointId = status?.endpointId
        const s = await stopHybrie()
        setStatus(s)
        setEnabled(Boolean(s.desiredEnabled))
        if (prevEndpointId) {
          try {
            await apiClient.delete(`/api/v1/devices/${prevEndpointId}`)
          } catch {
            // Best-effort deactivation
          }
        }
        return
      }
      const current = await getHybrieStatus()
      console.log('[adaptive-compute] status:', JSON.stringify(current, null, 2))
      if (!current.supported) {
        console.warn('[adaptive-compute] Runtime not supported on this platform')
        return
      }
      let readyStatus = current
      if (!current.installed) {
        console.log('[adaptive-compute] Not installed, starting install...')
        setInstalling(true)
        const approvedStatus = current.approved ? current : await approveHybrieInstall()
        const s = approvedStatus.approved ? await prepareHybrieDependencies() : approvedStatus
        console.log('[adaptive-compute] Install/prepare result:', JSON.stringify(s, null, 2))
        setInstalling(false)
        setStatus(s)
        readyStatus = s
        if (!s.installed) return
      }
      console.log('[adaptive-compute] Starting hybrie...')
      const s = await startHybrie({ businessProfileId: activeBusinessProfileId })
      console.log('[adaptive-compute] Start result:', JSON.stringify(s, null, 2))
      setStatus(s)
      setEnabled(Boolean(s.desiredEnabled))
      if (isDesktop) {
        await syncRuntimePeer(s, { force: true })
        if (!s.endpointId) {
          void refreshRuntimeStatus({ forceRegister: true })
        }
      }
    } catch (e) {
      console.error('[adaptive-compute] Toggle failed:', e)
      setInstalling(false)
    }
  }, [activeBusinessProfileId, enabled, isDesktop, refreshRuntimeStatus, shouldRenderAdaptiveCompute, status, syncRuntimePeer])

  if (!shouldRenderAdaptiveCompute) {
    return null
  }

  return (
    <div
      className={cn(isMobileTopCenter ? 'fixed inset-x-0 z-[70] flex justify-center pointer-events-none' : 'fixed bottom-2 left-3 z-50')}
      style={isMobileTopCenter ? { top: 'calc(env(safe-area-inset-top) + 0.75rem)' } : undefined}
      ref={rootRef}
    >
      {/* Popover — opens upward */}
      {expanded && (
        isMobileTopCenter ? (
          <div
            className="pointer-events-auto fixed inset-0 z-[80] bg-black/45 backdrop-blur-sm"
            onClick={() => setExpanded(false)}
          >
            <div className="flex min-h-full items-start justify-center px-3 pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom)+1rem)] pt-[calc(env(safe-area-inset-top)+3.75rem)]">
              <div
                className="pointer-events-auto w-full max-w-sm rounded-2xl border border-border bg-card p-4 shadow-2xl animate-in slide-in-from-top-2 fade-in-0 duration-150"
                onClick={(event) => event.stopPropagation()}
              >
                <div className="mb-3 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-foreground">{stateLabel[state]}</p>
                    {!isDesktop ? (
                      <p className="mt-1 text-xs text-muted-foreground">
                        {hasDesktopPeer ? 'Desktop peer connected. Adaptive compute active.' : 'No desktop peer connected.'}
                      </p>
                    ) : desktopRuntimeSummary ? (
                      <p className="mt-1 text-xs text-muted-foreground">
                        {desktopRuntimeSummary}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 flex-col items-end gap-2">
                    {isDesktop && (
                      <button
                        type="button"
                        role="switch"
                        aria-checked={enabled}
                        aria-label="Toggle adaptive compute"
                        onClick={toggle}
                        disabled={installing}
                        className={cn(
                          'relative inline-flex h-6 w-10 shrink-0 cursor-pointer rounded-full transition-colors',
                          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                          'disabled:cursor-not-allowed disabled:opacity-50',
                          enabled ? 'bg-emerald-500' : 'bg-input',
                        )}
                      >
                        <span
                          className={cn(
                            'pointer-events-none inline-block h-[18px] w-[18px] translate-y-[3px] rounded-full bg-white shadow-sm transition-transform',
                            enabled ? 'translate-x-5' : 'translate-x-[2px]',
                          )}
                        />
                      </button>
                    )}
                    {renderPeerAdmissionButton(false)}
                  </div>
                </div>

                {status?.error ? (
                  <div className="mb-3 rounded-md bg-destructive/10 px-2 py-1.5 text-[11px] text-destructive">
                    {status.error}
                  </div>
                ) : null}

                <PeerTopology
                  peers={peers}
                  className="h-[220px] w-full rounded-xl border border-border bg-background"
                />
              </div>
            </div>
          </div>
        ) : (
          <div
            className={cn(
              'absolute z-50 rounded-xl border border-border bg-card p-3 shadow-xl animate-in fade-in-0 duration-150',
              'bottom-full left-0 mb-2 w-72 slide-in-from-bottom-2'
            )}
          >
            <div className="mb-3 flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xs font-medium">{stateLabel[state]}</p>
                {!isDesktop ? (
                  <p className="mt-1 text-[10px] text-muted-foreground">
                    {hasDesktopPeer ? 'Desktop peer connected' : 'No desktop peer'}
                  </p>
                ) : desktopRuntimeSummary ? (
                  <p className="mt-1 text-[10px] text-muted-foreground">
                    {desktopRuntimeSummary}
                  </p>
                ) : null}
              </div>

              <div className="flex shrink-0 flex-col items-end gap-1.5">
                {isDesktop && (
                  <button
                    type="button"
                    role="switch"
                    aria-checked={enabled}
                    aria-label="Toggle adaptive compute"
                    onClick={toggle}
                    disabled={installing}
                    className={cn(
                      'relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full transition-colors',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      'disabled:cursor-not-allowed disabled:opacity-50',
                      enabled ? 'bg-emerald-500' : 'bg-input',
                    )}
                  >
                    <span
                      className={cn(
                        'pointer-events-none inline-block h-4 w-4 translate-y-[2px] rounded-full bg-white shadow-sm transition-transform',
                        enabled ? 'translate-x-4' : 'translate-x-[2px]',
                      )}
                    />
                  </button>
                )}
                {renderPeerAdmissionButton(true)}
              </div>
            </div>

            {status?.error && (
              <div className="mb-2 rounded-md bg-destructive/10 px-2 py-1 text-[10px] text-destructive">
                {status.error}
              </div>
            )}

            <PeerTopology
              peers={peers}
              className="h-[180px] w-full rounded-lg border border-border bg-background"
            />
          </div>
        )
      )}

      <div className={cn('flex items-center gap-1.5 rounded-full border border-border bg-card/90 px-2 py-1 shadow-sm backdrop-blur-sm', isMobileTopCenter && 'pointer-events-auto')}>
        <span className={cn('h-2 w-2 shrink-0 rounded-full', isDesktop ? dotColor[state] : (hasDesktopPeer ? 'bg-emerald-500' : 'bg-amber-400'))} />

        {installing && <Loader2 className="h-2.5 w-2.5 animate-spin text-muted-foreground" />}

        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex h-4 w-4 items-center justify-center rounded-sm text-muted-foreground transition-colors hover:text-foreground"
          aria-label="Show compute topology"
        >
          <ChevronRight
            className={cn('h-2.5 w-2.5 transition-transform', expanded && 'rotate-90')}
          />
        </button>

        {isDesktop && (
          <button
            type="button"
            role="switch"
            aria-checked={enabled}
            aria-label="Toggle desktop compute"
            onClick={toggle}
            disabled={installing}
            className={cn(
              'relative inline-flex h-3.5 w-6 shrink-0 cursor-pointer rounded-full transition-colors',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              'disabled:cursor-not-allowed disabled:opacity-50',
              enabled ? 'bg-emerald-500' : 'bg-input',
            )}
          >
            <span
              className={cn(
                'pointer-events-none inline-block h-2.5 w-2.5 translate-y-[1px] rounded-full bg-white shadow-sm transition-transform',
                enabled ? 'translate-x-[10px]' : 'translate-x-[2px]',
              )}
            />
          </button>
        )}
      </div>
    </div>
  )
}

export const DesktopComputeToggle = ComputeStatusDot
