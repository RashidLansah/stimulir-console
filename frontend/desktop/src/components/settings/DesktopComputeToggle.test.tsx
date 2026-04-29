import { describe, expect, it } from 'vitest'

import { shouldAutoHealRuntime } from './DesktopComputeToggle'
import type { HybrieRuntimeStatus } from '@/lib/native/hybrie-bridge'

function makeStatus(overrides: Partial<HybrieRuntimeStatus> = {}): HybrieRuntimeStatus {
  return {
    supported: true,
    approved: true,
    installed: true,
    running: true,
    desiredEnabled: true,
    installerAvailable: true,
    installState: 'ready',
    installPath: '/tmp/install.sh',
    runtimePath: '/tmp/hybrie',
    irohConnected: true,
    endpointId: 'peer-123',
    hostname: 'Tosin',
    version: '0.1.26',
    requiredVersion: '0.1.26',
    needsUpdate: false,
    businessProfileId: null,
    readiness: {
      mountRoot: '/tmp/mount',
      mountReady: true,
      mountScriptAvailable: true,
      nativeCheckpointDir: '/tmp/checkpoint',
      nativeCheckpointReady: true,
      d2lReady: true,
    },
    approvedAt: null,
    installedAt: null,
    lastError: null,
    error: null,
    capacityProfile: null,
    ...overrides,
  }
}

describe('shouldAutoHealRuntime', () => {
  it('returns false for a fully ready runtime', () => {
    expect(shouldAutoHealRuntime(makeStatus())).toBe(false)
  })

  it('returns true when the mount disappears while adaptive compute remains enabled', () => {
    expect(
      shouldAutoHealRuntime(
        makeStatus({
          readiness: {
            mountRoot: '/tmp/mount',
            mountReady: false,
            mountScriptAvailable: true,
            nativeCheckpointDir: '/tmp/checkpoint',
            nativeCheckpointReady: true,
            d2lReady: false,
          },
        }),
      ),
    ).toBe(true)
  })

  it('returns true when the sidecar loses its endpoint id', () => {
    expect(
      shouldAutoHealRuntime(
        makeStatus({
          endpointId: null,
          irohConnected: false,
        }),
      ),
    ).toBe(true)
  })
})
