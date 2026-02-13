import { describe, it, expect, beforeEach, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { useBrowserSession } from '@/lib/hooks/useBrowserSession';

describe('useBrowserSession Hook', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('initializes with default state', () => {
    const { result } = renderHook(() => useBrowserSession());
    
    expect(result.current.sessionId).toBeNull();
    expect(result.current.isConnected).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it('has required state properties', () => {
    const { result } = renderHook(() => useBrowserSession());
    
    expect(result.current).toHaveProperty('sessionId');
    expect(result.current).toHaveProperty('isConnected');
    expect(result.current).toHaveProperty('error');
    expect(result.current).toHaveProperty('connect');
    expect(result.current).toHaveProperty('disconnect');
    expect(result.current).toHaveProperty('sendMessage');
  });
});

describe('useBrowserSession Actions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('provides connect function', () => {
    const { result } = renderHook(() => useBrowserSession());
    
    expect(typeof result.current.connect).toBe('function');
  });

  it('provides disconnect function', () => {
    const { result } = renderHook(() => useBrowserSession());
    
    expect(typeof result.current.disconnect).toBe('function');
  });

  it('provides sendMessage function', () => {
    const { result } = renderHook(() => useBrowserSession());
    
    expect(typeof result.current.sendMessage).toBe('function');
  });
});