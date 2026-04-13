import { useState, useCallback, useEffect, useRef } from 'react'
import { ChevronRight, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { PeerTopology } from '@/components/topology/PeerTopology'
import { usePeerTopology } from '@/hooks/usePeerTopology'
import apiClient from '@/lib/api/client'
import {
  getHybrieStatus,
  approveHybrieInstall,
  startHybrie,
  stopHybrie,
  hybrieRuntimeSupported,
  type HybrieRuntimeStatus,
} from '@/lib/native/hybrie-bridge'

type ComputeState = 'cloud' | 'connected' | 'disconnected' | 'installing'

function resolveState(
  enabled: boolean,
  installing: boolean,
  status: HybrieRuntimeStatus | null,
): ComputeState {
  if (installing) return 'installing'
  if (!enabled) return 'cloud'
  if (status?.running) return 'connected'
  return 'disconnected'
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
  // Desktop: poll when toggle is on. Web/mobile: always poll to see connected peers.
  const { peers } = usePeerTopology(isDesktop ? enabled : true)
  const hasDesktopPeer = peers.some((p) => p.role === 'desktop' && p.status === 'online')

  const state = resolveState(enabled, installing, status)
  const isMobileTopCenter = placement === 'mobile-top-center'

  useEffect(() => {
    getHybrieStatus().then((s) => {
      setStatus(s)
      setEnabled(s.running)
    })
  }, [])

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

  const toggle = useCallback(async () => {
    console.log('[adaptive-compute] toggle clicked', { enabled, installing, isDesktop, state })
    try {
      if (enabled) {
        const prevEndpointId = status?.endpointId
        const s = await stopHybrie()
        setStatus(s)
        setEnabled(false)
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
      if (!current.installed) {
        console.log('[adaptive-compute] Not installed, starting install...')
        setInstalling(true)
        const s = await approveHybrieInstall()
        console.log('[adaptive-compute] Install result:', JSON.stringify(s, null, 2))
        setInstalling(false)
        setStatus(s)
        if (!s.installed) return
      }
      console.log('[adaptive-compute] Starting hybrie...')
      const s = await startHybrie()
      console.log('[adaptive-compute] Start result:', JSON.stringify(s, null, 2))
      setStatus(s)
      setEnabled(s.running)
      if (s.running && s.endpointId) {
        try {
          await apiClient.post('/api/v1/devices/register', {
            peer_id: s.endpointId,
            endpoint_id: s.endpointId,
            hostname: window.location.hostname || 'desktop',
            role: 'desktop',
            has_gpu: true,
            has_d2l_bridge: true,
            has_embedded_llm: false,
            total_memory_gb: 0,
          })
        } catch (e) {
          console.warn('Device registration failed:', e)
        }
      }
    } catch (e) {
      console.error('[adaptive-compute] Toggle failed:', e)
      setInstalling(false)
    }
  }, [enabled, status])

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
                    ) : state === 'connected' ? (
                      <p className="mt-1 text-xs text-muted-foreground">
                        GPU active, adapters ready, and peer connected.
                      </p>
                    ) : state === 'cloud' ? (
                      <p className="mt-1 text-xs text-muted-foreground">
                        Toggle on to enable local GPU and adaptive compute.
                      </p>
                    ) : null}
                  </div>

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
                ) : state === 'connected' ? (
                  <p className="mt-1 text-[10px] text-muted-foreground">
                    GPU active &middot; Adapters ready &middot; Peer connected
                  </p>
                ) : state === 'cloud' ? (
                  <p className="mt-1 text-[10px] text-muted-foreground">
                    Toggle on to enable local GPU and adaptive compute
                  </p>
                ) : null}
              </div>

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
