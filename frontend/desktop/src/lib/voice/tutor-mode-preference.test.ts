import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  readTutorModePreference,
  TUTOR_MODE_PREFERENCE_EVENT,
  writeTutorModePreference,
} from '@/lib/voice/tutor-mode-preference'

describe('tutor-mode-preference', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('defaults tutor mode to enabled', () => {
    expect(readTutorModePreference('biz-default')).toBe(true)
  })

  it('persists disabled tutor mode per business', () => {
    const businessProfileId = 'biz-disabled'
    writeTutorModePreference(businessProfileId, false)

    expect(readTutorModePreference(businessProfileId)).toBe(false)
    expect(readTutorModePreference('other-biz')).toBe(true)
  })

  it('dispatches a preference change event', () => {
    const businessProfileId = 'biz-event'
    const handler = vi.fn()
    window.addEventListener(TUTOR_MODE_PREFERENCE_EVENT, handler as EventListener)

    writeTutorModePreference(businessProfileId, false)

    expect(handler).toHaveBeenCalledTimes(1)
    const event = handler.mock.calls[0]?.[0] as CustomEvent<{ businessProfileId: string; enabled: boolean }>
    expect(event.detail).toEqual({
      businessProfileId,
      enabled: false,
    })

    window.removeEventListener(TUTOR_MODE_PREFERENCE_EVENT, handler as EventListener)
  })
})
