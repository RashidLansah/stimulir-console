import { describe, it, expect } from 'vitest';

describe('Utility functions', () => {
  describe('cn (className utility)', () => {
    it('should join class names', () => {
      const { cn } = require('@/lib/utils');
      expect(cn('class1', 'class2')).toBe('class1 class2');
    });

    it('should handle empty inputs', () => {
      const { cn } = require('@/lib/utils');
      expect(cn()).toBe('');
    });
  });
});

describe('Type definitions', () => {
  it('should export Task interface', () => {
    const { Task } = require('@/components/tasks/TaskCard');
    expect(Task).toBeDefined();
  });
});