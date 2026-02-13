import { describe, it, expect } from 'vitest';
import { cn } from '@/lib/utils';

describe('cn utility', () => {
  it('joins class names', () => {
    expect(cn('class1', 'class2')).toBe('class1 class2');
  });

  it('handles empty inputs', () => {
    expect(cn()).toBe('');
  });

  it('merges conditional classes', () => {
    expect(cn('base', true && 'conditional', false && 'hidden')).toBe('base conditional');
  });

  it('handles tailwind merge conflicts', () => {
    expect(cn('p-2 p-4')).toBe('p-4');
  });

  it('handles array inputs', () => {
    expect(cn(['class1', 'class2'])).toBe('class1 class2');
  });

  it('handles mixed inputs', () => {
    expect(cn('base', ['array1', 'array2'], true && 'conditional')).toBe('base array1 array2 conditional');
  });
});