import React, { useEffect, useRef, useState, useCallback, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { ArrowUp, Plus, Check } from 'lucide-react';
import { cn } from '@/lib/utils';
import { IntegrationConstellation, type ConstellationGroup } from '@/components/onboarding/IntegrationConstellation';
import { ConstellationArtifact, type ArtifactVariant, type ArtifactWorkspace } from '@/components/onboarding/ConstellationArtifact';
import { useBusiness } from '@/lib/business-context';
import apiClient from '@/lib/api/client';
import { connectIntegrationViaCapability, connectMailOAuthViaCapability } from '@/lib/api/integrations';
import {
  OAUTH_EVENT_KEY,
  readOAuthEvent,
  readLastHandledOAuthEventId,
  isFreshOAuthEvent,
  markOAuthEventHandled,
} from '@/lib/integrations/oauth-events';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

type InputType = 'none' | 'text' | 'chips' | 'connect' | 'multi-connect' | 'complete';
type Workspace = 'finance' | 'engineering' | 'growth';

interface ChipOption {
  label: string;
  emoji?: string;
  value: string;
}

interface ConnectOption {
  id: string;
  label: string;
  group: ConstellationGroup;
  providerKey: string;
  providerType: 'integration' | 'mail' | 'slack' | 'simulated';
  iconPath?: string;
}

interface StepDef {
  id: string;
  label: string;
  activeGroup: ConstellationGroup | null;
  agentMessages: string[];
  inputType: InputType;
  chips?: ChipOption[];
  connects?: ConnectOption[];
}

interface MessageItem {
  id: string;
  role: 'agent' | 'user';
  text: string;
}

// ---------------------------------------------------------------------------
// Step → artifact mapping
// ---------------------------------------------------------------------------

const STEP_ARTIFACT: Record<string, ArtifactVariant> = {
  accounting: 'accounting',
  banking:    'banking',
  email:      'email',
  chasing:    'chasing',
  dev:        'dev',
  payments:   'payments',
  complete:   'complete',
};

// ---------------------------------------------------------------------------
// Step definitions
// ---------------------------------------------------------------------------

const COMMON_STEPS_START: StepDef[] = [
  {
    id: 'welcome',
    label: 'GETTING STARTED',
    activeGroup: null,
    agentMessages: ["Welcome to Stimulir. Let's get your workspace set up — it takes about 3 minutes."],
    inputType: 'chips',
    chips: [{ label: "Let's go →", value: 'start' }],
  },
  {
    id: 'business_name',
    label: 'ABOUT YOUR BUSINESS',
    activeGroup: null,
    agentMessages: ["What's the name of your business?"],
    inputType: 'text',
  },
  {
    id: 'industry',
    label: 'ABOUT YOUR BUSINESS',
    activeGroup: null,
    agentMessages: ["And what industry are you in?"],
    inputType: 'chips',
    chips: [
      { label: 'Agency / Studio', emoji: '🏢', value: 'agency' },
      { label: 'SaaS', emoji: '💻', value: 'saas' },
      { label: 'E-commerce', emoji: '🛒', value: 'ecommerce' },
      { label: 'Fintech', emoji: '💳', value: 'fintech' },
      { label: 'Professional Services', emoji: '📋', value: 'professional_services' },
      { label: 'Other', emoji: '✦', value: 'other' },
    ],
  },
  {
    id: 'workspace',
    label: 'YOUR WORKSPACE',
    activeGroup: null,
    agentMessages: ["Which workspace do you want to activate first? You can enable more later."],
    inputType: 'chips',
    chips: [
      { label: 'Finance', emoji: '💼', value: 'finance' },
      { label: 'Engineering', emoji: '⚙️', value: 'engineering' },
      { label: 'Growth', emoji: '🚀', value: 'growth' },
    ],
  },
];

const FINANCE_STEPS: StepDef[] = [
  {
    id: 'accounting',
    label: 'ACCOUNTING',
    activeGroup: 'accounting',
    agentMessages: ["Which accounting software do you use? I'll pull your transactions in automatically."],
    inputType: 'connect',
    connects: [
      { id: 'xero',       label: 'Xero',       group: 'accounting', providerKey: 'xero',       providerType: 'integration', iconPath: '/assets/integrations/xero.svg' },
      { id: 'quickbooks', label: 'QuickBooks', group: 'accounting', providerKey: 'quickbooks', providerType: 'integration', iconPath: '/assets/integrations/quickbooks.svg' },
      { id: 'freeagent',  label: 'FreeAgent',  group: 'accounting', providerKey: 'freeagent',  providerType: 'integration', iconPath: '/assets/integrations/free-agent.svg' },
    ],
  },
  {
    id: 'banking',
    label: 'BANKING',
    activeGroup: 'banking',
    agentMessages: ["Connect your bank? I'll match transactions to invoices automatically — no more manual reconciliation."],
    inputType: 'connect',
    connects: [
      { id: 'truelayer', label: 'TrueLayer (UK/EU)', group: 'banking', providerKey: 'truelayer', providerType: 'integration', iconPath: '/assets/integrations/truelayer.png' },
    ],
  },
  {
    id: 'email',
    label: 'EMAIL',
    activeGroup: 'email',
    agentMessages: ["Connect your email so I can track invoice threads and replies."],
    inputType: 'connect',
    connects: [
      { id: 'gmail',   label: 'Gmail',   group: 'email', providerKey: 'gmail',   providerType: 'mail', iconPath: '/assets/integrations/gmail.svg' },
      { id: 'outlook', label: 'Outlook', group: 'email', providerKey: 'outlook', providerType: 'mail', iconPath: '/assets/integrations/outlook.svg' },
    ],
  },
  {
    id: 'chasing',
    label: 'INVOICE CHASING',
    activeGroup: 'chase',
    agentMessages: ["How should I chase overdue invoices? Pick all the channels you use."],
    inputType: 'multi-connect',
    connects: [
      { id: 'slack',    label: 'Slack',    group: 'chase', providerKey: 'slack',    providerType: 'slack' },
      { id: 'whatsapp', label: 'WhatsApp', group: 'chase', providerKey: 'whatsapp', providerType: 'simulated' },
      { id: 'telegram', label: 'Telegram', group: 'chase', providerKey: 'telegram', providerType: 'simulated' },
    ],
  },
];

const ENGINEERING_STEPS: StepDef[] = [
  {
    id: 'dev',
    label: 'DEV TOOLS',
    activeGroup: 'dev',
    agentMessages: ["Connect your dev tools so I can track issues, PRs and automate engineering workflows."],
    inputType: 'multi-connect',
    connects: [
      { id: 'github', label: 'GitHub', group: 'dev', providerKey: 'github', providerType: 'integration', iconPath: '/assets/integrations/github.svg' },
      { id: 'linear', label: 'Linear', group: 'dev', providerKey: 'linear', providerType: 'integration', iconPath: '/assets/integrations/linear.svg' },
    ],
  },
];

const GROWTH_STEPS: StepDef[] = [
  {
    id: 'payments',
    label: 'PAYMENTS',
    activeGroup: 'payments',
    agentMessages: ["Connect your payment processor so I can track revenue and surface growth signals."],
    inputType: 'connect',
    connects: [
      { id: 'stripe', label: 'Stripe', group: 'payments', providerKey: 'stripe', providerType: 'integration', iconPath: '/assets/integrations/stripe.svg' },
    ],
  },
  {
    id: 'email',
    label: 'EMAIL',
    activeGroup: 'email',
    agentMessages: ["Connect your email so I can track outreach threads and customer replies."],
    inputType: 'connect',
    connects: [
      { id: 'gmail',   label: 'Gmail',   group: 'email', providerKey: 'gmail',   providerType: 'mail', iconPath: '/assets/integrations/gmail.svg' },
      { id: 'outlook', label: 'Outlook', group: 'email', providerKey: 'outlook', providerType: 'mail', iconPath: '/assets/integrations/outlook.svg' },
    ],
  },
];

const COMPLETE_STEP: StepDef = {
  id: 'complete',
  label: "YOU'RE READY",
  activeGroup: null,
  agentMessages: ["You're all set! Your workspace is ready."],
  inputType: 'complete',
};

function buildSteps(workspace: Workspace): StepDef[] {
  const workspaceSteps =
    workspace === 'finance' ? FINANCE_STEPS :
    workspace === 'engineering' ? ENGINEERING_STEPS :
    GROWTH_STEPS;
  return [...COMMON_STEPS_START, ...workspaceSteps, COMPLETE_STEP];
}

const DEFAULT_STEPS = buildSteps('finance');

const EXIT_STATUS_LINES: Record<Workspace, string[]> = {
  finance:     ['Activating Finance workspace…', 'Calibrating your agent…', 'Ready.'],
  engineering: ['Activating Engineering workspace…', 'Wiring up dev tools…', 'Ready.'],
  growth:      ['Activating Growth workspace…', 'Loading your pipeline…', 'Ready.'],
};

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function TypingIndicator() {
  return (
    <div className="flex items-center gap-1 px-4 py-3 rounded-2xl w-fit"
      style={{ background: 'hsl(var(--chat-surface))', border: '1px solid hsl(var(--chat-border))' }}>
      {[0, 1, 2].map((i) => (
        <motion.span
          key={i}
          className="block w-1.5 h-1.5 rounded-full"
          style={{ background: 'hsl(var(--chat-muted))' }}
          animate={{ y: [0, -4, 0] }}
          transition={{ duration: 0.6, repeat: Infinity, delay: i * 0.15, ease: 'easeInOut' }}
        />
      ))}
    </div>
  );
}

function AgentBubble({ text }: { text: string }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, ease: 'easeOut' }}
      className="flex items-start gap-2.5"
    >
      <div
        className="flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center"
        style={{ background: 'hsl(var(--chat-accent-soft))' }}
      >
        <Plus className="h-3.5 w-3.5" style={{ color: 'hsl(var(--chat-accent))' }} />
      </div>
      <div className="flex flex-col gap-1 min-w-0">
        <span className="text-[13px] font-semibold text-foreground">Stimulir</span>
        <div
          className="rounded-2xl px-4 py-3 text-sm leading-relaxed text-foreground"
          style={{
            background: 'hsl(var(--chat-surface))',
            border: '1px solid hsl(var(--chat-border))',
            boxShadow: 'var(--chat-shadow-sm)',
          }}
        >
          {text}
        </div>
      </div>
    </motion.div>
  );
}

function UserBubble({ text }: { text: string }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, ease: 'easeOut' }}
      className="flex justify-end"
    >
      <div
        className="rounded-2xl px-4 py-2 text-sm text-white max-w-[75%]"
        style={{ background: 'hsl(var(--chat-accent))' }}
      >
        {text}
      </div>
    </motion.div>
  );
}

interface ChipRowProps {
  chips: ChipOption[];
  selectedValue: string | null;
  onSelect: (value: string, label: string) => void;
}

function ChipRow({ chips, selectedValue, onSelect }: ChipRowProps) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: 0.1 }}
      className="flex flex-wrap gap-2 pl-9"
    >
      {chips.map((chip) => {
        const selected = selectedValue === chip.value;
        return (
          <button
            key={chip.value}
            onClick={() => onSelect(chip.value, chip.label)}
            className={cn(
              'rounded-full px-3 py-1.5 text-sm transition-all cursor-pointer',
              selected
                ? 'text-white border-transparent'
                : 'text-foreground hover:border-[hsl(var(--chat-accent))] hover:bg-[hsl(var(--chat-accent-soft))]'
            )}
            style={{
              border: selected ? '1px solid transparent' : '1px solid hsl(var(--chat-border))',
              background: selected ? 'hsl(var(--chat-accent))' : undefined,
            }}
          >
            {chip.emoji && <span className="mr-1.5">{chip.emoji}</span>}
            {chip.label}
          </button>
        );
      })}
    </motion.div>
  );
}

interface InlineTextInputProps {
  onSubmit: (value: string) => void;
}

function InlineTextInput({ onSubmit }: InlineTextInputProps) {
  const [value, setValue] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setTimeout(() => inputRef.current?.focus(), 80);
  }, []);

  const handleSubmit = () => {
    const v = value.trim();
    if (!v) return;
    onSubmit(v);
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: 0.1 }}
      className="pl-9"
    >
      <div
        className="flex items-center gap-2 rounded-2xl px-4 py-2.5"
        style={{
          border: '1px solid hsl(var(--chat-accent))',
          background: 'hsl(var(--chat-surface))',
          boxShadow: 'var(--chat-shadow-sm)',
        }}
      >
        <input
          ref={inputRef}
          type="text"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') handleSubmit(); }}
          placeholder="Type your answer..."
          className="flex-1 bg-transparent text-sm outline-none"
          style={{ color: 'inherit' }}
        />
        <button
          onClick={handleSubmit}
          disabled={!value.trim()}
          className="flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center transition-opacity disabled:opacity-30"
          style={{
            background: 'hsl(var(--chat-accent))',
            cursor: value.trim() ? 'pointer' : 'default',
          }}
        >
          <ArrowUp className="h-3.5 w-3.5 text-white" />
        </button>
      </div>
    </motion.div>
  );
}

function ConnectButton({ opt, connected, connecting, onClick }: {
  opt: ConnectOption;
  connected: boolean;
  connecting: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      disabled={connected || connecting}
      className={cn(
        'flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-all',
        connected ? 'cursor-default' : connecting ? 'cursor-wait opacity-80' : 'cursor-pointer hover:opacity-90'
      )}
      style={{
        background: connected ? 'hsl(var(--chat-accent-soft))' : 'hsl(var(--chat-accent))',
        color: connected ? 'hsl(var(--chat-accent))' : 'white',
        border: connected ? '1px solid hsl(var(--chat-accent))' : 'none',
      }}
    >
      {connected ? (
        <Check className="h-3.5 w-3.5" />
      ) : connecting ? (
        <div className="h-3.5 w-3.5 rounded-full border-2 border-current border-t-transparent animate-spin" />
      ) : opt.iconPath ? (
        <img src={opt.iconPath} className="h-4 w-4 object-contain" style={{ filter: 'brightness(0) invert(1)' }} alt="" />
      ) : null}
      {connected ? `${opt.label} connected` : `Connect ${opt.label}`}
    </button>
  );
}

interface ConnectPanelProps {
  connects: ConnectOption[];
  connectedIds: string[];
  connectingId: string | null;
  multi: boolean;
  onConnect: (opt: ConnectOption) => void;
  onSkip: () => void;
}

function ConnectPanel({ connects, connectedIds, connectingId, multi, onConnect, onSkip }: ConnectPanelProps) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: 0.1 }}
      className="pl-9 flex flex-col gap-2"
    >
      <div className="flex flex-wrap gap-2">
        {connects.map((c) => (
          <ConnectButton
            key={c.id}
            opt={c}
            connected={connectedIds.includes(c.id)}
            connecting={connectingId === c.id}
            onClick={() => onConnect(c)}
          />
        ))}
      </div>
      <button
        onClick={onSkip}
        className="text-sm w-fit cursor-pointer hover:underline mt-1"
        style={{ color: 'hsl(var(--chat-muted))' }}
      >
        {multi && connectedIds.some((id) => connects.map((c) => c.id).includes(id))
          ? 'Continue →'
          : 'Skip for now →'}
      </button>
    </motion.div>
  );
}

function CompletionCard({ connectedCount, onEnter }: { connectedCount: number; onEnter: () => void }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: 0.15 }}
      className="pl-9"
    >
      <div
        className="rounded-2xl p-4 flex flex-col gap-3"
        style={{
          background: 'hsl(var(--chat-surface))',
          border: '1px solid hsl(var(--chat-border))',
        }}
      >
        <div className="flex flex-wrap gap-2">
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium"
            style={{ background: 'rgba(34,197,94,0.1)', color: 'rgb(22,163,74)' }}>
            <Check className="h-3 w-3" />
            {connectedCount} integration{connectedCount !== 1 ? 's' : ''} connected
          </span>
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium"
            style={{ background: 'rgba(201,160,122,0.12)', color: 'hsl(28,41%,50%)' }}>
            <Check className="h-3 w-3" />
            Reconciliation ready
          </span>
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium"
            style={{ background: 'rgba(201,160,122,0.12)', color: 'hsl(28,41%,50%)' }}>
            <Check className="h-3 w-3" />
            Invoice chasing on
          </span>
        </div>
        <button
          onClick={onEnter}
          className="rounded-xl px-5 py-2.5 text-sm font-semibold w-fit cursor-pointer hover:opacity-90 transition-opacity"
          style={{ background: 'hsl(var(--chat-accent))', color: 'white' }}
        >
          Enter workspace →
        </button>
      </div>
    </motion.div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export function OnboardingSetupPage() {
  const navigate = useNavigate();
  const { activeProfile } = useBusiness();

  const [currentStep, setCurrentStep] = useState(0);
  const [selectedWorkspace, setSelectedWorkspace] = useState<Workspace>('finance');
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [connectedIntegrations, setConnectedIntegrations] = useState<string[]>([]);
  const [connectingId, setConnectingId] = useState<string | null>(null);
  const [isTyping, setIsTyping] = useState(false);
  const [selectedChip, setSelectedChip] = useState<string | null>(null);
  const [showInput, setShowInput] = useState(false);
  const [isSkipping, setIsSkipping] = useState(false);
  const [bloomKey, setBloomKey] = useState(0);
  const [artifactVariant, setArtifactVariant] = useState<ArtifactVariant | null>(null);
  const [isExiting, setIsExiting] = useState(false);
  const [exitStatusIndex, setExitStatusIndex] = useState(-1);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  const steps = useMemo(() => buildSteps(selectedWorkspace), [selectedWorkspace]);
  const step = steps[currentStep] ?? DEFAULT_STEPS[currentStep];
  const totalSteps = steps.length;

  // Auto-scroll when messages change
  useEffect(() => {
    const el = messagesEndRef.current;
    if (el) {
      el.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isTyping, showInput]);

  // Push agent messages for the current step
  useEffect(() => {
    let cancelled = false;

    const run = async () => {
      const s = steps[currentStep] ?? DEFAULT_STEPS[currentStep];
      setIsTyping(true);
      setShowInput(false);
      setSelectedChip(null);
      setMessages((prev) => prev.filter((m) => !m.id.startsWith(`agent-${currentStep}-`)));

      await new Promise<void>((r) => setTimeout(r, 300));
      if (cancelled) return;

      for (let i = 0; i < s.agentMessages.length; i++) {
        setIsTyping(true);
        await new Promise<void>((r) => setTimeout(r, 600));
        if (cancelled) return;
        setIsTyping(false);
        setMessages((prev) => {
          const key = `agent-${currentStep}-${i}`;
          if (prev.some((m) => m.id.startsWith(key))) return prev;
          return [...prev, { id: `${key}-${Date.now()}`, role: 'agent' as const, text: s.agentMessages[i] }];
        });
        if (i < s.agentMessages.length - 1) {
          await new Promise<void>((r) => setTimeout(r, 400));
          if (cancelled) return;
        }
      }

      if (s.inputType === 'none') {
        await new Promise<void>((r) => setTimeout(r, 1500));
        if (cancelled) return;
        setCurrentStep((prev) => Math.min(prev + 1, steps.length - 1));
      } else {
        if (!cancelled) {
          setShowInput(true);
          // Complete step — bloom and show workspace-active card
          if (s.id === 'complete') {
            setBloomKey((k) => k + 1);
            setTimeout(() => setArtifactVariant('complete'), 650);
          }
        }
      }
    };

    void run();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentStep, steps]);

  const advanceStep = useCallback(() => {
    setCurrentStep((prev) => Math.min(prev + 1, steps.length - 1));
  }, [steps.length]);

  // OAuth success listener — handles both localStorage storage events (real Nango OAuth
  // callback via oauth-events.ts) and postMessage events (fallback / same-tab flows).
  useEffect(() => {
    const applyOAuthSuccess = (integrationId?: string) => {
      const stored = sessionStorage.getItem('onboarding_connecting');
      if (!stored) return;
      try {
        const { id, label } = JSON.parse(stored) as { id: string; label: string };
        if (integrationId && integrationId !== id) return;
        sessionStorage.removeItem('onboarding_connecting');
        setConnectedIntegrations((prev) => (prev.includes(id) ? prev : [...prev, id]));
        setMessages((prev) => [...prev, { id: `user-connect-${id}-${Date.now()}`, role: 'user' as const, text: `Connected ${label}` }]);
        setConnectingId(null);
        // Trigger bloom → artifact card sequence
        const variant = STEP_ARTIFACT[step.id];
        if (variant) {
          setBloomKey((k) => k + 1);
          setTimeout(() => setArtifactVariant(variant), 650);
        }
        if (step.inputType === 'connect') {
          setTimeout(() => setCurrentStep((s) => Math.min(s + 1, steps.length - 1)), 700);
        }
      } catch { /* ignore */ }
    };

    // 1) localStorage storage event — fired when the OAuth callback page calls publishOAuthEvent
    const onStorage = (e: StorageEvent) => {
      if (e.key !== OAUTH_EVENT_KEY) return;
      const event = readOAuthEvent(e.newValue);
      if (!event) return;
      if (!isFreshOAuthEvent(event)) return;
      const lastHandled = readLastHandledOAuthEventId();
      if (lastHandled === event.event_id) return; // already handled
      if (event.type !== 'OAUTH_SUCCESS') return;
      markOAuthEventHandled(event.event_id);
      applyOAuthSuccess(event.provider);
    };

    // 2) postMessage — same-tab / popup flows that postMessage back
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = (event.data || {}) as Record<string, unknown>;
      if (String(data.type || '') !== 'OAUTH_SUCCESS') return;
      applyOAuthSuccess(data.provider as string | undefined);
    };

    window.addEventListener('storage', onStorage);
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('message', onMessage);
    };
  }, [step.inputType]);

  const handleChipSelect = useCallback((value: string, label: string) => {
    setSelectedChip(value);
    setShowInput(false);
    setMessages((prev) => [
      ...prev,
      { id: `user-chip-${Date.now()}`, role: 'user', text: label },
    ]);
    // When the workspace step is answered, update the workspace so steps rebuild
    // before we advance — the next step will already be the right branch.
    if (step.id === 'workspace') {
      setSelectedWorkspace(value as Workspace);
    }
    setTimeout(() => {
      advanceStep();
    }, 400);
  }, [advanceStep, step.id]);

  const handleConnect = useCallback(async (opt: ConnectOption) => {
    if (connectedIntegrations.includes(opt.id) || connectingId === opt.id) return;
    setConnectingId(opt.id);

    const markConnected = (id: string, label: string) => {
      setConnectedIntegrations((prev) => (prev.includes(id) ? prev : [...prev, id]));
      setMessages((prev) => [...prev, { id: `user-connect-${id}-${Date.now()}`, role: 'user' as const, text: `Connected ${label}` }]);
      setConnectingId(null);
      // Trigger bloom → artifact card sequence
      const variant = STEP_ARTIFACT[step.id];
      if (variant) {
        setBloomKey((k) => k + 1);
        setTimeout(() => setArtifactVariant(variant), 650);
      }
      if (step.inputType === 'connect') {
        setTimeout(() => advanceStep(), 700);
      }
    };

    // Always simulate in onboarding — real OAuth is wired up post-setup by the BE team
    await new Promise<void>((r) => setTimeout(r, 800));
    markConnected(opt.id, opt.label);
    return;

    // eslint-disable-next-line no-unreachable
    const profileId = activeProfile?.id ?? '';
    if (!profileId) return;
    try {
      // Build the redirect URI that Nango will call back after OAuth.
      // Must match the pattern used by SetupFlowCards / IntegrationsPage.
      const currentPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      const callbackParams = new URLSearchParams({
        source: 'finance_oauth',
        business_profile_id: profileId,
        return_to: currentPath,
      });
      const redirectUri = `${window.location.origin}/integrations/callback?${callbackParams.toString()}`;

      let authUrl = '';
      if (opt.providerType === 'integration') {
        const res = await connectIntegrationViaCapability({
          provider: opt.providerKey,
          businessProfileId: profileId,
          redirectUri,
          opsDomain: 'finance',
        });
        authUrl = String(res.authUrl || '').trim();
      } else if (opt.providerType === 'mail') {
        const res = await connectMailOAuthViaCapability({
          provider: opt.providerKey as 'gmail' | 'outlook',
          businessProfileId: profileId,
          referrerUrl: currentPath,
          opsDomain: 'finance',
        });
        authUrl = String(res.authUrl || '').trim();
      } else if (opt.providerType === 'slack') {
        const res = await apiClient.post('/api/v1/agent-ping/channels/slack/install/start', {
          business_profile_id: profileId,
        });
        authUrl = String((res.data as Record<string, unknown>)?.auth_url || '').trim();
      } else {
        // simulated (WhatsApp, Telegram)
        await new Promise<void>((r) => setTimeout(r, 700));
        markConnected(opt.id, opt.label);
        return;
      }

      if (!authUrl) {
        // Backend returned no URL — treat as immediate success (e.g. already connected)
        markConnected(opt.id, opt.label);
        return;
      }

      // Store which integration is pending so the postMessage/storage callback can mark it connected
      sessionStorage.setItem('onboarding_connecting', JSON.stringify({ id: opt.id, label: opt.label }));
      const popup = window.open(authUrl, '_blank', 'popup=yes,width=720,height=840');
      if (!popup) {
        // Popup blocked — fall back to full redirect
        window.location.assign(authUrl);
      }
    } catch (err: unknown) {
      console.error('[Onboarding] OAuth connect failed:', err);
      setConnectingId(null);
    }
  }, [activeProfile?.id, connectingId, connectedIntegrations, step.inputType, advanceStep]);

  const handleSkip = useCallback(() => {
    setShowInput(false);
    advanceStep();
  }, [advanceStep]);

  const handleTextSend = useCallback((val: string) => {
    if (!val.trim()) return;
    setShowInput(false);
    setMessages((prev) => [...prev, { id: `user-text-${Date.now()}`, role: 'user' as const, text: val.trim() }]);
    setTimeout(() => {
      advanceStep();
    }, 400);
  }, [advanceStep]);

  const handleComplete = useCallback(async () => {
    // 1. Fire the API call in the background (don't await it blocking the animation)
    if (activeProfile?.id) {
      apiClient.post(`/api/v1/business-profiles/${activeProfile.id}/onboarding-complete`).catch(() => {});
    }

    // 2. Start the exit transition
    setIsExiting(true);

    // 3. Tick through status lines — 3 lines × ~550ms each
    for (let i = 0; i < 3; i++) {
      await new Promise<void>((r) => setTimeout(r, i === 0 ? 600 : 550));
      setExitStatusIndex(i);
    }

    // 4. Hold on "Ready." briefly then navigate
    await new Promise<void>((r) => setTimeout(r, 700));

    if (activeProfile?.id) {
      navigate(`/ops/${selectedWorkspace}`, { replace: true });
    }
    // Dev/preview mode: stay so the exit animation can be inspected
  }, [activeProfile, navigate, selectedWorkspace]);

  const handleSkipAll = useCallback(async () => {
    setIsSkipping(true);
    setMessages((prev) => [
      ...prev,
      { id: `skip-all-${Date.now()}`, role: 'user', text: 'Skipping setup...' },
    ]);
    await new Promise<void>((r) => setTimeout(r, 800));
    await handleComplete();
  }, [handleComplete]);

  // Step header dots
  const stepDots = Array.from({ length: totalSteps }, (_, i) => i);

  const exitLines = EXIT_STATUS_LINES[selectedWorkspace];

  return (
    <div className="finance-ops-theme h-[100dvh] w-full flex overflow-hidden">
      {/* Left panel — dark constellation */}
      <motion.div
        className="relative flex items-center justify-center overflow-hidden flex-shrink-0"
        style={{ background: '#0d0b09' }}
        animate={{ width: isExiting ? '100%' : '58%' }}
        transition={{ duration: 0.55, ease: [0.32, 0, 0.67, 0] }}
      >
        <IntegrationConstellation
          activeGroup={isExiting ? null : step.activeGroup}
          connectedIntegrations={connectedIntegrations}
          bloomKey={isExiting ? bloomKey + 99 : bloomKey}
          className="w-full h-full px-6"
        />

        {/* Artifact card */}
        <div className="absolute bottom-0 left-0 right-0 px-6 pb-7 pointer-events-none">
          <AnimatePresence mode="wait">
            {artifactVariant && !isExiting && (
              <ConstellationArtifact
                key={artifactVariant}
                variant={artifactVariant}
                workspace={selectedWorkspace as ArtifactWorkspace}
              />
            )}
          </AnimatePresence>
        </div>

        {/* Exit overlay — fades in once constellation is full-width */}
        <AnimatePresence>
          {isExiting && (
            <motion.div
              className="absolute inset-0 flex flex-col items-center justify-center gap-6"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.4, delay: 0.35 }}
            >
              {/* Workspace label */}
              <motion.p
                className="text-xs font-bold tracking-[0.18em] uppercase"
                style={{ color: 'rgba(201,160,122,0.6)' }}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35, delay: 0.5 }}
              >
                {selectedWorkspace} workspace
              </motion.p>

              {/* Status lines */}
              <div className="flex flex-col items-center gap-3">
                {exitLines.map((line, i) => (
                  <motion.div
                    key={i}
                    className="flex items-center gap-2.5"
                    initial={{ opacity: 0, y: 8 }}
                    animate={exitStatusIndex >= i ? { opacity: 1, y: 0 } : { opacity: 0, y: 8 }}
                    transition={{ duration: 0.3, ease: 'easeOut' }}
                  >
                    <motion.span
                      className="w-1.5 h-1.5 rounded-full flex-shrink-0"
                      style={{ background: i === exitLines.length - 1 ? '#22c55e' : '#c9a07a' }}
                      animate={exitStatusIndex >= i
                        ? { scale: [0, 1.3, 1], opacity: 1 }
                        : { scale: 0, opacity: 0 }}
                      transition={{ duration: 0.3, delay: 0.05 }}
                    />
                    <span
                      className="text-sm font-medium"
                      style={{
                        color: i === exitLines.length - 1
                          ? '#22c55e'
                          : 'rgba(255,255,255,0.75)',
                        fontWeight: i === exitLines.length - 1 ? 600 : 400,
                      }}
                    >
                      {line}
                    </span>
                  </motion.div>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>

      {/* Right panel — chat */}
      <motion.div
        className="context-studio flex flex-col overflow-hidden"
        style={{ background: 'hsl(var(--chat-bg))' }}
        animate={{ width: isExiting ? '0%' : '42%', opacity: isExiting ? 0 : 1 }}
        transition={{ duration: 0.45, ease: [0.32, 0, 0.67, 0] }}
      >
        {/* Header */}
        <div
          className="flex-shrink-0 flex items-center justify-between px-6 py-4"
          style={{ borderBottom: '1px solid hsl(var(--chat-border))' }}
        >
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-1.5">
              {stepDots.map((i) => {
                const active = i === currentStep;
                return (
                  <motion.span
                    key={i}
                    animate={{
                      width: active ? 24 : 6,
                      opacity: i <= currentStep ? 1 : 0.35,
                    }}
                    transition={{ duration: 0.25 }}
                    className="block h-1.5 rounded-full"
                    style={{
                      background: active ? 'hsl(var(--chat-accent))' : 'hsl(var(--chat-border))',
                      display: 'inline-block',
                    }}
                  />
                );
              })}
            </div>
            <span
              className="text-[10px] font-semibold tracking-widest uppercase"
              style={{ color: 'hsl(var(--chat-muted))' }}
            >
              {step.label}
            </span>
          </div>
          <button
            onClick={handleSkipAll}
            disabled={isSkipping}
            className="text-sm cursor-pointer hover:underline disabled:opacity-50"
            style={{ color: 'hsl(var(--chat-muted))' }}
          >
            Skip all →
          </button>
        </div>

        {/* Messages */}
        <div
          ref={scrollContainerRef}
          className="flex-1 overflow-y-auto px-6 py-5 flex flex-col gap-4"
        >
          <AnimatePresence initial={false}>
            {messages.map((msg) =>
              msg.role === 'agent' ? (
                <AgentBubble key={msg.id} text={msg.text} />
              ) : (
                <UserBubble key={msg.id} text={msg.text} />
              )
            )}
          </AnimatePresence>

          {/* Typing indicator */}
          <AnimatePresence>
            {isTyping && (
              <motion.div
                key="typing"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className="flex items-start gap-2.5"
              >
                <div
                  className="flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center"
                  style={{ background: 'hsl(var(--chat-accent-soft))' }}
                >
                  <Plus className="h-3.5 w-3.5" style={{ color: 'hsl(var(--chat-accent))' }} />
                </div>
                <TypingIndicator />
              </motion.div>
            )}
          </AnimatePresence>

          {/* Input controls — all inline in the message flow */}
          <AnimatePresence>
            {showInput && (
              <>
                {step.inputType === 'text' && (
                  <InlineTextInput
                    key={`text-${currentStep}`}
                    onSubmit={handleTextSend}
                  />
                )}

                {step.inputType === 'chips' && step.chips && (
                  <ChipRow
                    key="chips"
                    chips={step.chips}
                    selectedValue={selectedChip}
                    onSelect={handleChipSelect}
                  />
                )}

                {step.inputType === 'connect' && step.connects && (
                  <ConnectPanel
                    key="connect"
                    connects={step.connects}
                    connectedIds={connectedIntegrations}
                    connectingId={connectingId}
                    multi={false}
                    onConnect={handleConnect}
                    onSkip={handleSkip}
                  />
                )}

                {step.inputType === 'multi-connect' && step.connects && (
                  <ConnectPanel
                    key="multi-connect"
                    connects={step.connects}
                    connectedIds={connectedIntegrations}
                    connectingId={connectingId}
                    multi={true}
                    onConnect={handleConnect}
                    onSkip={handleSkip}
                  />
                )}

                {step.inputType === 'complete' && (
                  <CompletionCard
                    key="complete"
                    connectedCount={connectedIntegrations.length}
                    onEnter={handleComplete}
                  />
                )}
              </>
            )}
          </AnimatePresence>

          <div ref={messagesEndRef} />
        </div>

        {/* Footer */}
        <div
          className="flex-shrink-0 px-4 py-3 flex flex-col gap-2"
          style={{
            borderTop: '1px solid hsl(var(--chat-border))',
            background: 'hsl(var(--chat-surface))',
          }}
        >
          {/* Decorative input bar — always present for visual consistency */}
          <div className="flex items-center gap-2 opacity-40 pointer-events-none select-none">
            <span className="flex-1 text-sm" style={{ color: 'hsl(var(--chat-muted))' }}>
              Type a message...
            </span>
            <div
              className="flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center"
              style={{ background: 'hsl(var(--chat-accent))' }}
            >
              <ArrowUp className="h-4 w-4 text-white" />
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
