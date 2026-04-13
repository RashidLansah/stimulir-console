import React, { useRef } from "react";
import { motion, useMotionValue, useTransform, PanInfo, AnimatePresence } from "framer-motion";
import { TaskCard, Task } from "./TaskCard";
import { Check, X, MessageSquare, SkipForward } from "lucide-react";

interface SwipeAreaProps {
  task: Task;
  onSwipe: (direction: "left" | "right" | "up" | "down") => void;
  onClick?: () => void;
  allowHorizontalSwipe?: boolean;
}

export function resolveSwipeDirection(
  info: Pick<PanInfo, "offset" | "velocity">,
  allowHorizontalSwipe: boolean,
  lockedAxis: "x" | "y" | null
): "left" | "right" | "up" | "down" | null {
  const threshold = 100;
  const { offset, velocity } = info;
  const absX = Math.abs(offset.x);
  const absY = Math.abs(offset.y);

  const horizontalDirection =
    offset.x > threshold || (offset.x > 50 && velocity.x > 500)
      ? "right"
      : offset.x < -threshold || (offset.x < -50 && velocity.x < -500)
        ? "left"
        : null;

  const verticalDirection =
    offset.y < -threshold || (offset.y < -50 && velocity.y < -500)
      ? "up"
      : offset.y > threshold || (offset.y > 50 && velocity.y > 500)
        ? "down"
        : null;

  if (!allowHorizontalSwipe) {
    return verticalDirection;
  }

  if (lockedAxis === "y") {
    return verticalDirection;
  }

  if (lockedAxis === "x") {
    return horizontalDirection;
  }

  if (absY > absX) {
    return verticalDirection ?? horizontalDirection;
  }

  return horizontalDirection ?? verticalDirection;
}

export function SwipeArea({ task, onSwipe, onClick, allowHorizontalSwipe = true }: SwipeAreaProps) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const rotate = useTransform(x, [-200, 200], [-15, 15]);
  const lockedAxisRef = useRef<"x" | "y" | null>(null);
  const suppressTapUntilRef = useRef(0);

  // Opacity for the card as it's being swiped
  const cardOpacity = useTransform(
    x,
    [-200, -100, 0, 100, 200],
    [0.5, 1, 1, 1, 0.5]
  );

  // Background overlay opacity based on swipe direction
  const approveOpacity = useTransform(x, [0, 100], [0, 1]);
  const rejectOpacity = useTransform(x, [-100, 0], [1, 0]);
  const skipOpacity = useTransform(y, [-100, 0], [1, 0]);
  const contextOpacity = useTransform(y, [0, 100], [0, 1]);

  const handleDragEnd = (event: MouseEvent | TouchEvent | PointerEvent, info: PanInfo) => {
    const direction = resolveSwipeDirection(info, allowHorizontalSwipe, lockedAxisRef.current);
    const movedEnoughForGesture = Math.abs(info.offset.x) > 12 || Math.abs(info.offset.y) > 12;
    if (movedEnoughForGesture) {
      suppressTapUntilRef.current = Date.now() + 250;
    }
    lockedAxisRef.current = null;
    if (direction) {
      onSwipe(direction);
    }
  };

  return (
    <div className="relative h-full w-full max-w-none flex items-center justify-center">
      {/* Swipe direction indicators (background) */}
      {allowHorizontalSwipe ? (
        <>
          <motion.div
            style={{ opacity: approveOpacity }}
            className="absolute inset-0 bg-green-500/20 rounded-3xl flex items-center justify-end pr-8 pointer-events-none"
          >
            <div className="bg-green-500 text-white p-4 rounded-full">
              <Check className="w-8 h-8" />
            </div>
          </motion.div>

          <motion.div
            style={{ opacity: rejectOpacity }}
            className="absolute inset-0 bg-red-500/20 rounded-3xl flex items-center justify-start pl-8 pointer-events-none"
          >
            <div className="bg-red-500 text-white p-4 rounded-full">
              <X className="w-8 h-8" />
            </div>
          </motion.div>
        </>
      ) : null}

      <motion.div
        style={{ opacity: skipOpacity }}
        className="absolute inset-0 bg-gray-500/20 rounded-3xl flex items-start justify-center pt-8 pointer-events-none"
      >
        <div className="bg-gray-500 text-white p-4 rounded-full">
          <SkipForward className="w-8 h-8" />
        </div>
      </motion.div>

      <motion.div
        style={{ opacity: contextOpacity }}
        className="absolute inset-0 rounded-3xl flex items-end justify-center pb-8 pointer-events-none bg-[hsl(var(--primary,28_41%_63%))]/15"
      >
        <div className="bg-[hsl(var(--primary,28_41%_63%))] text-white p-4 rounded-full shadow-sm">
          <MessageSquare className="w-8 h-8" />
        </div>
      </motion.div>

      {/* The draggable card */}
      <AnimatePresence mode="wait">
        <motion.div
          key={task.id}
          style={{ x, y, rotate, opacity: cardOpacity }}
          drag={allowHorizontalSwipe ? true : "y"}
          dragDirectionLock
          dragSnapToOrigin
          dragMomentum={false}
          onDragStart={() => {
            lockedAxisRef.current = null;
          }}
          onDirectionLock={(axis) => {
            lockedAxisRef.current = axis;
          }}
          onDragEnd={handleDragEnd}
          onTap={() => {
            if (Date.now() < suppressTapUntilRef.current) {
              return;
            }
            onClick?.();
          }}
          initial={{ scale: 0.95, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          exit={{ scale: 0.8, opacity: 0 }}
          transition={{ type: "spring", stiffness: 300, damping: 25 }}
          className="cursor-grab active:cursor-grabbing z-10 h-full min-h-0 w-full max-w-md touch-none"
          whileTap={{ scale: 1.02 }}
        >
          {/*
            In swipe mode we want drag to work consistently across the whole card.
            Some sub-sections of TaskCard are scrollable/clickable and can steal touch/pointer
            gestures (especially on mobile), making swipes feel "stiff" in parts of the card.
            Disabling pointer events on the card ensures the drag gesture is captured by the
            motion wrapper instead.
          */}
          <div className="pointer-events-none h-full min-h-0">
            <TaskCard task={task} className="max-w-none" />
          </div>

          {/* Swipe direction labels on the card */}
          {allowHorizontalSwipe ? (
            <>
              <motion.div
                style={{ opacity: approveOpacity, scale: approveOpacity }}
                className="absolute top-6 right-6 bg-green-500 text-white font-bold px-4 py-2 rounded-lg rotate-12 shadow-lg pointer-events-none"
              >
                APPROVE
              </motion.div>

              <motion.div
                style={{ opacity: rejectOpacity, scale: rejectOpacity }}
                className="absolute top-6 left-6 bg-red-500 text-white font-bold px-4 py-2 rounded-lg -rotate-12 shadow-lg pointer-events-none"
              >
                REJECT
              </motion.div>
            </>
          ) : null}

          <motion.div
            style={{ opacity: skipOpacity, scale: skipOpacity }}
            className="absolute bottom-6 left-1/2 -translate-x-1/2 bg-gray-500 text-white font-bold px-4 py-2 rounded-lg shadow-lg pointer-events-none"
          >
            SKIP
          </motion.div>

          <motion.div
            style={{ opacity: contextOpacity, scale: contextOpacity }}
            className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-[hsl(var(--primary,28_41%_63%))] text-white font-bold px-4 py-2 rounded-lg shadow-lg pointer-events-none"
          >
            CONTEXT
          </motion.div>
        </motion.div>
      </AnimatePresence>

      {/* Swipe hints (subtle arrows) */}
      <div className="absolute inset-0 pointer-events-none">
        {allowHorizontalSwipe ? (
          <>
            <div className="absolute left-2 top-1/2 -translate-y-1/2 text-red-300/50 text-2xl">←</div>
            <div className="absolute right-2 top-1/2 -translate-y-1/2 text-green-300/50 text-2xl">→</div>
          </>
        ) : null}
        <div className="absolute top-2 left-1/2 -translate-x-1/2 text-gray-300/50 text-2xl">↑</div>
        <div className="absolute bottom-2 left-1/2 -translate-x-1/2 text-[hsl(var(--primary,28_41%_63%))]/40 text-2xl">↓</div>
      </div>
    </div>
  );
}
