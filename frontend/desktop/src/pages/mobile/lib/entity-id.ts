export type MobileEntityRef =
  | { kind: 'task'; id: string }
  | { kind: 'growth-signal'; id: string }
  | { kind: 'growth-lead'; id: string };

export function parseMobileEntityId(raw: string): MobileEntityRef {
  const v = String(raw || '').trim();
  if (!v) return { kind: 'task', id: '' };

  const idx = v.indexOf(':');
  if (idx === -1) return { kind: 'task', id: v };

  const prefix = v.slice(0, idx);
  const rest = v.slice(idx + 1);
  if (prefix === 'growth-signal' || prefix === 'growth_signal') return { kind: 'growth-signal', id: rest };
  if (prefix === 'growth-lead' || prefix === 'growth_lead') return { kind: 'growth-lead', id: rest };
  return { kind: 'task', id: v };
}
