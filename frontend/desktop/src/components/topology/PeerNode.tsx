import { useCallback, useEffect, useRef, useState } from 'react'
import { Handle, Position } from '@xyflow/react'
import { Check, Cloud, Copy, Monitor, Smartphone } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { HybriePeer, ConnectionStatus, PeerRole } from './types'

const roleIcon: Record<PeerRole, typeof Cloud> = {
  cloud: Cloud,
  desktop: Monitor,
  mobile: Smartphone,
}

const statusColor: Record<ConnectionStatus, string> = {
  online: 'bg-emerald-500',
  connecting: 'bg-amber-400 animate-pulse',
  offline: 'bg-zinc-400 dark:bg-zinc-600',
}

function CapabilityBadge({ label, active }: { label: string; active: boolean }) {
  return (
    <span
      className={cn(
        'inline-block rounded-full px-1.5 py-0.5 text-[10px] font-medium leading-none',
        active
          ? 'bg-primary/10 text-primary dark:bg-primary/20'
          : 'bg-muted text-muted-foreground/50',
      )}
    >
      {label}
    </span>
  )
}

function MemoryBar({ used, total }: { used: number; total: number }) {
  if (total <= 0) return null
  const free = Math.max(total - used, 0)
  const pct = Math.min(100, Math.round((free / total) * 100))
  return (
    <div className="flex items-center gap-1.5">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary transition-all"
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="text-[10px] text-muted-foreground">{free.toFixed(0)}G free</span>
    </div>
  )
}

export function PeerNode({ data }: { data: HybriePeer }) {
  const [copyState, setCopyState] = useState<'idle' | 'done' | 'error'>('idle')
  const copyResetTimerRef = useRef<number | null>(null)
  const Icon = roleIcon[data.role]
  const caps = data.capabilities

  useEffect(() => {
    return () => {
      if (copyResetTimerRef.current != null) {
        window.clearTimeout(copyResetTimerRef.current)
      }
    }
  }, [])

  const scheduleCopyReset = useCallback(() => {
    if (copyResetTimerRef.current != null) {
      window.clearTimeout(copyResetTimerRef.current)
    }
    copyResetTimerRef.current = window.setTimeout(() => {
      setCopyState('idle')
      copyResetTimerRef.current = null
    }, 1500)
  }, [])

  const copyPeerId = useCallback(async () => {
    try {
      if (typeof window !== 'undefined' && window.electron?.writeClipboardText) {
        await window.electron.writeClipboardText(data.peerId)
      } else if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(data.peerId)
      } else {
        throw new Error('Clipboard API unavailable')
      }
      setCopyState('done')
    } catch (_error) {
      setCopyState('error')
    } finally {
      scheduleCopyReset()
    }
  }, [data.peerId, scheduleCopyReset])

  const copyButtonLabel = copyState === 'done' ? 'Copied' : copyState === 'error' ? 'Copy failed' : 'Copy ID'

  return (
    <div className="w-[200px] rounded-xl border border-border bg-card p-3 shadow-sm">
      <Handle type="target" position={Position.Top} className="!bg-primary !w-2 !h-2" />

      <div className="flex items-center gap-2">
        <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className="truncate text-sm font-medium">{data.hostname}</span>
        <span className={cn('ml-auto h-2 w-2 shrink-0 rounded-full', statusColor[data.status])} />
      </div>

      <div className="mt-2 flex flex-wrap gap-1">
        <CapabilityBadge label="GPU" active={caps.hasGpu} />
        <CapabilityBadge label="Adapters" active={caps.hasAdapterRuntime || Boolean(caps.hasD2lBridge)} />
        <CapabilityBadge label="LLM" active={caps.hasEmbeddedLlm} />
        <CapabilityBadge label="Cond" active={caps.hasConditioning} />
        {data.role === 'cloud' && caps.accessChannel && (
          <CapabilityBadge label={caps.accessChannel === 'web' ? 'Web' : 'Mobile'} active />
        )}
      </div>

      {data.role === 'desktop' && caps.totalMemoryGb > 0 && (
        <div className="mt-2">
          <MemoryBar used={caps.totalMemoryGb - caps.availableMemoryGb} total={caps.totalMemoryGb} />
        </div>
      )}

      {data.role === 'desktop' && (
        <div className="mt-1.5 flex flex-wrap gap-x-2 gap-y-0.5 text-[10px] text-muted-foreground">
          {caps.cpuLogicalCores ? <span>{caps.cpuLogicalCores} CPU</span> : null}
          {caps.gpuCount ? (
            <span>
              {caps.gpuCount} GPU{caps.gpuCount !== 1 ? 's' : ''}
            </span>
          ) : null}
          {caps.gpuTotalVramGb ? <span>{caps.gpuTotalVramGb.toFixed(0)}G VRAM</span> : null}
          {caps.unifiedMemory ? <span>Unified</span> : null}
        </div>
      )}

      <div className="mt-1.5 flex items-center justify-between gap-2 text-[10px] text-muted-foreground">
        {data.role === 'desktop' ? (
          <button
            type="button"
            onClick={() => {
              void copyPeerId()
            }}
            className={cn(
              'nodrag nopan inline-flex items-center gap-1 rounded-full border border-border bg-background px-2 py-1 text-[10px] font-medium transition-colors hover:bg-muted hover:text-foreground',
              copyState === 'done' && 'border-emerald-500/40 text-emerald-600',
              copyState === 'error' && 'border-destructive/40 text-destructive',
            )}
            title={data.peerId}
            aria-label={`Copy peer ID for ${data.hostname}`}
          >
            {copyState === 'done' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
            <span>{copyButtonLabel}</span>
          </button>
        ) : (
          <span />
        )}
        {data.adapterCount > 0 && <span>{data.adapterCount} adapter{data.adapterCount !== 1 ? 's' : ''}</span>}
        {data.latencyMs != null && <span className="ml-auto">{data.latencyMs}ms</span>}
      </div>

      <Handle type="source" position={Position.Bottom} className="!bg-primary !w-2 !h-2" />
    </div>
  )
}
