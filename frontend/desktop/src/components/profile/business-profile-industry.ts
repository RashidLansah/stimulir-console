export const DEFAULT_BUSINESS_PROFILE_INDUSTRIES = [
  'Technology',
  'Finance',
  'Healthcare',
  'Retail',
  'Manufacturing',
  'Professional Services',
  'Other',
] as const;

export function normalizeBusinessProfileIndustry(currentIndustry?: string | null): string {
  const trimmed = String(currentIndustry || '').trim();
  if (!trimmed) return '';
  if (trimmed.toLowerCase() === 'saas') return 'Technology';
  return trimmed;
}

export function buildBusinessProfileIndustryOptions(currentIndustry?: string | null): string[] {
  const seen = new Set<string>();
  const options: string[] = [];

  for (const value of [normalizeBusinessProfileIndustry(currentIndustry), ...DEFAULT_BUSINESS_PROFILE_INDUSTRIES]) {
    const trimmed = String(value || '').trim();
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    options.push(trimmed);
  }

  return options;
}
