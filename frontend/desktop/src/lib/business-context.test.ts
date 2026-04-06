import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OPS_DOMAIN_CONTEXT_EVENT, publishOpsDomainContext } from '@/lib/business-context';

describe('publishOpsDomainContext', () => {
  beforeEach(() => {
    const store = new Map<string, string>();
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
        setItem: (key: string, value: string) => {
          store.set(key, String(value));
        },
        removeItem: (key: string) => {
          store.delete(key);
        },
        clear: () => {
          store.clear();
        },
      },
    });
  });

  it('persists the current ops domain and dispatches a continuity event', () => {
    const listener = vi.fn();
    window.addEventListener(OPS_DOMAIN_CONTEXT_EVENT, listener);

    publishOpsDomainContext('growth', { basePath: '/ops/growth' });

    expect(window.localStorage.getItem('stimulir_last_ops_domain')).toBe('growth');
    expect(window.localStorage.getItem('stimulir_last_ops_base')).toBe('/ops/growth');
    expect(listener).toHaveBeenCalledTimes(1);

    window.removeEventListener(OPS_DOMAIN_CONTEXT_EVENT, listener);
  });
});
