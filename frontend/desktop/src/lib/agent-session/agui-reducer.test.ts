import { describe, expect, it } from 'vitest';

import { EMPTY_VOICE_SESSION_STATE } from './agui-state';
import { reduceVoiceAgentEvent } from './agui-reducer';

describe('reduceVoiceAgentEvent tutor state', () => {
  it('hydrates tutor state from a state snapshot', () => {
    const next = reduceVoiceAgentEvent(EMPTY_VOICE_SESSION_STATE, {
      type: 'STATE_SNAPSHOT',
      data: {
        sessionId: 'voice-1',
        phase: 'speaking',
        tutor: {
          visible: true,
          targetId: 'setup.business_profile.name_input',
          instruction: 'Type the business name here.',
          action: 'type',
          offsetX: 12,
          offsetY: -6,
          spotlightPadding: 20,
        },
      },
    });

    expect(next.sessionId).toBe('voice-1');
    expect(next.tutor).toEqual({
      visible: true,
      targetId: 'setup.business_profile.name_input',
      instruction: 'Type the business name here.',
      action: 'type',
      offsetX: 12,
      offsetY: -6,
      spotlightPadding: 20,
    });
  });

  it('applies tutor delta operations', () => {
    const seeded = reduceVoiceAgentEvent(EMPTY_VOICE_SESSION_STATE, {
      type: 'TUTOR_POINTER',
      data: {
        visible: true,
        targetId: 'setup.goal.chase_invoices',
        instruction: 'Choose the invoice workflow.',
        action: 'point',
      },
    });

    const next = reduceVoiceAgentEvent(seeded, {
      type: 'STATE_DELTA',
      data: [
        { op: 'set', path: '/tutor/action', value: 'click' },
        { op: 'set', path: '/tutor/offsetX', value: 18 },
        { op: 'set', path: '/tutor/offsetY', value: 10 },
      ],
    });

    expect(next.tutor?.targetId).toBe('setup.goal.chase_invoices');
    expect(next.tutor?.action).toBe('click');
    expect(next.tutor?.offsetX).toBe(18);
    expect(next.tutor?.offsetY).toBe(10);
  });
});
