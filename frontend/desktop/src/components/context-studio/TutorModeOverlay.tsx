import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion, useMotionValue, useTransform, animate } from 'framer-motion';

import type { VoiceTutorState } from '@/lib/agent-session/agui-state';

type OverlayRect = {
  left: number;
  top: number;
  width: number;
  height: number;
};

function measureTarget(targetId: string | null | undefined, padding: number): OverlayRect | null {
  if (!targetId || typeof document === 'undefined') return null;
  const target = document.querySelector<HTMLElement>(`[data-tutor-target-id="${targetId}"]`);
  if (!target) return null;

  const targetRect = target.getBoundingClientRect();
  if (targetRect.width === 0 && targetRect.height === 0) return null;

  return {
    left: targetRect.left - padding,
    top: targetRect.top - padding,
    width: targetRect.width + padding * 2,
    height: targetRect.height + padding * 2,
  };
}

export function TutorModeOverlay({
  tutor,
  active,
  onDismiss,
}: {
  tutor: VoiceTutorState | null;
  active: boolean;
  onDismiss?: () => void;
}) {
  const [rect, setRect] = useState<OverlayRect | null>(null);
  const [faded, setFaded] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  const spotlightPadding = Math.max(8, tutor?.spotlightPadding ?? 14);
  const targetId = tutor?.targetId || null;
  const instruction = String(tutor?.instruction || '').trim();

  // Reset dismissed when target changes
  useEffect(() => {
    setDismissed(false);
  }, [targetId]);

  // ── Transient auto-hide: fade to 40% after 8s without targetId change ──
  useEffect(() => {
    setFaded(false);
    if (!active || !tutor?.visible || !targetId) return;

    const timerId = setTimeout(() => {
      setFaded(true);
    }, 8000);

    return () => clearTimeout(timerId);
  }, [active, tutor?.visible, targetId]);

  // ── Measure target rect ──
  useEffect(() => {
    if (!active || !tutor?.visible || !targetId || typeof document === 'undefined') {
      setRect(null);
      return;
    }

    let frameId = 0;
    let pollId: ReturnType<typeof setInterval> | null = null;

    const update = () => {
      frameId = 0;
      setRect(measureTarget(targetId, spotlightPadding));
    };
    const schedule = () => {
      if (frameId) return;
      frameId = window.requestAnimationFrame(update);
    };

    schedule();

    const target = document.querySelector<HTMLElement>(`[data-tutor-target-id="${targetId}"]`);
    const resizeObserver = new ResizeObserver(schedule);
    if (target) {
      resizeObserver.observe(target);
    }
    resizeObserver.observe(document.body);

    window.addEventListener('resize', schedule);
    window.addEventListener('scroll', schedule, true);

    // Poll to catch targets that mount after tutor state arrives, or re-layouts
    // triggered by off-screen work that don't fire resize/scroll.
    pollId = setInterval(schedule, 600);

    return () => {
      if (frameId) window.cancelAnimationFrame(frameId);
      if (pollId) clearInterval(pollId);
      resizeObserver.disconnect();
      window.removeEventListener('resize', schedule);
      window.removeEventListener('scroll', schedule, true);
    };
  }, [active, spotlightPadding, targetId, tutor?.visible]);

  const bubbleStyle = useMemo(() => {
    if (!rect) return null;
    const bubbleTop = Math.max(8, rect.top - 56);
    const bubbleLeft = Math.max(8, rect.left);
    return {
      top: bubbleTop,
      left: bubbleLeft,
      maxWidth: Math.min(360, rect.width + 160),
    };
  }, [rect]);

  const cursorPosition = useMemo(() => {
    if (!rect) return null;
    return {
      left: rect.left + rect.width - 20 + (tutor?.offsetX ?? 0),
      top: rect.top + rect.height - 20 + (tutor?.offsetY ?? 0),
    };
  }, [rect, tutor?.offsetX, tutor?.offsetY]);

  // ── Bezier arc cursor animation ──
  const t = useMotionValue(0);
  const prevPos = useRef<{ left: number; top: number } | null>(null);
  const arcRef = useRef({ x0: 0, y0: 0, cx: 0, cy: 0, x1: 0, y1: 0 });

  const cursorX = useTransform(t, (v) => {
    const { x0, cx, x1 } = arcRef.current;
    const inv = 1 - v;
    return inv * inv * x0 + 2 * inv * v * cx + v * v * x1;
  });
  const cursorY = useTransform(t, (v) => {
    const { y0, cy, y1 } = arcRef.current;
    const inv = 1 - v;
    return inv * inv * y0 + 2 * inv * v * cy + v * v * y1;
  });
  const cursorArcScale = useTransform(t, (v) => {
    // Grow to 1.15x at the apex (t=0.5), return to 1.0 at endpoints
    return 1 + 0.15 * Math.sin(v * Math.PI);
  });

  useEffect(() => {
    if (!cursorPosition) return;

    const prev = prevPos.current;

    // First mount: snap directly, no arc animation
    if (!prev) {
      prevPos.current = { left: cursorPosition.left, top: cursorPosition.top };
      arcRef.current = {
        x0: cursorPosition.left,
        y0: cursorPosition.top,
        cx: cursorPosition.left,
        cy: cursorPosition.top,
        x1: cursorPosition.left,
        y1: cursorPosition.top,
      };
      t.set(1);
      return;
    }

    const dx = cursorPosition.left - prev.left;
    const dy = cursorPosition.top - prev.top;
    const distance = Math.sqrt(dx * dx + dy * dy);

    // Skip micro-movements (< 1px) to avoid jittery arcs from polling
    if (distance < 1) return;

    const midX = (prev.left + cursorPosition.left) / 2;
    const midY = (prev.top + cursorPosition.top) / 2;
    const arcHeight = Math.min(distance * 0.2, 80);

    arcRef.current = {
      x0: prev.left,
      y0: prev.top,
      cx: midX,
      cy: midY - arcHeight,
      x1: cursorPosition.left,
      y1: cursorPosition.top,
    };

    const duration = Math.min(Math.max(distance / 800, 0.6), 1.4);

    t.set(0);
    animate(t, 1, { duration, ease: 'easeInOut' });

    prevPos.current = { left: cursorPosition.left, top: cursorPosition.top };
  }, [cursorPosition, t]);

  const handleBackdropClick = useCallback(() => {
    onDismiss?.();
  }, [onDismiss]);

  if (!active || !tutor?.visible || !rect || dismissed || typeof document === 'undefined') {
    return null;
  }

  const overlay = (
    <>
      {/* Non-interactive layer: spotlight + cursor (clicks pass through) */}
      <div
        className="pointer-events-none fixed inset-0 z-40 overflow-visible transition-opacity duration-700"
        style={{ opacity: faded ? 0.4 : 1 }}
      >
        <motion.div
          className="fixed rounded-[20px] border border-primary/60 bg-primary/10 shadow-[0_0_0_1px_rgba(201,160,122,0.18),0_18px_40px_-24px_rgba(0,0,0,0.45)]"
          animate={{
            left: rect.left,
            top: rect.top,
            width: rect.width,
            height: rect.height,
            opacity: [0.72, 1, 0.78],
            boxShadow: [
              '0 0 0 1px rgba(201,160,122,0.18), 0 18px 40px -24px rgba(0,0,0,0.45)',
              '0 0 0 1px rgba(201,160,122,0.28), 0 22px 48px -24px rgba(0,0,0,0.55)',
              '0 0 0 1px rgba(201,160,122,0.18), 0 18px 40px -24px rgba(0,0,0,0.45)',
            ],
          }}
          transition={{
            left: { type: 'spring', stiffness: 220, damping: 28 },
            top: { type: 'spring', stiffness: 220, damping: 28 },
            width: { type: 'spring', stiffness: 220, damping: 28 },
            height: { type: 'spring', stiffness: 220, damping: 28 },
            opacity: { duration: 1.8, repeat: Infinity, ease: 'easeInOut' },
            boxShadow: { duration: 1.8, repeat: Infinity, ease: 'easeInOut' },
          }}
        />

        {cursorPosition ? (
          <motion.div
            className="fixed"
            style={{
              left: cursorX,
              top: cursorY,
              scale: cursorArcScale,
              width: 28,
              height: 34,
            }}
          >
            <motion.div
              animate={{
                scale: tutor.action === 'click' ? [1, 0.92, 1.08, 1] : [1, 1.03, 1],
              }}
              transition={{
                scale: {
                  duration: tutor.action === 'click' ? 0.5 : 1.8,
                  repeat: Infinity,
                  ease: 'easeInOut',
                },
              }}
              style={{ filter: 'drop-shadow(0 4px 12px rgba(0,0,0,0.25))' }}
            >
              <svg width="28" height="34" viewBox="0 0 28 34" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path
                  d="M4 2L4 26L14 18L24 18L4 2Z"
                  fill="hsl(var(--primary, 28 41% 63%))"
                  stroke="white"
                  strokeWidth="2"
                  strokeLinejoin="round"
                />
              </svg>
            </motion.div>
            {tutor.action === 'click' ? (
              <motion.div
                className="absolute rounded-full border border-primary/40"
                style={{ left: 0, top: 14, width: 18, height: 18 }}
                animate={{ scale: [1, 2], opacity: [0.5, 0] }}
                transition={{ duration: 0.8, repeat: Infinity, ease: 'easeOut' }}
              />
            ) : null}
          </motion.div>
        ) : null}
      </div>

      {/* Interactive layer: instruction bubble + Skip (above everything, clickable) */}
      {bubbleStyle && instruction ? (
        <div
          className="fixed z-50 transition-opacity duration-700"
          style={{
            top: bubbleStyle.top,
            left: bubbleStyle.left,
            maxWidth: bubbleStyle.maxWidth,
            opacity: faded ? 0.4 : 1,
          }}
        >
          <div className="rounded-2xl border border-primary/40 bg-background/96 px-3 py-2 text-xs font-medium text-foreground shadow-[0_18px_40px_-24px_rgba(0,0,0,0.45)]">
            {instruction}
            {onDismiss ? (
              <div className="mt-1.5 flex gap-1.5">
                <button
                  className="cursor-pointer rounded-full border border-primary/30 bg-background px-2.5 py-0.5 text-[10px] font-medium text-foreground/80 shadow-sm transition-colors hover:bg-primary/10 active:scale-95"
                  onClick={(e) => {
                    e.stopPropagation();
                    setDismissed(true);
                    onDismiss?.();
                  }}
                  onPointerDown={(e) => e.stopPropagation()}
                  type="button"
                >
                  Skip
                </button>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </>
  );

  return createPortal(overlay, document.body);
}
