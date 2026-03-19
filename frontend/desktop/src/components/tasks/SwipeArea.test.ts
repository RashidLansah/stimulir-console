import { describe, expect, it } from 'vitest';

import { resolveSwipeDirection } from '@/components/tasks/SwipeArea';

describe('resolveSwipeDirection', () => {
  it('uses the locked vertical axis for upward skip gestures', () => {
    const direction = resolveSwipeDirection(
      {
        offset: { x: 96, y: -124 },
        velocity: { x: 80, y: -620 },
      },
      true,
      'y'
    );

    expect(direction).toBe('up');
  });

  it('uses the locked horizontal axis for approve gestures', () => {
    const direction = resolveSwipeDirection(
      {
        offset: { x: 132, y: -88 },
        velocity: { x: 550, y: -120 },
      },
      true,
      'x'
    );

    expect(direction).toBe('right');
  });

  it('still resolves upward skip without a lock when vertical movement dominates', () => {
    const direction = resolveSwipeDirection(
      {
        offset: { x: 42, y: -132 },
        velocity: { x: 110, y: -410 },
      },
      true,
      null
    );

    expect(direction).toBe('up');
  });

  it('returns null when movement does not pass a swipe threshold', () => {
    const direction = resolveSwipeDirection(
      {
        offset: { x: 18, y: -24 },
        velocity: { x: 10, y: -80 },
      },
      true,
      null
    );

    expect(direction).toBeNull();
  });
});
