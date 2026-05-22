import React, { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';

export type ConstellationGroup = 'accounting' | 'banking' | 'email' | 'chase' | 'dev' | 'payments';

interface ConstellationProps {
  activeGroup?: ConstellationGroup | null;
  connectedIntegrations?: string[];
  /** Bump this number each time a new integration connects to trigger the bloom + outbound sequence. */
  bloomKey?: number;
  className?: string;
}

interface NodeDef {
  id: string;
  label: string;
  initials: string;
  group: ConstellationGroup;
  angleDeg: number;
  iconPath?: string;
  brandColor: string;
}

const NODES: NodeDef[] = [
  { id: 'whatsapp',   label: 'WhatsApp',   initials: 'WA', group: 'chase',      angleDeg: 0,   brandColor: '#25D366', iconPath: '/assets/integrations/whatsapp.svg' },
  { id: 'stripe',     label: 'Stripe',     initials: 'St', group: 'payments',   angleDeg: 30,  brandColor: '#635BFF', iconPath: '/assets/integrations/stripe.svg' },
  { id: 'github',     label: 'GitHub',     initials: 'GH', group: 'dev',        angleDeg: 60,  brandColor: '#ffffff', iconPath: '/assets/integrations/github.svg' },
  { id: 'linear',     label: 'Linear',     initials: 'Li', group: 'dev',        angleDeg: 90,  brandColor: '#5E6AD2', iconPath: '/assets/integrations/linear.svg' },
  { id: 'gmail',      label: 'Gmail',      initials: 'Gm', group: 'email',      angleDeg: 120, brandColor: '#EA4335', iconPath: '/assets/integrations/gmail.svg' },
  { id: 'outlook',    label: 'Outlook',    initials: 'OL', group: 'email',      angleDeg: 150, brandColor: '#0078D4', iconPath: '/assets/integrations/outlook.svg' },
  { id: 'telegram',   label: 'Telegram',   initials: 'TG', group: 'chase',      angleDeg: 180, brandColor: '#26A5E4', iconPath: '/assets/integrations/telegram.svg' },
  { id: 'slack',      label: 'Slack',      initials: 'Sl', group: 'chase',      angleDeg: 210, brandColor: '#4A154B', iconPath: '/assets/integrations/slack.svg' },
  { id: 'truelayer',  label: 'TrueLayer',  initials: 'TL', group: 'banking',    angleDeg: 240, brandColor: '#00C4B3', iconPath: '/assets/integrations/truelayer.png' },
  { id: 'xero',       label: 'Xero',       initials: 'Xe', group: 'accounting', angleDeg: 270, brandColor: '#1AB4D7', iconPath: '/assets/integrations/xero.svg' },
  { id: 'quickbooks', label: 'QuickBooks', initials: 'QB', group: 'accounting', angleDeg: 300, brandColor: '#2CA01C', iconPath: '/assets/integrations/quickbooks.svg' },
  { id: 'freeagent',  label: 'FreeAgent',  initials: 'FA', group: 'accounting', angleDeg: 330, brandColor: '#E8401C', iconPath: '/assets/integrations/free-agent.svg' },
];

const CX = 260;
const CY = 260;
const RADIUS = 185;

function angleToXY(deg: number): { x: number; y: number } {
  const rad = ((deg - 90) * Math.PI) / 180;
  return {
    x: CX + RADIUS * Math.cos(rad),
    y: CY + RADIUS * Math.sin(rad),
  };
}

// ─── Particle types ───────────────────────────────────────────────────────────

interface InboundParticle {
  id: string;
  fromX: number;
  fromY: number;
  delay: number;
}

interface OutboundParticle {
  id: string;
  toX: number;
  toY: number;
  delay: number;
}

function makeOutboundParticles(batchId: number, count = 8): OutboundParticle[] {
  const BASE_R = 140;
  return Array.from({ length: count }, (_, i) => {
    const baseDeg = (360 / count) * i;
    const jitter = (Math.random() - 0.5) * 28;
    const rad = ((baseDeg + jitter - 90) * Math.PI) / 180;
    return {
      id: `out-${batchId}-${i}`,
      toX: CX + BASE_R * Math.cos(rad),
      toY: CY + BASE_R * Math.sin(rad),
      delay: 0.045 * i,
    };
  });
}

// ─── Component ────────────────────────────────────────────────────────────────

export function IntegrationConstellation({
  activeGroup,
  connectedIntegrations = [],
  bloomKey,
  className,
}: ConstellationProps) {
  const [particles, setParticles] = useState<InboundParticle[]>([]);
  const [outboundParticles, setOutboundParticles] = useState<OutboundParticle[]>([]);
  const [bloomRingId, setBloomRingId] = useState<number | null>(null);
  const prevBloomKey = useRef<number | undefined>(undefined);

  // ── Continuous inbound particles from active/connected nodes ─────────────
  useEffect(() => {
    const spawnParticles = () => {
      const newParticles: InboundParticle[] = [];
      NODES.forEach((node) => {
        const isActive = activeGroup ? node.group === activeGroup : false;
        const isConnected = connectedIntegrations.includes(node.id);
        if (isActive || isConnected) {
          const pos = angleToXY(node.angleDeg);
          for (let i = 0; i < 2; i++) {
            newParticles.push({
              id: `${node.id}-${Date.now()}-${i}`,
              fromX: pos.x,
              fromY: pos.y,
              delay: i * 0.3,
            });
          }
        }
      });
      if (newParticles.length > 0) {
        setParticles((prev) => [...prev, ...newParticles]);
        setTimeout(() => {
          setParticles((prev) =>
            prev.filter((p) => !newParticles.some((np) => np.id === p.id))
          );
        }, 1600);
      }
    };

    spawnParticles();

    const hasActive = NODES.some(
      (n) => (activeGroup && n.group === activeGroup) || connectedIntegrations.includes(n.id)
    );
    if (!hasActive) return;

    const interval = setInterval(spawnParticles, 1500);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeGroup, connectedIntegrations.join(',')]);

  // ── Bloom sequence: ring expand + outbound particles ─────────────────────
  useEffect(() => {
    if (bloomKey === undefined || bloomKey === prevBloomKey.current) return;
    prevBloomKey.current = bloomKey;

    const batchId = bloomKey;

    // t=300ms → expanding bloom ring (uses AnimatePresence key cycling)
    const t1 = setTimeout(() => {
      setBloomRingId(batchId);
    }, 300);

    // t=420ms → outbound particle burst
    const t2 = setTimeout(() => {
      const next = makeOutboundParticles(batchId);
      setOutboundParticles((prev) => [...prev, ...next]);
      setTimeout(() => {
        setOutboundParticles((prev) => prev.filter((p) => !next.some((n) => n.id === p.id)));
      }, 1500);
    }, 420);

    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [bloomKey]);

  return (
    <div className={cn('relative flex flex-col items-center justify-center', className)}>
      <svg
        viewBox="0 0 520 520"
        style={{ width: '100%', height: 'auto', maxWidth: 'min(100%, 88dvh)' }}
        aria-hidden="true"
      >
        {/* ── Connection lines ────────────────────────────────────────────── */}
        {NODES.map((node) => {
          const pos = angleToXY(node.angleDeg);
          const isConnected = connectedIntegrations.includes(node.id);
          const isHighlighted = activeGroup ? node.group === activeGroup : false;
          const visible = isConnected || isHighlighted;
          return (
            <AnimatePresence key={`line-${node.id}`}>
              {visible && (
                <motion.line
                  key={`line-${node.id}-visible`}
                  x1={pos.x} y1={pos.y} x2={CX} y2={CY}
                  stroke="#c9a07a"
                  strokeOpacity={isConnected ? 0.5 : 0.35}
                  strokeWidth={1}
                  strokeDasharray={isConnected ? undefined : '4 4'}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1, strokeDashoffset: isConnected ? 0 : [0, -16] }}
                  exit={{ opacity: 0 }}
                  transition={
                    isHighlighted && !isConnected
                      ? { strokeDashoffset: { repeat: Infinity, duration: 0.8, ease: 'linear' }, opacity: { duration: 0.3 } }
                      : { duration: 0.4 }
                  }
                />
              )}
            </AnimatePresence>
          );
        })}

        {/* ── Inbound particles ───────────────────────────────────────────── */}
        <AnimatePresence>
          {particles.map((p) => (
            <motion.circle
              key={p.id}
              r={2.5}
              fill="#c9a07a"
              initial={{ cx: p.fromX, cy: p.fromY, opacity: 0 }}
              animate={{ cx: CX, cy: CY, opacity: [0, 0.9, 0] }}
              exit={{ opacity: 0 }}
              transition={{ duration: 1.4, ease: 'easeIn', delay: p.delay }}
            />
          ))}
        </AnimatePresence>

        {/* ── Outbound particles (from center after bloom) ─────────────────── */}
        <AnimatePresence>
          {outboundParticles.map((p) => (
            <motion.circle
              key={p.id}
              r={2}
              fill="#c9a07a"
              initial={{ cx: CX, cy: CY, opacity: 0 }}
              animate={{ cx: p.toX, cy: p.toY, opacity: [0, 0.75, 0] }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.85, ease: 'easeOut', delay: p.delay }}
            />
          ))}
        </AnimatePresence>

        {/* ── Integration nodes ────────────────────────────────────────────── */}
        {NODES.map((node) => {
          const pos = angleToXY(node.angleDeg);
          const isConnected = connectedIntegrations.includes(node.id);
          const isHighlighted = !isConnected && (activeGroup ? node.group === activeGroup : false);
          const opacity = isConnected || isHighlighted ? 1.0 : 0.35;

          return (
            <motion.g key={node.id} animate={{ opacity }} transition={{ duration: 0.4 }}>
              {/* Background rect */}
              <rect
                x={pos.x - 22} y={pos.y - 22}
                width={44} height={44} rx={12}
                fill="rgba(255,255,255,0.07)"
                stroke="rgba(255,255,255,0.10)"
                strokeWidth={1}
              />

              {/* Glow ring */}
              {(isHighlighted || isConnected) && (
                <motion.rect
                  x={pos.x - 22} y={pos.y - 22}
                  width={44} height={44} rx={12}
                  fill="none" stroke="#c9a07a" strokeWidth={1.5}
                  animate={isHighlighted ? { strokeOpacity: [0.3, 0.8, 0.3] } : { strokeOpacity: 0.7 }}
                  transition={
                    isHighlighted
                      ? { duration: 1.5, repeat: Infinity, ease: 'easeInOut' }
                      : { duration: 0.3 }
                  }
                />
              )}

              {/* Icon or initials */}
              {node.iconPath ? (
                <>
                  <rect
                    x={pos.x - 13} y={pos.y - 13}
                    width={26} height={26} rx={6}
                    fill="rgba(255,255,255,0.08)"
                  />
                  <image
                    href={node.iconPath}
                    x={pos.x - 11} y={pos.y - 11}
                    width={22} height={22}
                    preserveAspectRatio="xMidYMid meet"
                    style={{ opacity: isConnected || isHighlighted ? 1 : 0.55 }}
                  />
                </>
              ) : (
                <>
                  <rect
                    x={pos.x - 13} y={pos.y - 13}
                    width={26} height={26} rx={6}
                    fill={node.brandColor + '33'}
                  />
                  <text
                    x={pos.x} y={pos.y + 4}
                    textAnchor="middle" fontSize={10} fontWeight={600}
                    fill={node.brandColor} fontFamily="Manrope, sans-serif"
                  >
                    {node.initials}
                  </text>
                </>
              )}

              {/* Connected checkmark */}
              <AnimatePresence>
                {isConnected && (
                  <motion.g
                    key={`check-${node.id}`}
                    initial={{ scale: 0 }} animate={{ scale: 1 }} exit={{ scale: 0 }}
                    style={{ transformOrigin: `${pos.x + 16}px ${pos.y - 16}px` }}
                  >
                    <circle cx={pos.x + 16} cy={pos.y - 16} r={8} fill="#22c55e" />
                    <text
                      x={pos.x + 16} y={pos.y - 12}
                      textAnchor="middle" fontSize={9} fontWeight={700}
                      fill="white" fontFamily="Manrope, sans-serif"
                    >
                      ✓
                    </text>
                  </motion.g>
                )}
              </AnimatePresence>

              {/* Label */}
              <text
                x={pos.x} y={pos.y + 32}
                textAnchor="middle" fontSize={9}
                fill="rgba(255,255,255,0.45)"
                fontFamily="Manrope, sans-serif"
              >
                {node.label}
              </text>
            </motion.g>
          );
        })}

        {/* ── Center node ──────────────────────────────────────────────────── */}
        {/* Idle pulse ring */}
        <motion.circle
          cx={CX} cy={CY} r={26}
          fill="none" stroke="#c9a07a" strokeWidth={1.5}
          animate={{ r: [26, 30, 26], strokeOpacity: [0.5, 0.15, 0.5] }}
          transition={{ duration: 2.5, repeat: Infinity, ease: 'easeInOut' }}
        />
        {/* Disc */}
        <circle cx={CX} cy={CY} r={22} fill="#1a1512" stroke="#c9a07a" strokeWidth={1.5} strokeOpacity={0.6} />
        {/* Logo */}
        <image
          href="/icon-48.png"
          x={CX - 14} y={CY - 14}
          width={28} height={28}
          preserveAspectRatio="xMidYMid meet"
        />

        {/* ── Bloom ring — expands from center on connect, renders above logo ── */}
        <AnimatePresence>
          {bloomRingId !== null && (
            <motion.circle
              key={`bloom-${bloomRingId}`}
              cx={CX} cy={CY}
              fill="none" stroke="#c9a07a" strokeWidth={2.5}
              initial={{ r: 24, strokeOpacity: 0.85 }}
              animate={{ r: 95, strokeOpacity: 0 }}
              exit={{}}
              transition={{ duration: 0.75, ease: [0.2, 0, 0.4, 1] }}
              onAnimationComplete={() => setBloomRingId(null)}
            />
          )}
        </AnimatePresence>
      </svg>

      {/* Connected status pills — hidden once artifacts take over */}
      {connectedIntegrations.length > 0 && (
        <div className="absolute bottom-6 left-0 right-0 flex flex-wrap justify-center gap-2 px-6">
          <AnimatePresence>
            {connectedIntegrations.map((id) => {
              const node = NODES.find((n) => n.id === id);
              return node ? (
                <motion.div
                  key={id}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: 4 }}
                  className="flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium"
                  style={{
                    background: 'rgba(201,160,122,0.15)',
                    color: '#c9a07a',
                    border: '1px solid rgba(201,160,122,0.3)',
                  }}
                >
                  {node.iconPath ? <img src={node.iconPath} className="w-3 h-3 object-contain" alt="" /> : null}
                  {node.label}
                </motion.div>
              ) : null;
            })}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}
