import { describe, expect, it } from 'vitest';
import { buildBusinessProfileIndustryOptions, normalizeBusinessProfileIndustry } from './business-profile-industry';

describe('buildBusinessProfileIndustryOptions', () => {
  it('maps SaaS-like legacy industry values back to Technology', () => {
    expect(buildBusinessProfileIndustryOptions('Saas')).toEqual([
      'Technology',
      'Finance',
      'Healthcare',
      'Retail',
      'Manufacturing',
      'Professional Services',
      'Other',
    ]);
  });

  it('deduplicates values case-insensitively when the current industry already exists', () => {
    expect(buildBusinessProfileIndustryOptions('Technology')[0]).toBe('Technology');
    expect(buildBusinessProfileIndustryOptions('Technology').filter((value) => value === 'Technology')).toHaveLength(1);
  });

  it('normalizes SaaS to Technology for profile rendering and forms', () => {
    expect(normalizeBusinessProfileIndustry('SaaS')).toBe('Technology');
    expect(normalizeBusinessProfileIndustry('Saas')).toBe('Technology');
    expect(normalizeBusinessProfileIndustry('Technology')).toBe('Technology');
  });
});
