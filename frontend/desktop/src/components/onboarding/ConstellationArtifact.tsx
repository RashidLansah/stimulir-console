import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Check, Zap, Mail, MessageSquare, GitPullRequest, TriangleAlert, Rocket, TrendingUp } from 'lucide-react';

export type ArtifactVariant = 'accounting' | 'banking' | 'email' | 'chasing' | 'dev' | 'payments' | 'complete';
export type ArtifactWorkspace = 'finance' | 'engineering' | 'growth';

// ─── Shared primitives ────────────────────────────────────────────────────────

const MUTED = 'rgba(255,255,255,0.45)';
const SURFACE = 'rgba(255,255,255,0.04)';
const BORDER = 'rgba(201,160,122,0.22)';
const TAN = '#c9a07a';

function Badge({ color, label }: { color: string; label: string }) {
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 4,
        padding: '2px 8px',
        borderRadius: 20,
        fontSize: 11,
        fontWeight: 600,
        background: color + '1a',
        color,
        border: `1px solid ${color}33`,
        whiteSpace: 'nowrap' as const,
      }}
    >
      {label}
    </span>
  );
}

function Divider() {
  return <div style={{ height: 1, background: 'rgba(255,255,255,0.07)', margin: '4px 0' }} />;
}

function CardShell({ children, label }: { children: React.ReactNode; label: string }) {
  return (
    <div
      style={{
        background: SURFACE,
        border: `1px solid ${BORDER}`,
        borderRadius: 14,
        padding: '14px 16px',
        backdropFilter: 'blur(10px)',
        WebkitBackdropFilter: 'blur(10px)',
        display: 'flex',
        flexDirection: 'column' as const,
        gap: 10,
      }}
    >
      <span
        style={{
          fontSize: 10,
          fontWeight: 700,
          letterSpacing: '0.13em',
          textTransform: 'uppercase' as const,
          color: MUTED,
        }}
      >
        {label}
      </span>
      {children}
    </div>
  );
}

// ─── Accounting — auto-reconciled invoice ─────────────────────────────────────

function AccountingCard() {
  return (
    <CardShell label="Auto-reconciled">
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '8px 10px',
          borderRadius: 9,
          background: 'rgba(255,255,255,0.04)',
        }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span style={{ color: 'white', fontSize: 13, fontWeight: 500 }}>Acme Corp Ltd</span>
          <span style={{ color: MUTED, fontSize: 11 }}>INV-2847 · Net 30 · 14 May</span>
        </div>
        <span style={{ fontFamily: 'ui-monospace, monospace', color: TAN, fontSize: 14, fontWeight: 600 }}>
          £4,250.00
        </span>
      </div>
      <Divider />
      <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
        <div
          style={{
            width: 18,
            height: 18,
            borderRadius: '50%',
            background: '#22c55e',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            flexShrink: 0,
          }}
        >
          <Check style={{ width: 10, height: 10, color: 'white' }} />
        </div>
        <span style={{ color: MUTED, fontSize: 11 }}>
          Matched to Barclays transaction · 14 May
        </span>
      </div>
    </CardShell>
  );
}

// ─── Banking — live bank feed ─────────────────────────────────────────────────

const BANK_ROWS = [
  { label: 'Stripe payout',  cat: 'Revenue',        amount: '+£12,400', positive: true },
  { label: 'AWS Invoice',    cat: 'Infrastructure',  amount: '-£890',    positive: false },
  { label: 'Notion Pro',     cat: 'SaaS',            amount: '-£48',     positive: false },
];

function BankingCard() {
  return (
    <CardShell label="Bank feed live">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
        {BANK_ROWS.map((row) => (
          <div
            key={row.label}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '6px 10px',
              borderRadius: 8,
              background: 'rgba(255,255,255,0.03)',
            }}
          >
            <div style={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              <span style={{ color: 'rgba(255,255,255,0.85)', fontSize: 12, fontWeight: 500 }}>
                {row.label}
              </span>
              <span style={{ color: MUTED, fontSize: 11 }}>{row.cat}</span>
            </div>
            <span
              style={{
                fontFamily: 'ui-monospace, monospace',
                fontSize: 12,
                fontWeight: 600,
                color: row.positive ? '#22c55e' : 'rgba(255,255,255,0.5)',
              }}
            >
              {row.amount}
            </span>
          </div>
        ))}
      </div>
    </CardShell>
  );
}

// ─── Email — invoice detected in thread ──────────────────────────────────────

function EmailCard() {
  return (
    <CardShell label="Invoice detected">
      <div
        style={{
          display: 'flex',
          alignItems: 'flex-start',
          gap: 10,
          padding: '8px 10px',
          borderRadius: 9,
          background: 'rgba(255,255,255,0.04)',
        }}
      >
        <div
          style={{
            flexShrink: 0,
            width: 32,
            height: 32,
            borderRadius: 8,
            background: 'rgba(245,158,11,0.15)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <Mail style={{ width: 14, height: 14, color: '#f59e0b' }} />
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0, flex: 1 }}>
          <span
            style={{
              color: 'rgba(255,255,255,0.85)',
              fontSize: 12,
              fontWeight: 500,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            Invoice #INV-2891 from Design Co
          </span>
          <span style={{ color: MUTED, fontSize: 11 }}>billing@designco.io · 2h ago</span>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' as const, marginTop: 2 }}>
            <Badge color="#f59e0b" label="£6,500.00" />
            <Badge color="#22c55e" label="PDF attached" />
          </div>
        </div>
      </div>
    </CardShell>
  );
}

// ─── Chasing — automated chase dispatched ────────────────────────────────────

function ChasingCard() {
  return (
    <CardShell label="Chase dispatched">
      <div
        style={{
          display: 'flex',
          alignItems: 'flex-start',
          gap: 10,
          padding: '8px 10px',
          borderRadius: 9,
          background: 'rgba(255,255,255,0.04)',
        }}
      >
        <div
          style={{
            flexShrink: 0,
            width: 32,
            height: 32,
            borderRadius: 8,
            background: 'rgba(139,92,246,0.15)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <MessageSquare style={{ width: 14, height: 14, color: '#8b5cf6' }} />
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0, flex: 1 }}>
          <span style={{ color: 'rgba(255,255,255,0.85)', fontSize: 12, fontWeight: 500 }}>
            "Hi Sarah, just a reminder about INV-2791…"
          </span>
          <span style={{ color: MUTED, fontSize: 11 }}>Acme Corp · 14 days overdue</span>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' as const, marginTop: 2 }}>
            <Badge color="#8b5cf6" label="via Slack" />
            <span style={{ color: MUTED, fontSize: 11, alignSelf: 'center' }}>£4,250 outstanding</span>
          </div>
        </div>
      </div>
    </CardShell>
  );
}

// ─── Dev — PR / issue tracking connected ─────────────────────────────────────

const DEV_ROWS = [
  { label: 'Fix: null pointer on checkout', badge: 'P1 · Open',   color: '#ef4444' },
  { label: 'feat: add CSV export endpoint', badge: 'In Review',    color: '#f59e0b' },
  { label: 'chore: bump deps to 18.3',      badge: 'Merged',       color: '#22c55e' },
];

function DevCard() {
  return (
    <CardShell label="Issues synced">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
        {DEV_ROWS.map((row) => (
          <div
            key={row.label}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '6px 10px',
              borderRadius: 8,
              background: 'rgba(255,255,255,0.03)',
            }}
          >
            <span style={{ color: 'rgba(255,255,255,0.8)', fontSize: 12, fontWeight: 500, flex: 1, marginRight: 8, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' as const }}>
              {row.label}
            </span>
            <Badge color={row.color} label={row.badge} />
          </div>
        ))}
      </div>
    </CardShell>
  );
}

// ─── Payments — revenue signal ────────────────────────────────────────────────

const PAYMENT_ROWS = [
  { label: 'MRR',     value: '$24,800', delta: '+8.4%',  positive: true },
  { label: 'Churn',   value: '1.2%',    delta: '-0.3%',  positive: true },
  { label: 'New MRR', value: '$3,200',  delta: '+12.1%', positive: true },
];

function PaymentsCard() {
  return (
    <CardShell label="Revenue connected">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
        {PAYMENT_ROWS.map((row) => (
          <div
            key={row.label}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '6px 10px',
              borderRadius: 8,
              background: 'rgba(255,255,255,0.03)',
            }}
          >
            <span style={{ color: MUTED, fontSize: 12 }}>{row.label}</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontFamily: 'ui-monospace, monospace', color: 'rgba(255,255,255,0.85)', fontSize: 12, fontWeight: 600 }}>
                {row.value}
              </span>
              <span style={{ fontSize: 11, fontWeight: 600, color: '#22c55e' }}>{row.delta}</span>
            </div>
          </div>
        ))}
      </div>
    </CardShell>
  );
}

// ─── Complete — workspace-specific active capabilities ────────────────────────

const FINANCE_CHIPS: { label: string; color: string; Icon: React.ElementType }[] = [
  { label: 'Auto-reconcile',  color: '#22c55e', Icon: Check },
  { label: 'Bank feed',       color: '#3b82f6', Icon: Zap },
  { label: 'Invoice detect',  color: '#f59e0b', Icon: Mail },
  { label: 'Chase dispatch',  color: '#8b5cf6', Icon: MessageSquare },
];

const ENGINEERING_CHIPS: { label: string; color: string; Icon: React.ElementType }[] = [
  { label: 'PR tracking',    color: '#3b82f6', Icon: GitPullRequest },
  { label: 'Issue sync',     color: '#8b5cf6', Icon: Check },
  { label: 'CI/CD alerts',   color: '#f59e0b', Icon: TriangleAlert },
  { label: 'Deploy guard',   color: '#22c55e', Icon: Zap },
];

const GROWTH_CHIPS: { label: string; color: string; Icon: React.ElementType }[] = [
  { label: 'Revenue signals', color: '#22c55e', Icon: TrendingUp },
  { label: 'Lead tracking',   color: '#3b82f6', Icon: Check },
  { label: 'Outreach ready',  color: '#f59e0b', Icon: Rocket },
  { label: 'Churn alerts',    color: '#ef4444', Icon: TriangleAlert },
];

function CompleteCard({ workspace }: { workspace: ArtifactWorkspace }) {
  const chips =
    workspace === 'engineering' ? ENGINEERING_CHIPS :
    workspace === 'growth'      ? GROWTH_CHIPS :
    FINANCE_CHIPS;

  const wsLabel =
    workspace === 'engineering' ? 'Engineering' :
    workspace === 'growth'      ? 'Growth' :
    'Finance';

  return (
    <CardShell label={`${wsLabel} workspace active`}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
        {chips.map(({ label, color, Icon }) => (
          <div
            key={label}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 7,
              padding: '9px 10px',
              borderRadius: 9,
              background: color + '15',
              border: `1px solid ${color}30`,
            }}
          >
            <Icon style={{ width: 13, height: 13, color, flexShrink: 0 }} />
            <span style={{ color: 'rgba(255,255,255,0.8)', fontSize: 11, fontWeight: 500 }}>
              {label}
            </span>
          </div>
        ))}
      </div>
    </CardShell>
  );
}

// ─── Root export ──────────────────────────────────────────────────────────────

interface ConstellationArtifactProps {
  variant: ArtifactVariant;
  workspace?: ArtifactWorkspace;
}

export function ConstellationArtifact({ variant, workspace = 'finance' }: ConstellationArtifactProps) {
  const card =
    variant === 'accounting' ? <AccountingCard /> :
    variant === 'banking'    ? <BankingCard /> :
    variant === 'email'      ? <EmailCard /> :
    variant === 'chasing'    ? <ChasingCard /> :
    variant === 'dev'        ? <DevCard /> :
    variant === 'payments'   ? <PaymentsCard /> :
    /* complete */              <CompleteCard workspace={workspace} />;

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.88, y: 14 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.93, y: 8 }}
      transition={{ type: 'spring', stiffness: 340, damping: 28, mass: 0.9 }}
      style={{ width: '100%' }}
    >
      <motion.div
        animate={{ y: [0, -3, 0] }}
        transition={{ duration: 3.2, repeat: Infinity, ease: 'easeInOut' }}
      >
        {card}
      </motion.div>
    </motion.div>
  );
}
