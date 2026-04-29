import { describe, expect, it } from 'vitest';
import { getToolsIntendedForOpsDomain } from './intended-tools';

describe('getToolsIntendedForOpsDomain', () => {
  it('returns engineering tool tags', () => {
    expect(getToolsIntendedForOpsDomain('engineering')).toEqual([
      'linear',
      'github',
      'notion',
      'google_workspace',
      'developer_worker',
    ]);
  });

  it('returns finance tool tags', () => {
    expect(getToolsIntendedForOpsDomain('finance')).toEqual([
      'accounting',
      'notion',
      'google_workspace',
      'developer_worker',
    ]);
  });

  it('returns growth tool tags', () => {
    expect(getToolsIntendedForOpsDomain('growth')).toEqual([
      'radar',
      'research',
      'leads',
      'experiment_lab',
      'developer_worker',
      'notion',
      'google_workspace',
    ]);
  });
});
