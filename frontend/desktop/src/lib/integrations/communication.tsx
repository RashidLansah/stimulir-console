import type { JSX } from 'react';

export type CommunicationProvider = string;
export interface CommunicationProviderMeta {
  label: string;
  blurb: string;
  preview: boolean;
  sourceLabel: string;
  setupHint?: string;
  identityLabel?: string;
  defaultIdentity?: string;
}

export interface CommunicationConnectLink {
  label: string;
  url: string;
  actionLabel: string;
  description: string;
  qrCaption: string;
}

export const COMMUNICATION_PROVIDER_ORDER: readonly CommunicationProvider[] = [
  'slack',
  'teams',
  'telegram',
  'whatsapp',
];

export const COMMUNICATION_PROVIDER_META: Record<string, CommunicationProviderMeta> = {
  slack: {
    label: 'Slack',
    blurb: 'Slack channels and DMs routed through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Install the Slack app in the target workspace, then bind the target channel or DM to this business.',
    identityLabel: 'Slack username',
    defaultIdentity: 'stimulir',
  },
  teams: {
    label: 'Teams',
    blurb: 'Teams chats and threads routed through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Register the Teams bot in the target tenant, then bind the target conversation to this business.',
    identityLabel: 'Teams app',
    defaultIdentity: 'stimulir',
  },
  telegram: {
    label: 'Telegram',
    blurb: 'Telegram messages via @stimulirbot routed through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Share the business-specific Telegram handoff link so the first customer message binds the chat to this business.',
    identityLabel: 'Stimulir username',
    defaultIdentity: '@stimulirbot',
  },
  whatsapp: {
    label: 'WhatsApp',
    blurb: 'WhatsApp messages routed through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Link the Stimulir WhatsApp number, then share the business-specific handoff link with the customer.',
    identityLabel: 'Stimulir number',
    defaultIdentity: '+44 7704 809176',
  },
  discord: {
    label: 'Discord',
    blurb: 'Discord community threads and direct conversations delivered through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Enable the Discord bot, then send the first DM or thread message to create a session.',
    identityLabel: 'Stimulir bot',
    defaultIdentity: 'Stimulir Discord bot',
  },
};

export function isCommunicationProvider(value: string): boolean {
  return Object.prototype.hasOwnProperty.call(COMMUNICATION_PROVIDER_META, value);
}

export function getCommunicationProviderMeta(provider: string): CommunicationProviderMeta {
  const knownMeta = COMMUNICATION_PROVIDER_META[provider];
  if (knownMeta) return knownMeta;
  return {
    label: provider.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase()),
    blurb: 'Communication sessions delivered through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Enable the provider and deliver the first inbound message to create a session.',
    identityLabel: 'Stimulir identity',
  };
}

export function getCommunicationProviderIdentity(
  provider: string,
  options: {
    runtimeIdentity?: {
      label?: string | null;
      value?: string | null;
      linked_label?: string | null;
      linked_value?: string | null;
    } | null;
    whatsAppBusinessNumber?: string | null;
    whatsAppLinkedNumber?: string | null;
  } = {}
): {
  label: string;
  value: string | null;
  linkedLabel: string | null;
  linkedValue: string | null;
} {
  const meta = getCommunicationProviderMeta(provider);
  const runtimeLabel = String(options.runtimeIdentity?.label || '').trim();
  const runtimeValue = String(options.runtimeIdentity?.value || '').trim();
  const runtimeLinkedLabel = String(options.runtimeIdentity?.linked_label || '').trim();
  const runtimeLinkedValue = String(options.runtimeIdentity?.linked_value || '').trim();
  const businessNumber = String(options.whatsAppBusinessNumber || '').trim();
  const linkedNumber = String(options.whatsAppLinkedNumber || '').trim();
  if (provider === 'whatsapp') {
    return {
      label: runtimeLabel || meta.identityLabel || 'Stimulir number',
      value: businessNumber || runtimeValue || meta.defaultIdentity || null,
      linkedLabel: linkedNumber ? 'Linked device' : runtimeLinkedLabel || null,
      linkedValue: linkedNumber || runtimeLinkedValue || null,
    };
  }
  return {
    label: runtimeLabel || meta.identityLabel || 'Stimulir identity',
    value: runtimeValue || meta.defaultIdentity || null,
    linkedLabel: runtimeLinkedLabel || null,
    linkedValue: runtimeLinkedValue || null,
  };
}

export function buildCommunicationOnboardingToken(profileId?: string | null): string | null {
  const raw = String(profileId || '').trim().toLowerCase();
  if (!raw) return null;
  const compact = raw.replace(/-/g, '');
  if (!/^[0-9a-f]{32}$/.test(compact)) {
    return null;
  }
  return `bp_${compact}`;
}

export function getCommunicationConnectLink(
  provider: string,
  options: {
    profileId?: string | null;
    profileName?: string | null;
    telegramUsername?: string | null;
    whatsAppBusinessNumber?: string | null;
    slackInstallUrl?: string | null;
    teamsInstallUrl?: string | null;
  } = {}
): CommunicationConnectLink | null {
  const token = buildCommunicationOnboardingToken(options.profileId);
  const profileName = String(options.profileName || '').trim();
  if (provider === 'slack') {
    const url = String(options.slackInstallUrl || '').trim();
    if (!url) return null;
    return {
      label: 'Workspace install',
      url,
      actionLabel: 'Install Slack',
      description:
        'Open or scan this business-specific install link in the customer Slack workspace to add the Stimulir app.',
      qrCaption: 'Slack install QR. Open this in the customer workspace browser to start the install flow.',
    };
  }
  if (provider === 'teams') {
    const url = String(options.teamsInstallUrl || '').trim();
    if (!url) return null;
    return {
      label: 'Tenant install',
      url,
      actionLabel: 'Install Teams',
      description:
        'Open or scan this business-specific install link in the customer Teams tenant to add the Stimulir app.',
      qrCaption: 'Teams install QR. Open this in the customer tenant to start the app install flow.',
    };
  }
  if (provider === 'telegram') {
    const username = String(options.telegramUsername || '').trim().replace(/^@/, '');
    if (!username) return null;
    const url = token
      ? `https://t.me/${username}?start=${encodeURIComponent(token)}`
      : `https://t.me/${username}`;
    return {
      label: 'Customer handoff',
      url,
      actionLabel: 'Open chat app',
      description:
        'Share this business-specific handoff link with the customer. Their first message binds the Telegram chat to this business.',
      qrCaption: 'Customer-facing QR. Scanning this opens the business-specific Telegram chat entrypoint.',
    };
  }
  if (provider === 'whatsapp') {
    const digits = String(options.whatsAppBusinessNumber || '').replace(/[^\d]/g, '');
    if (!digits) return null;
    const seed = token
      ? `Start ${profileName || 'workspace'} ${token}`
      : `Start ${profileName || 'workspace'}`;
    return {
      label: 'Customer handoff',
      url: `https://wa.me/${digits}?text=${encodeURIComponent(seed)}`,
      actionLabel: 'Open chat app',
      description:
        'Share this business-specific handoff link with the customer. Their first message binds the WhatsApp chat to this business.',
      qrCaption: 'Customer-facing QR. Scanning this opens the business-specific WhatsApp chat entrypoint.',
    };
  }
  return null;
}

export function getOrderedCommunicationProviders(providers: Iterable<string>): CommunicationProvider[] {
  const unique = [...new Set(Array.from(providers).map((provider) => String(provider || '').trim().toLowerCase()).filter(Boolean))];
  const known = COMMUNICATION_PROVIDER_ORDER.filter((provider) => unique.includes(provider));
  const extras = unique
    .filter((provider) => !COMMUNICATION_PROVIDER_ORDER.includes(provider))
    .sort((a, b) => a.localeCompare(b));
  return [...known, ...extras];
}

export function formatCommunicationProviderLabel(provider: string): string {
  return getCommunicationProviderMeta(provider).label;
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

  if (provider === 'whatsapp') {
    return (
      <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
        <path fill="#25D366" d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884" />
      </svg>
    );
  }

  if (provider === 'discord') {
    return (
      <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
        <path
          fill="#5865F2"
          d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.249a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.249.077.077 0 0 0-.079-.037 19.74 19.74 0 0 0-4.885 1.515.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.1 13.1 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.095.252-.194.372-.295a.074.074 0 0 1 .077-.01c3.927 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .078.009c.12.102.246.201.373.296a.077.077 0 0 1-.006.127 12.3 12.3 0 0 1-1.873.892.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.87 19.87 0 0 0 6.002-3.03.077.077 0 0 0 .031-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03ZM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.418 0-1.333.955-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.418 0 1.333-.956 2.418-2.157 2.418Zm7.974 0c-1.183 0-2.157-1.085-2.157-2.418 0-1.333.955-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.418 0 1.333-.947 2.418-2.157 2.418Z"
        />
      </svg>
    );
  }

  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
      <path
        fill="currentColor"
        d="M12 3c4.97 0 9 3.694 9 8.25 0 4.555-4.03 8.25-9 8.25-.91 0-1.79-.124-2.617-.355L4 21l1.793-4.305C4.05 15.21 3 13.344 3 11.25 3 6.694 7.03 3 12 3Zm-3.5 6.5a1 1 0 1 0 0 2h7a1 1 0 1 0 0-2h-7Zm0 3.5a1 1 0 1 0 0 2h4.5a1 1 0 1 0 0-2H8.5Z"
      />
    </svg>
  );
}
