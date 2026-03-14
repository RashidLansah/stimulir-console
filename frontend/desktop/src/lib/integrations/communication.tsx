import type { JSX } from 'react';

export type CommunicationProvider = 'slack' | 'teams' | 'telegram' | 'whatsapp';

export const COMMUNICATION_PROVIDER_ORDER: readonly CommunicationProvider[] = [
  'slack',
  'teams',
  'telegram',
  'whatsapp',
];

export const COMMUNICATION_PROVIDER_META: Record<
  CommunicationProvider,
  { label: string; blurb: string; preview: boolean; sourceLabel: string }
> = {
  slack: {
    label: 'Slack',
    blurb: 'Workspace channel and DM conversations routed through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
  },
  teams: {
    label: 'Teams',
    blurb: 'Microsoft Teams threads and DMs captured for context requests and follow-up delivery',
    preview: true,
    sourceLabel: 'source: agent-ping',
  },
  telegram: {
    label: 'Telegram',
    blurb: 'Telegram chat sessions available for inbound context prompts and outbound responses',
    preview: true,
    sourceLabel: 'source: agent-ping',
  },
  whatsapp: {
    label: 'WhatsApp',
    blurb: 'WhatsApp business conversations handled through the execution-engine communication gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
  },
};

export function isCommunicationProvider(value: string): value is CommunicationProvider {
  return COMMUNICATION_PROVIDER_ORDER.includes(value as CommunicationProvider);
}

export function formatCommunicationProviderLabel(provider: string): string {
  return isCommunicationProvider(provider)
    ? COMMUNICATION_PROVIDER_META[provider].label
    : provider.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

export function CommunicationProviderLogo({
  provider,
  className = 'h-5 w-5',
}: {
  provider: CommunicationProvider;
  className?: string;
}): JSX.Element {
  if (provider === 'slack') {
    return (
      <svg
        viewBox="0 0 512 512"
        className={className}
        aria-hidden="true"
        fill="none"
        strokeWidth="78"
        strokeLinecap="round"
      >
        <path stroke="#36C5F0" d="m110 207h97m0-97h.1v-.1" />
        <path stroke="#2EB67D" d="m305 110v97m97 0v.1h.1" />
        <path stroke="#ECB22E" d="m402 305h-97m0 97h-.1v.1" />
        <path stroke="#E01E5A" d="M110 305h.1v.1m97 0v97" />
      </svg>
    );
  }

  if (provider === 'teams') {
    return (
      <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
        <path d="M28.65 12h-6.788L21 13.1v7.263C21 22.37 23.015 24 25.5 24s4.5-1.63 4.5-3.641V13.1a1.242 1.242 0 0 0-1.35-1.1z" fill="#5059C9" />
        <circle cx="26" cy="8" r="3" fill="#5059C9" />
        <path d="M10 22.755v-9.617A1.138 1.138 0 0 1 11.138 12h10.724A1.138 1.138 0 0 1 23 13.138v9.617A6.245 6.245 0 0 1 16.755 29h-.51A6.245 6.245 0 0 1 10 22.755z" fill="#7B83EB" />
        <circle cx="17" cy="7" r="4" fill="#7B83EB" />
        <path d="M10.125 24h4.1C15.756 24 17 23.394 17 21.846V12h-5.846C10.517 12 10 14.517 10 15.154v7.6A6.222 6.222 0 0 0 10.125 24zm6.807-13.007A1.4 1.4 0 0 0 15.6 10h-1.22a3.958 3.958 0 0 0 2.552.993z" fill="#000000" opacity=".5" />
        <rect x="2" y="9" width="14" height="14" rx="1.4" fill="#4B53BC" />
        <path d="M13.49 13.154h-3.111v7.778H8.823v-7.778H5.712V11.6h7.778z" fill="#FFFFFF" />
      </svg>
    );
  }

  if (provider === 'telegram') {
    return (
      <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
        <circle cx="12" cy="12" r="10" fill="#229ED9" />
        <path
          d="M6.3 11.7 17.4 7.4c.5-.2.9.1.8.7l-1.9 8.9c-.1.5-.5.7-.9.5l-2.9-2.1-1.4 1.3c-.2.2-.3.3-.7.3l.2-3 5.5-5c.2-.2 0-.4-.3-.2l-6.8 4.3-2.9-.9c-.6-.2-.6-.6.1-.9Z"
          fill="#FFFFFF"
        />
      </svg>
    );
  }

  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
      <path fill="#25D366" d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884" />
    </svg>
  );
}
