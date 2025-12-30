# Stimulir Console: UX Design Specification

## Design Philosophy

Stimulir Console adopts a **swipe-first, verification-focused** interface inspired by Sorce's job application UX (see attached images). The core principle: **minimize cognitive load, maximize verification speed**.

**Design Inspiration:** The UX patterns are directly inspired by Sorce's mobile job application interface, featuring:
- Card-based task feeds (similar to job listings)
- Swipe gestures for quick decisions (approve/reject/skip/context)
- Bottom action bars with clear visual hierarchy
- Live status indicators and timestamps
- Clean, modern mobile-first design

**Theme Colors:**
- **Primary:** `#c9a07a` (tan/brown) - Main brand color, used for borders and accents
- **Accent:** `#FFC800` / `#FFB700` (yellow/orange) - Action buttons and highlights
- **Gradient:** `#f97316` (orange) - Interactive elements and FAB buttons
- **Logo Gradient:** Yellow → Green → Teal → Blue (represents growth and intelligence)

### Key Principles

1. **Swipe to Verify** - One gesture, one decision
2. **Context at a Glance** - All relevant info visible without drilling down
3. **Audit Trail** - Every action is replayable and auditable
4. **Progressive Disclosure** - Details available but not required
5. **Mobile-First** - Works beautifully on mobile, scales to desktop

## Sorce-Inspired Patterns

### Card-Based Feed
- **Visual Hierarchy:** Task type → Summary → Confidence → Actions
- **Color Coding:** Green (high confidence), Yellow (medium), Red (low confidence)
- **Quick Actions:** Swipe or tap buttons
- **Status Indicators:** Live badges, timestamps, priority flags

### Swipe Gestures
- **Right Swipe (✓):** Approve - Green checkmark animation
- **Left Swipe (✗):** Reject - Red X animation
- **Up Swipe (⏭):** Skip - Gray skip animation
- **Down Swipe (📝):** Request Context - Blue context icon

### Bottom Action Bar
- **Primary Actions:** Always visible, thumb-friendly
- **Badge Counts:** Show pending tasks, context requests
- **Active State:** Highlight current section

## Desktop Layout

### Main View

```
┌─────────────────────────────────────────────────────────────────┐
│  🟢 Stimulir Console                    🔍 [Search]  🔔  👤     │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────────┐  ┌────────────────────────────────────┐ │
│  │                  │  │  📋 Task Details                    │ │
│  │  📊 Task Feed    │  │                                     │ │
│  │                  │  │  Invoice: Booking.com              │ │
│  │  ┌────────────┐  │  │  Amount: £250.00                   │ │
│  │  │ 🟢 Invoice  │  │  │  Date: 2024-01-15                  │ │
│  │  │ Booking.com│  │  │                                     │ │
│  │  │ £250.00    │  │  │  Confidence: 92%                   │ │
│  │  │ 92% ✓      │  │  │                                     │ │
│  │  └────────────┘  │  │  ┌─────────────────────────────┐   │ │
│  │                  │  │  │  Related Context             │   │ │
│  │  ┌────────────┐  │  │  │  📧 Email: Purchase confirm  │   │ │
│  │  │ 🟡 Expense │  │  │  │  📅 Meeting: Vendor call    │   │ │
│  │  │ Taxi       │  │  │  │  💬 Slack: Approval thread  │   │ │
│  │  │ £45.00     │  │  │  └─────────────────────────────┘   │ │
│  │  │ 78% →      │  │  │                                     │ │
│  │  └────────────┘  │  │  [View Replay] [Request Context]    │ │
│  │                  │  │                                     │ │
│  │  ┌────────────┐  │  │                                     │ │
│  │  │ 🔴 Invoice │  │  │                                     │ │
│  │  │ Unknown    │  │  │                                     │ │
│  │  │ £1,200.00  │  │  │                                     │ │
│  │  │ 45% ⚠      │  │  │                                     │ │
│  │  └────────────┘  │  │                                     │ │
│  │                  │  │                                     │ │
│  │  [← → ↑ ↓]       │  │                                     │ │
│  │  Swipe Area      │  │                                     │ │
│  └──────────────────┘  └────────────────────────────────────┘ │
│                                                                 │
│  Filters: [All] [Pending] [Needs Context] [High Priority]     │
│  Stats: 23 pending | 5 needs context | 12 approved today      │
└─────────────────────────────────────────────────────────────────┘
```

### Session Replay View

```
┌─────────────────────────────────────────────────────────────────┐
│  ← Back to Feed    Session: Invoice Processing - Booking.com   │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  [◄◄] [◄] [▶] [▶▶]  [━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━] │  │
│  │  Timeline: 00:00 ──────────────────────────────── 02:34 │  │
│  └──────────────────────────────────────────────────────────┘  │
│                                                                 │
│  ┌──────────────────┐  ┌────────────────────────────────────┐ │
│  │                  │  │  Action Log                         │ │
│  │  Screenshot      │  │                                     │ │
│  │  Viewer          │  │  00:12 Navigate to booking.com      │ │
│  │                  │  │  00:45 Click "My Bookings"         │ │
│  │  [Screenshot]    │  │  01:23 Extract invoice data         │ │
│  │                  │  │  01:45 Fill form fields            │ │
│  │  ┌────────────┐  │  │  02:12 Submit invoice              │ │
│  │  │ [◄] [▶]    │  │  │                                     │ │
│  │  └────────────┘  │  │  Network Requests                  │ │
│  │                  │  │  • GET /api/bookings (200 OK)       │ │
│  │  Annotations:    │  │  • POST /api/invoices (201 Created)│ │
│  │  • Click here    │  │                                     │ │
│  │  • Form filled   │  │  Context Captured                  │ │
│  │  • Data extracted│  │  • Email: booking-confirm@...      │ │
│  │                  │  │  • Calendar: Vendor meeting        │ │
│  └──────────────────┘  └────────────────────────────────────┘ │
│                                                                 │
│  [Approve] [Reject] [Request Context]                          │
└─────────────────────────────────────────────────────────────────┘
```

## Mobile Layout

### Task Feed (Mobile)

```
┌─────────────────────────┐
│  Stimulir Console   🔔👤 │
├─────────────────────────┤
│  🔍 Search              │
│  [All] [Pending] [High] │
├─────────────────────────┤
│                         │
│  ┌───────────────────┐  │
│  │ 🟢 Invoice        │  │
│  │                   │  │
│  │ Booking.com       │  │
│  │ £250.00           │  │
│  │                   │  │
│  │ Confidence: 92%  │  │
│  │ 2 min ago         │  │
│  │                   │  │
│  │ [View Details]    │  │
│  └───────────────────┘  │
│         ↕ Swipe          │
│  ┌───────────────────┐  │
│  │ 🟡 Expense        │  │
│  │                   │  │
│  │ Taxi              │  │
│  │ £45.00            │  │
│  │                   │  │
│  │ Confidence: 78%  │  │
│  │ 5 min ago         │  │
│  └───────────────────┘  │
│                         │
│  ┌───────────────────┐ │
│  │ ✓    ✗    📝    ⏭ │ │
│  │ Approve Reject    │ │
│  │ Context  Skip     │ │
│  └───────────────────┘ │
│                         │
│  Feed | Replay | Context│
│  ─────┴────────┴────────│
└─────────────────────────┘
```

### Task Detail (Mobile)

```
┌─────────────────────────┐
│  ← Back                 │
├─────────────────────────┤
│                         │
│  Invoice Processing     │
│  Booking.com            │
│                         │
│  ┌───────────────────┐  │
│  │ Amount: £250.00   │  │
│  │ Date: 2024-01-15  │  │
│  │ Vendor: Booking   │  │
│  │ Category: Travel  │  │
│  │                   │  │
│  │ Confidence: 92%  │  │
│  └───────────────────┘  │
│                         │
│  Related Context        │
│  ┌───────────────────┐  │
│  │ 📧 Purchase email │  │
│  │ 📅 Meeting        │  │
│  │ 💬 Slack thread   │  │
│  └───────────────────┘  │
│                         │
│  [View Replay]          │
│                         │
│  ┌───────────────────┐  │
│  │ ✓    ✗    📝    ⏭ │  │
│  └───────────────────┘  │
│                         │
└─────────────────────────┘
```

## Component Specifications

### TaskCard Component

**Props:**
```typescript
interface TaskCardProps {
  task: Task;
  onSwipe: (direction: SwipeDirection) => void;
  onViewDetails: () => void;
  isSelected?: boolean;
}

interface Task {
  id: string;
  type: 'invoice' | 'expense' | 'reconciliation';
  summary: string;
  amount?: number;
  currency?: string;
  confidence: number;
  status: 'pending' | 'approved' | 'rejected';
  createdAt: Date;
  relatedContext?: ContextItem[];
}
```

**Visual States:**
- **Default:** White background, subtle shadow
- **Selected:** Green border, slight scale
- **Low Confidence:** Yellow accent border
- **High Confidence:** Green accent border
- **Needs Context:** Blue accent border

**Animations:**
- **Swipe:** Card follows finger/mouse, rotates slightly
- **Approve:** Green checkmark scales in, card slides right
- **Reject:** Red X scales in, card slides left
- **Hover:** Slight lift (desktop only)

### SwipeArea Component

**Desktop:**
- Mouse drag detection
- Trackpad swipe support
- Keyboard shortcuts
- Visual feedback (arrow indicators)

**Mobile:**
- Touch gesture detection
- Haptic feedback
- Momentum scrolling disabled during swipe
- Visual feedback (card follows finger)

**Implementation:**
```typescript
const SwipeArea = ({ onSwipe, children }) => {
  const handleSwipe = (direction: SwipeDirection) => {
    // Haptic feedback (mobile)
    if (isMobile) {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    }
    
    // Visual feedback
    animateCard(direction);
    
    // Callback
    onSwipe(direction);
  };
  
  // ... gesture handlers
};
```

### ReplayViewer Component

**Features:**
- Timeline scrubber (seekable)
- Screenshot gallery (thumbnails)
- Action log (scrollable)
- Network request inspector
- DOM snapshot viewer
- Context highlights

**Timeline:**
- Horizontal scrubber
- Keyframe markers (actions)
- Current position indicator
- Play/pause controls
- Speed control (0.5x, 1x, 2x)

**Screenshot Viewer:**
- Full-screen mode
- Zoom/pan
- Annotations overlay
- Before/after comparison

### ContextForm Component

**Fields:**
- Context type (email, calendar, manual, etc.)
- Description/notes
- Related entities
- Attachments
- Link to source

**Auto-complete:**
- Entity suggestions from HybrIE-Memory
- Historical patterns
- Related context from similar tasks

**Validation:**
- Required fields
- Format validation
- Duplicate detection

## Color Palette

### Brand Colors (Stimulir Theme)
- **Primary:** `#c9a07a` (tan/brown) - Main brand color
- **Accent:** `#FFC800` / `#FFB700` (yellow/orange) - Action buttons
- **Gradient:** `#f97316` (orange) - Interactive elements

### Action Colors
- **Green (Approve):** `#10B981` (Tailwind green-500)
- **Red (Reject):** `#EF4444` (Tailwind red-500)
- **Blue (Context):** `#3B82F6` (Tailwind blue-500)
- **Gray (Skip):** `#6B7280` (Tailwind gray-500)

### Confidence Indicators
- **High (90-100%):** Green `#10B981`
- **Medium (70-89%):** Yellow `#F59E0B`
- **Low (50-69%):** Orange `#F97316`
- **Very Low (<50%):** Red `#EF4444`

### Backgrounds
- **Card:** White `#FFFFFF`
- **Background:** Light gray `#F9FAFB` (light mode) / `#2b2220` (dark mode)
- **Selected:** Light green `#ECFDF5`
- **Hover:** Light tan `#F5F0EB` (matches brand color `#c9a07a`)
- **Border:** `#e8e0dc` (light mode) / `#3d3230` (dark mode)

## Typography

### Fonts
- **Primary:** Inter (system fallback: -apple-system, sans-serif)
- **Monospace:** JetBrains Mono (for code/logs)

### Sizes
- **Heading 1:** 24px / 32px line-height
- **Heading 2:** 20px / 28px line-height
- **Body:** 16px / 24px line-height
- **Small:** 14px / 20px line-height
- **Caption:** 12px / 16px line-height

## Spacing & Layout

### Grid System
- **Desktop:** 12-column grid, 24px gutters
- **Mobile:** Single column, 16px padding

### Spacing Scale
- **XS:** 4px
- **SM:** 8px
- **MD:** 16px
- **LG:** 24px
- **XL:** 32px
- **2XL:** 48px

## Animations

### Transitions
- **Default:** 200ms ease-in-out
- **Fast:** 100ms ease-out
- **Slow:** 300ms ease-in-out

### Key Animations
1. **Card Swipe:** 300ms spring animation
2. **Checkmark:** Scale 0 → 1, rotate 0 → 360deg
3. **Context Request:** Slide up from bottom
4. **Replay Timeline:** Smooth scrub with easing
5. **Notification:** Slide in from top-right

## Accessibility

### Keyboard Navigation
- **Tab:** Navigate between cards
- **Arrow Keys:** Swipe (→ approve, ← reject, ↑ skip, ↓ context)
- **Space:** Approve current card
- **X:** Reject current card
- **Enter:** View details
- **Escape:** Close modals

### Screen Reader Support
- ARIA labels on all interactive elements
- Live regions for status updates
- Semantic HTML structure
- Alt text for icons/images

### Visual Accessibility
- High contrast mode support
- Focus indicators
- Color-blind friendly palette
- Text size scaling

## Responsive Breakpoints

- **Mobile:** < 640px
- **Tablet:** 640px - 1024px
- **Desktop:** > 1024px

## Performance Targets

- **Initial Load:** < 2s
- **Task Card Render:** < 100ms
- **Swipe Response:** < 50ms
- **Replay Load:** < 3s
- **Context Query:** < 500ms

## Business Profile Integration

### Business Profile Context
- Each task card shows business profile indicators:
  - Business name/logo
  - Industry tags
  - Vendor relationship strength (if vendor is known)
  - Historical pattern matches
- Context suggestions filtered by business profile
- Profile evolves based on verification decisions

### Context Graph Evolution
- Visual indicators show how context graph has evolved:
  - New entities discovered
  - Relationship strength changes
  - Pattern recognition improvements
- Business profile editor allows manual profile updates
- Profile version history for audit

## User Flows

### Flow 1: Approve Invoice

```
1. User sees invoice card in feed (with business profile context)
2. Card shows vendor relationship strength from business profile
3. Swipes right (or clicks approve)
4. Card animates out (green checkmark)
5. Next card slides in
6. Notification: "Invoice approved"
7. Task marked as approved in backend
8. Business profile updated with verification pattern
9. Context graph evolves based on decision
```

### Flow 2: Request Context

```
1. User sees low-confidence task
2. Swipes down (or clicks context)
3. Context request modal opens
4. User fills form or selects from suggestions
5. Submits context
6. Task status updates to "context_provided"
7. Browser agent notified to retry
```

### Flow 3: View Replay

```
1. User clicks "View Replay" on task card
2. Replay viewer opens full-screen
3. Timeline loads with screenshots
4. User scrubs timeline
5. Screenshots update, action log highlights
6. User can approve/reject from replay view
```

## Design Assets Needed

- [ ] Icon set (approve, reject, context, skip)
- [ ] Illustration set (empty states, errors)
- [ ] Animation prototypes (swipe, checkmark)
- [ ] Logo variations
- [ ] Loading states
- [ ] Error states

## Tools & Libraries

- **UI Framework:** Radix UI (headless components)
- **Styling:** Tailwind CSS
- **Animations:** Framer Motion
- **Icons:** Lucide React
- **Charts:** Recharts (for stats)
- **Date/Time:** date-fns

