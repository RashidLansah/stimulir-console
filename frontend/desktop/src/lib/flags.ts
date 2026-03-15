export function isChatFirstOnboardingEnabled(): boolean {
  const raw = String(import.meta.env.VITE_CHAT_FIRST_ONBOARDING || '').trim().toLowerCase();
  return raw === '1' || raw === 'true' || raw === 'yes' || raw === 'on';
}
