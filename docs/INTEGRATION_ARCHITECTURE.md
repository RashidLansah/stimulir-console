# Stimulir Integration Architecture

## Overview

This document defines the integration architecture between **Stimulir Console**, **Stimulir Browser Extension**, **HybrIE** (Inference Engine), and **HybrIE-Memory** (Knowledge Graph) for accounting workflow automation.

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           STIMULIR INTEGRATION ARCHITECTURE                          │
├─────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                      │
│  ┌────────────────────┐                              ┌────────────────────────────┐ │
│  │   ACCOUNTING SW    │                              │    STIMULIR BROWSER        │ │
│  │   (Xero/QB/Sage)   │                              │    EXTENSION               │ │
│  │                    │                              │                            │ │
│  │  New Transaction   │                              │  ┌──────────────────────┐  │ │
│  │  ─────────────────▶│                              │  │  BROWSER AGENT       │  │ │
│  └─────────┬──────────┘                              │  │  ─────────────────   │  │ │
│            │                                         │  │  • Tab Context       │  │ │
│            │ webhook/poll                            │  │  • DOM Observer      │  │ │
│            ▼                                         │  │  • Session Recorder  │  │ │
│  ┌────────────────────┐      shared account          │  │  • Context Extractor │  │ │
│  │  STIMULIR CONSOLE  │◀────────────────────────────▶│  └──────────────────────┘  │ │
│  │                    │      task subscription       │                            │ │
│  │  • Task Queue      │                              │  Observes:                 │ │
│  │  • Verification UI │                              │  • Gmail / Outlook         │ │
│  │  • Session Replay  │                              │  • Calendar                │ │
│  │  • Context Display │                              │  • Slack / Teams           │ │
│  └─────────┬──────────┘                              │  • Accounting Software     │ │
│            │                                         │  • Documents / Drive       │ │
│            │ query/store                             └────────────┬───────────────┘ │
│            ▼                                                      │                 │
│  ┌────────────────────────────────────────────────────────────────┴───────────────┐ │
│  │                           HYBRIE-MEMORY                                         │ │
│  │                       (Knowledge Graph / Context Store)                         │ │
│  │                                                                                 │ │
│  │  • Entity Graph (Vendors, Transactions, People, Projects)                      │ │
│  │  • Temporal Context (Emails, Meetings, Conversations)                          │ │
│  │  • Business Profile (Patterns, Workflows, Preferences)                         │ │
│  │  • Session Recordings (Screenshots, Actions, DOM Snapshots)                    │ │
│  └─────────────────────────────────────────────────┬───────────────────────────────┘ │
│                                                    │                                 │
│                                                    ▼                                 │
│  ┌─────────────────────────────────────────────────────────────────────────────────┐ │
│  │                                  HYBRIE                                          │ │
│  │                           (Inference Engine)                                     │ │
│  │                                                                                  │ │
│  │  • Confidence Scoring (Probabilistic + Deterministic)                           │ │
│  │  • Context Reasoning (Where to find context)                                    │ │
│  │  • Entity Resolution (Match vendors, categorize transactions)                   │ │
│  │  • Pattern Recognition (Historical patterns, anomaly detection)                 │ │
│  └─────────────────────────────────────────────────────────────────────────────────┘ │
│                                                                                      │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 1. API Contracts: Console ↔ Browser Extension

### 1.1 Shared Account Architecture

Console and Browser Extension communicate via **shared user account** and **task subscription model**:

```
┌─────────────────┐         ┌──────────────────┐         ┌─────────────────┐
│     CONSOLE     │         │   BACKEND API    │         │    BROWSER      │
│                 │         │   (PostgreSQL)   │         │   EXTENSION     │
│                 │         │                  │         │                 │
│  Create Task ──────────────▶ tasks table ◀──────────── Poll/Subscribe  │
│                 │         │                  │         │                 │
│  View Results ◀────────────── task_results ──────────▶ Post Results    │
│                 │         │                  │         │                 │
└─────────────────┘         └──────────────────┘         └─────────────────┘
```

### 1.2 Task Assignment API

**Endpoint:** `GET /api/v1/agent/tasks/pending`

Browser extension polls for tasks assigned to current user's business profile.

```typescript
// Request (Browser Extension → Console API)
GET /api/v1/agent/tasks/pending
Authorization: Bearer <shared_jwt_token>

// Response
{
  "tasks": [
    {
      "id": "uuid",
      "type": "context_search",
      "priority": "high",
      "created_at": "2024-01-15T10:30:00Z",
      "transaction": {
        "id": "txn_123",
        "vendor_name": "Amazon Web Services",
        "amount": 1247.83,
        "currency": "USD",
        "date": "2024-01-05",
        "description": "Cloud hosting services",
        "category_suggestion": "Infrastructure"
      },
      "search_hints": {
        "vendor_aliases": ["AWS", "Amazon Web Services", "amazon.com"],
        "date_range": {
          "start": "2023-12-01",
          "end": "2024-01-15"
        },
        "keywords": ["invoice", "receipt", "payment", "cloud"],
        "suggested_sources": ["gmail", "calendar", "aws_console"]
      },
      "business_profile": {
        "id": "bp_123",
        "known_vendors": ["AWS", "Google Cloud", "Stripe"],
        "email_domains": ["@company.com"],
        "calendar_ids": ["primary", "finance-team"]
      }
    }
  ]
}
```

### 1.3 Task Completion API

**Endpoint:** `POST /api/v1/agent/tasks/{task_id}/complete`

Browser extension posts results after context search.

```typescript
// Request (Browser Extension → Console API)
POST /api/v1/agent/tasks/{task_id}/complete
Authorization: Bearer <shared_jwt_token>

{
  "status": "completed" | "partial" | "no_context_found" | "error",
  "session_id": "session_uuid",
  "context_items": [
    {
      "type": "email",
      "source": "gmail",
      "title": "AWS Invoice - December 2023",
      "summary": "Invoice for EC2 and S3 usage",
      "url": "https://mail.google.com/mail/u/0/#inbox/abc123",
      "extracted_data": {
        "from": "billing@amazon.com",
        "date": "2024-01-02",
        "amount_mentioned": 1247.83,
        "invoice_number": "INV-2024-001234"
      },
      "relevance_score": 0.95,
      "screenshot_path": "sessions/session_uuid/screenshots/001.png"
    },
    {
      "type": "calendar",
      "source": "google_calendar",
      "title": "AWS Architecture Review",
      "summary": "Monthly review of cloud infrastructure with team",
      "url": "https://calendar.google.com/event/xyz",
      "extracted_data": {
        "date": "2023-12-15",
        "attendees": ["john@company.com", "sarah@company.com"],
        "description": "Review AWS spending and optimize costs"
      },
      "relevance_score": 0.72,
      "screenshot_path": null
    }
  ],
  "entities_discovered": [
    {
      "type": "vendor",
      "name": "Amazon Web Services",
      "aliases": ["AWS"],
      "attributes": {
        "billing_email": "billing@amazon.com",
        "account_id": "123456789012"
      }
    }
  ],
  "reasoning_trace": [
    {
      "step": 1,
      "action": "check_open_tabs",
      "reasoning": "Check if Gmail or AWS Console is already open",
      "result": "Gmail tab found, no AWS Console"
    },
    {
      "step": 2,
      "action": "search_gmail",
      "reasoning": "Search for emails from AWS or containing invoice keywords",
      "query": "from:amazon.com OR from:aws.amazon.com invoice",
      "result": "Found 3 relevant emails"
    },
    {
      "step": 3,
      "action": "extract_email_context",
      "reasoning": "Extract invoice details from most relevant email",
      "result": "Successfully extracted invoice INV-2024-001234"
    }
  ]
}
```

### 1.4 Real-Time Updates (WebSocket)

**Endpoint:** `ws://api/v1/agent/ws`

Bidirectional WebSocket for real-time task assignment and updates.

```typescript
// Console → Browser Extension (New Task)
{
  "type": "task_assigned",
  "task_id": "uuid",
  "priority": "high",
  "transaction": { ... }
}

// Browser Extension → Console (Progress Update)
{
  "type": "task_progress",
  "task_id": "uuid",
  "status": "searching",
  "current_action": "Searching Gmail for AWS invoices",
  "sources_checked": ["gmail"],
  "sources_remaining": ["calendar", "slack"]
}

// Browser Extension → Console (Context Found)
{
  "type": "context_found",
  "task_id": "uuid",
  "context_item": { ... },
  "session_id": "session_uuid"
}

// Console → Browser Extension (Cancel Task)
{
  "type": "task_cancelled",
  "task_id": "uuid",
  "reason": "User requested manual verification"
}
```

---

## 2. Event Schema for Context Capture

### 2.1 Broad Listening Events (Passive Capture)

Browser extension continuously observes and captures context events:

```typescript
// Base Event Structure
interface ContextEvent {
  id: string;                    // Unique event ID
  user_id: string;               // User who triggered event
  business_profile_id: string;   // Business context
  timestamp: string;             // ISO 8601 timestamp
  source: ContextSource;         // Where captured
  event_type: EventType;         // What happened
  data: EventData;               // Event-specific data
  entities: Entity[];            // Extracted entities
  session_id?: string;           // Recording session if active
}

type ContextSource = 
  | "gmail" 
  | "outlook" 
  | "google_calendar" 
  | "outlook_calendar"
  | "slack" 
  | "teams"
  | "xero" 
  | "quickbooks" 
  | "sage"
  | "google_drive"
  | "dropbox"
  | "notion"
  | "generic_webpage";

type EventType =
  | "email_opened"
  | "email_sent"
  | "calendar_event_viewed"
  | "calendar_event_created"
  | "message_sent"
  | "message_received"
  | "document_opened"
  | "invoice_viewed"
  | "payment_made"
  | "transaction_categorized"
  | "vendor_page_visited"
  | "form_submitted";
```

### 2.2 Email Context Event

```typescript
interface EmailContextEvent extends ContextEvent {
  source: "gmail" | "outlook";
  event_type: "email_opened" | "email_sent";
  data: {
    email_id: string;
    thread_id: string;
    subject: string;
    from: string;
    to: string[];
    cc?: string[];
    date: string;
    body_preview: string;          // First 500 chars
    attachments: Attachment[];
    labels?: string[];             // Gmail labels
    folder?: string;               // Outlook folder
    
    // Extracted financial signals
    amounts_mentioned: MoneyAmount[];
    dates_mentioned: string[];
    invoice_numbers?: string[];
    po_numbers?: string[];
  };
  entities: Array<{
    type: "vendor" | "person" | "project" | "amount";
    value: string;
    confidence: number;
  }>;
}

interface Attachment {
  name: string;
  type: string;
  size: number;
  url?: string;
}

interface MoneyAmount {
  value: number;
  currency: string;
  context: string;  // "total", "subtotal", "tax", "discount"
}
```

### 2.3 Calendar Context Event

```typescript
interface CalendarContextEvent extends ContextEvent {
  source: "google_calendar" | "outlook_calendar";
  event_type: "calendar_event_viewed" | "calendar_event_created";
  data: {
    event_id: string;
    title: string;
    description?: string;
    start_time: string;
    end_time: string;
    location?: string;
    attendees: Attendee[];
    recurrence?: string;
    
    // Extracted signals
    meeting_type?: "vendor_call" | "internal" | "client" | "unknown";
    vendors_mentioned: string[];
    amounts_mentioned: MoneyAmount[];
  };
  entities: Array<{
    type: "vendor" | "person" | "project";
    value: string;
    confidence: number;
  }>;
}

interface Attendee {
  email: string;
  name?: string;
  response_status: "accepted" | "declined" | "tentative" | "pending";
}
```

### 2.4 Accounting Software Event

```typescript
interface AccountingEvent extends ContextEvent {
  source: "xero" | "quickbooks" | "sage";
  event_type: "invoice_viewed" | "payment_made" | "transaction_categorized";
  data: {
    // Transaction data
    transaction_id: string;
    transaction_type: "invoice" | "bill" | "expense" | "payment" | "transfer";
    
    // Financial details
    amount: number;
    currency: string;
    date: string;
    due_date?: string;
    
    // Parties
    vendor_name?: string;
    vendor_id?: string;
    customer_name?: string;
    customer_id?: string;
    
    // Categorization
    account_code?: string;
    account_name?: string;
    category?: string;
    tax_rate?: string;
    
    // References
    reference_number?: string;
    invoice_number?: string;
    description?: string;
    line_items?: LineItem[];
  };
}

interface LineItem {
  description: string;
  quantity: number;
  unit_price: number;
  amount: number;
  account_code?: string;
  tax_rate?: string;
}
```

### 2.5 Slack/Teams Message Event

```typescript
interface MessageContextEvent extends ContextEvent {
  source: "slack" | "teams";
  event_type: "message_sent" | "message_received";
  data: {
    message_id: string;
    channel_id: string;
    channel_name: string;
    channel_type: "public" | "private" | "dm";
    sender: {
      id: string;
      name: string;
      email?: string;
    };
    text: string;
    timestamp: string;
    thread_ts?: string;          // Thread parent
    reactions?: Reaction[];
    
    // Extracted signals
    is_approval?: boolean;        // "approved", "LGTM", "go ahead"
    amounts_mentioned: MoneyAmount[];
    vendors_mentioned: string[];
  };
}

interface Reaction {
  name: string;                   // ":thumbsup:", ":white_check_mark:"
  users: string[];
  count: number;
}
```

---

## 3. Task Dispatch Protocol

### 3.1 Task Lifecycle

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                              TASK LIFECYCLE                                          │
├─────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                      │
│   TRANSACTION          CONSOLE                    BROWSER AGENT                      │
│   ───────────          ───────                    ─────────────                      │
│                                                                                      │
│   Bank feed ──────────▶ Create Task               Subscribe to tasks                │
│   webhook              (status: pending)          for user account                  │
│                              │                          │                           │
│                              ▼                          │                           │
│                        Query HybrIE-Memory              │                           │
│                        for existing context             │                           │
│                              │                          │                           │
│                              ▼                          │                           │
│                    ┌─── Has context? ───┐               │                           │
│                    │                    │               │                           │
│                   YES                   NO              │                           │
│                    │                    │               │                           │
│                    ▼                    ▼               │                           │
│              Score confidence     Dispatch to agent ────▶ Receive task              │
│              (may be enough)      (status: dispatched)        │                     │
│                    │                    │               │     │                     │
│                    ▼                    │               │     ▼                     │
│              Ready for human           │               │  Reason on where          │
│              verification              │               │  to find context          │
│                                        │               │     │                     │
│                                        │               │     ▼                     │
│                                        │               │  Execute search           │
│                                        │               │  (use tools/skills)       │
│                                        │               │     │                     │
│                                        │               │     ▼                     │
│                                        │               │  Record session           │
│                                        ◀──────────────────  │                      │
│                                   Context found              │                      │
│                                   (status: context_found)    │                      │
│                                        │                     │                      │
│                                        ▼                     │                      │
│                                   Store in HybrIE-Memory     │                      │
│                                        │                     │                      │
│                                        ▼                     │                      │
│                                   Score confidence           │                      │
│                                   via HybrIE                 │                      │
│                                        │                     │                      │
│                                        ▼                     │                      │
│                                   Update task                │                      │
│                                   (status: pending_review)   │                      │
│                                        │                     │                      │
│                                        ▼                     │                      │
│                                   Human verification         │                      │
│                                   in Console                 │                      │
│                                        │                     │                      │
│                                        ▼                     │                      │
│                                   Update business profile    │                      │
│                                   & entity graph             │                      │
│                                                                                      │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### 3.2 Task States

```typescript
enum TaskStatus {
  // Initial states
  PENDING = "pending",                    // Task created, checking existing context
  
  // Agent states
  DISPATCHED = "dispatched",              // Sent to browser agent
  AGENT_SEARCHING = "agent_searching",    // Agent actively searching
  AGENT_RETRY = "agent_retry",            // Agent retrying after partial failure
  
  // Context states
  CONTEXT_FOUND = "context_found",        // Agent found context
  PARTIAL_CONTEXT = "partial_context",    // Some context found, may need more
  NO_CONTEXT = "no_context",              // Agent couldn't find context
  
  // Review states
  PENDING_REVIEW = "pending_review",      // Ready for human verification
  NEEDS_CONTEXT = "needs_context",        // Human requested more context
  
  // Final states
  APPROVED = "approved",                  // Human approved
  REJECTED = "rejected",                  // Human rejected
  CANCELLED = "cancelled",                // Task cancelled
}
```

### 3.3 Agent Reasoning Protocol

The browser agent uses **tool-based reasoning** with pre-defined skills:

```typescript
interface AgentTask {
  id: string;
  transaction: TransactionData;
  search_hints: SearchHints;
  business_profile: BusinessProfile;
}

interface AgentToolkit {
  tools: Tool[];
}

interface Tool {
  name: string;
  description: string;
  parameters: ToolParameter[];
  execute: (params: any) => Promise<ToolResult>;
}

// Available tools for context search
const AGENT_TOOLS: Tool[] = [
  {
    name: "check_open_tabs",
    description: "Check if relevant tabs (Gmail, Calendar, etc.) are already open",
    parameters: [],
    // Returns list of open tabs with their URLs and titles
  },
  {
    name: "search_gmail",
    description: "Search Gmail for emails matching query",
    parameters: [
      { name: "query", type: "string", required: true },
      { name: "date_range", type: "DateRange", required: false },
    ],
    // Returns list of matching emails
  },
  {
    name: "search_calendar",
    description: "Search calendar for events matching criteria",
    parameters: [
      { name: "keywords", type: "string[]", required: true },
      { name: "date_range", type: "DateRange", required: true },
      { name: "attendees", type: "string[]", required: false },
    ],
    // Returns list of matching events
  },
  {
    name: "search_slack",
    description: "Search Slack for messages mentioning keywords",
    parameters: [
      { name: "query", type: "string", required: true },
      { name: "channels", type: "string[]", required: false },
      { name: "date_range", type: "DateRange", required: false },
    ],
    // Returns list of matching messages
  },
  {
    name: "navigate_to_vendor",
    description: "Navigate to vendor's website/portal to find invoice",
    parameters: [
      { name: "vendor_url", type: "string", required: true },
      { name: "credentials_key", type: "string", required: false },
    ],
    // Navigates and returns page content
  },
  {
    name: "extract_page_content",
    description: "Extract structured data from current page",
    parameters: [
      { name: "content_type", type: "string", required: true }, // "invoice", "receipt", "email"
    ],
    // Returns extracted data
  },
  {
    name: "take_screenshot",
    description: "Take screenshot of current page or element",
    parameters: [
      { name: "selector", type: "string", required: false },
      { name: "full_page", type: "boolean", required: false },
    ],
    // Returns screenshot path
  },
];
```

### 3.4 Agent Reasoning Flow

```typescript
interface AgentReasoningStep {
  step_number: number;
  thought: string;           // Agent's reasoning
  action: string;            // Tool to use
  action_input: any;         // Tool parameters
  observation: string;       // Tool result
  is_final: boolean;         // Is this the final answer?
}

// Example reasoning trace
const EXAMPLE_REASONING: AgentReasoningStep[] = [
  {
    step_number: 1,
    thought: "I need to find context for an AWS invoice of $1,247.83 dated 2024-01-05. Let me first check if Gmail is already open.",
    action: "check_open_tabs",
    action_input: {},
    observation: "Found open tabs: Gmail (inbox), Google Calendar, Xero",
    is_final: false,
  },
  {
    step_number: 2,
    thought: "Gmail is open. I'll search for emails from AWS or Amazon containing invoice keywords around the transaction date.",
    action: "search_gmail",
    action_input: {
      query: "from:(amazon.com OR aws.amazon.com) (invoice OR receipt OR billing)",
      date_range: { start: "2023-12-01", end: "2024-01-15" }
    },
    observation: "Found 3 emails: [1] 'AWS Invoice - December 2023' from billing@amazon.com, [2] 'Your AWS payment is confirmed', [3] 'AWS Support Case Update'",
    is_final: false,
  },
  {
    step_number: 3,
    thought: "The first email looks most relevant - it's an invoice for December which matches our transaction. Let me extract the content.",
    action: "extract_page_content",
    action_input: { content_type: "email", email_id: "email_1" },
    observation: "Extracted: Invoice INV-2024-001234, Amount: $1,247.83, Period: Dec 2023, Services: EC2, S3, CloudFront",
    is_final: false,
  },
  {
    step_number: 4,
    thought: "Perfect match! The invoice amount ($1,247.83) matches the transaction exactly. Let me also check calendar for any related meetings that provide business context.",
    action: "search_calendar",
    action_input: {
      keywords: ["AWS", "cloud", "infrastructure"],
      date_range: { start: "2023-11-01", end: "2024-01-15" }
    },
    observation: "Found 1 event: 'AWS Architecture Review' on 2023-12-15 with John, Sarah. Description: 'Monthly review of cloud infrastructure'",
    is_final: false,
  },
  {
    step_number: 5,
    thought: "I have strong context: the invoice email matches the transaction exactly, and there's a related meeting showing this is a known, recurring infrastructure expense. This should provide high confidence for verification.",
    action: "complete_task",
    action_input: {
      status: "completed",
      context_items: [
        { type: "email", title: "AWS Invoice - December 2023", ... },
        { type: "calendar", title: "AWS Architecture Review", ... }
      ],
      confidence_factors: {
        amount_match: true,
        vendor_match: true,
        date_proximity: true,
        historical_pattern: true
      }
    },
    observation: "Task completed successfully with 2 context items",
    is_final: true,
  },
];
```

---

## 4. Confidence Scoring Algorithm

### 4.1 Hybrid Confidence Model

Confidence scoring combines **probabilistic** and **deterministic** approaches:

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           CONFIDENCE SCORING MODEL                                   │
├─────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                      │
│                              INPUT FEATURES                                          │
│                              ──────────────                                          │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │  Transaction: amount, vendor, date, description, category                    │   │
│   │  Context: emails, calendar, messages, documents                              │   │
│   │  History: past transactions, verification patterns, vendor relationships     │   │
│   │  Entities: knowledge graph connections, entity evolution                     │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│                                       │                                              │
│                                       ▼                                              │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                        PROBABILISTIC SCORING                                 │   │
│   │                        ────────────────────                                  │   │
│   │                                                                              │   │
│   │   ┌───────────────────┐  ┌───────────────────┐  ┌───────────────────┐      │   │
│   │   │  SOFTMAX LOSS     │  │  BAYESIAN         │  │  LLM-AS-JUDGE     │      │   │
│   │   │  PREDICTION       │  │  INFERENCE        │  │                   │      │   │
│   │   │                   │  │                   │  │                   │      │   │
│   │   │  Neural network   │  │  Prior: historical│  │  "Given this      │      │   │
│   │   │  trained on       │  │  approval rates   │  │  context, how     │      │   │
│   │   │  past verifications│  │                   │  │  confident are    │      │   │
│   │   │                   │  │  Likelihood:      │  │  you this is      │      │   │
│   │   │  Output: P(approve)│  │  context match   │  │  correct?"        │      │   │
│   │   │          P(reject) │  │                   │  │                   │      │   │
│   │   │          P(context)│  │  Posterior:      │  │  Output: 0-100    │      │   │
│   │   │                   │  │  P(approve|data) │  │  with reasoning   │      │   │
│   │   └───────┬───────────┘  └───────┬───────────┘  └───────┬───────────┘      │   │
│   │           │                      │                      │                   │   │
│   │           └──────────────────────┼──────────────────────┘                   │   │
│   │                                  │                                          │   │
│   │                                  ▼                                          │   │
│   │                    ┌─────────────────────────┐                              │   │
│   │                    │  ENSEMBLE COMBINATION   │                              │   │
│   │                    │                         │                              │   │
│   │                    │  prob_score = weighted  │                              │   │
│   │                    │    average of 3 models  │                              │   │
│   │                    └────────────┬────────────┘                              │   │
│   │                                 │                                           │   │
│   └─────────────────────────────────┼───────────────────────────────────────────┘   │
│                                     │                                                │
│                                     ▼                                                │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                        DETERMINISTIC GUARDRAILS                              │   │
│   │                        ───────────────────────                               │   │
│   │                                                                              │   │
│   │   Rule-based checks that can OVERRIDE or ADJUST probabilistic score:        │   │
│   │                                                                              │   │
│   │   ┌─────────────────────────────────────────────────────────────────────┐   │   │
│   │   │  HARD RULES (Override)                                               │   │   │
│   │   │  ─────────────────────                                               │   │   │
│   │   │  • Amount > threshold without approval chain → MAX 50%               │   │   │
│   │   │  • New vendor (never seen before) → MAX 70%                          │   │   │
│   │   │  • Missing required context (e.g., receipt for expense) → MAX 60%   │   │   │
│   │   │  • Duplicate transaction detected → FLAG + MAX 30%                   │   │   │
│   │   │  • Vendor on watchlist → FLAG + MAX 40%                              │   │   │
│   │   └─────────────────────────────────────────────────────────────────────┘   │   │
│   │                                                                              │   │
│   │   ┌─────────────────────────────────────────────────────────────────────┐   │   │
│   │   │  SOFT RULES (Adjust)                                                 │   │   │
│   │   │  ────────────────────                                                │   │   │
│   │   │  • Exact amount match in email → +15%                                │   │   │
│   │   │  • Vendor relationship strength > 0.8 → +10%                         │   │   │
│   │   │  • Context from multiple sources → +5% per source                    │   │   │
│   │   │  • Within expected date range → +5%                                  │   │   │
│   │   │  • Matches historical pattern → +10%                                 │   │   │
│   │   └─────────────────────────────────────────────────────────────────────┘   │   │
│   │                                                                              │   │
│   └──────────────────────────────────────────────────────────────────────────────┘   │
│                                     │                                                │
│                                     ▼                                                │
│                    ┌─────────────────────────────┐                                   │
│                    │      FINAL CONFIDENCE       │                                   │
│                    │                             │                                   │
│                    │  final_score = clamp(       │                                   │
│                    │    apply_rules(prob_score), │                                   │
│                    │    0, 100                   │                                   │
│                    │  )                          │                                   │
│                    │                             │                                   │
│                    │  Output: 0-100 + flags      │                                   │
│                    └─────────────────────────────┘                                   │
│                                                                                      │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### 4.2 Confidence Score Structure

```typescript
interface ConfidenceScore {
  // Final score
  score: number;                  // 0-100
  
  // Component scores
  components: {
    softmax_prediction: number;   // Neural network score
    bayesian_posterior: number;   // Bayesian inference score
    llm_judge_score: number;      // LLM evaluation score
    ensemble_score: number;       // Combined probabilistic score
  };
  
  // Adjustments applied
  adjustments: Adjustment[];
  
  // Flags raised
  flags: Flag[];
  
  // Explanation
  explanation: string;            // Human-readable explanation
  
  // Factors that contributed
  factors: ConfidenceFactor[];
}

interface Adjustment {
  rule: string;
  type: "boost" | "penalty" | "cap";
  value: number;
  reason: string;
}

interface Flag {
  type: "duplicate" | "new_vendor" | "high_amount" | "missing_context" | "watchlist";
  severity: "info" | "warning" | "critical";
  message: string;
}

interface ConfidenceFactor {
  name: string;
  value: boolean | number | string;
  impact: "positive" | "negative" | "neutral";
  weight: number;
}
```

### 4.3 HybrIE Scoring API

```typescript
// Request to HybrIE for confidence scoring
interface ScoreRequest {
  transaction: {
    id: string;
    vendor_name: string;
    amount: number;
    currency: string;
    date: string;
    description: string;
    category?: string;
  };
  context_items: ContextItem[];
  business_profile_id: string;
  historical_patterns?: HistoricalPattern[];
}

// Response from HybrIE
interface ScoreResponse {
  confidence: ConfidenceScore;
  suggested_action: "approve" | "reject" | "review" | "request_context";
  suggested_category?: string;
  entity_mappings: EntityMapping[];
}
```

---

## 5. Session Replay Data Model

### 5.1 Session Structure

```typescript
interface BrowserSession {
  id: string;
  user_id: string;
  business_profile_id: string;
  task_id?: string;              // If triggered by task
  
  // Timing
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  
  // Recording settings
  recording_trigger: "task_dispatch" | "manual" | "always_on";
  
  // Content
  actions: BrowserAction[];
  screenshots: Screenshot[];
  dom_snapshots: DOMSnapshot[];
  network_requests: NetworkRequest[];
  console_logs: ConsoleLog[];
  
  // Context extracted during session
  context_extracted: ContextItem[];
  
  // Agent reasoning (if agent-driven)
  reasoning_trace?: AgentReasoningStep[];
  
  // Metadata
  browser_info: BrowserInfo;
  tabs_involved: TabInfo[];
}
```

### 5.2 Browser Action Model

```typescript
interface BrowserAction {
  id: string;
  session_id: string;
  sequence_number: number;       // Order in session
  timestamp: string;
  
  // Action details
  action_type: ActionType;
  target: ActionTarget;
  value?: string;                // For input actions
  
  // State
  url: string;
  page_title: string;
  
  // References
  screenshot_id?: string;
  dom_snapshot_id?: string;
  
  // Agent context (if agent-driven)
  agent_reasoning?: string;
  tool_used?: string;
}

type ActionType = 
  | "navigate"
  | "click"
  | "input"
  | "scroll"
  | "select"
  | "hover"
  | "submit"
  | "extract"
  | "screenshot"
  | "wait";

interface ActionTarget {
  selector?: string;             // CSS selector
  xpath?: string;                // XPath
  text?: string;                 // Text content
  element_type?: string;         // button, input, link, etc.
  coordinates?: { x: number; y: number };
  bounding_box?: BoundingBox;
}
```

### 5.3 Screenshot Model

```typescript
interface Screenshot {
  id: string;
  session_id: string;
  action_id?: string;            // Action that triggered screenshot
  timestamp: string;
  
  // Image data
  storage_path: string;          // Path in HybrIE-Memory or S3
  thumbnail_path?: string;
  
  // Dimensions
  width: number;
  height: number;
  
  // Context
  url: string;
  page_title: string;
  
  // Annotations
  annotations?: Annotation[];
  
  // Highlights (for context extraction)
  highlights?: Highlight[];
}

interface Annotation {
  type: "click" | "input" | "highlight" | "arrow" | "text";
  position: { x: number; y: number };
  content?: string;
  color?: string;
}

interface Highlight {
  bounding_box: BoundingBox;
  type: "extracted_data" | "relevant_text" | "action_target";
  label?: string;
  extracted_value?: string;
}

interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
}
```

### 5.4 DOM Snapshot Model

```typescript
interface DOMSnapshot {
  id: string;
  session_id: string;
  action_id?: string;
  timestamp: string;
  
  // Page state
  url: string;
  page_title: string;
  
  // DOM content
  html: string;                  // Serialized HTML (may be compressed)
  serialization_format: "html" | "mhtml" | "json_dom";
  compressed: boolean;
  
  // Storage
  storage_path: string;
  size_bytes: number;
}
```

### 5.5 Network Request Model

```typescript
interface NetworkRequest {
  id: string;
  session_id: string;
  timestamp: string;
  
  // Request
  method: string;
  url: string;
  request_headers: Record<string, string>;
  request_body?: string;
  
  // Response
  status_code: number;
  response_headers: Record<string, string>;
  response_body?: string;        // May be truncated for large responses
  response_size: number;
  
  // Timing
  duration_ms: number;
  
  // Classification
  resource_type: "document" | "script" | "stylesheet" | "image" | "xhr" | "fetch" | "websocket" | "other";
  
  // Relevance (for context)
  is_relevant: boolean;          // Contains financial data, etc.
  extracted_data?: any;
}
```

### 5.6 Session Storage Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           SESSION STORAGE ARCHITECTURE                               │
├─────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                      │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                           HOT STORAGE                                        │   │
│   │                        (Local Browser)                                       │   │
│   │                                                                              │   │
│   │   • Current session data                                                     │   │
│   │   • Last 24 hours of sessions                                               │   │
│   │   • IndexedDB for structured data                                           │   │
│   │   • Cache API for screenshots                                               │   │
│   │                                                                              │   │
│   │   Access: < 10ms                                                            │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│                                       │                                              │
│                                       │ sync                                         │
│                                       ▼                                              │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                          WARM STORAGE                                        │   │
│   │                       (HybrIE-Memory)                                        │   │
│   │                                                                              │   │
│   │   • Session metadata                                                         │   │
│   │   • Action logs                                                              │   │
│   │   • Context items extracted                                                  │   │
│   │   • Screenshot thumbnails                                                    │   │
│   │   • Entity relationships                                                     │   │
│   │                                                                              │   │
│   │   Retention: 90 days                                                        │   │
│   │   Access: < 100ms                                                           │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│                                       │                                              │
│                                       │ archive                                      │
│                                       ▼                                              │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                          COLD STORAGE                                        │   │
│   │                     (S3 / Cloud Storage)                                     │   │
│   │                                                                              │   │
│   │   • Full-resolution screenshots                                              │   │
│   │   • DOM snapshots (compressed)                                              │   │
│   │   • Network request bodies                                                  │   │
│   │   • Archived sessions                                                       │   │
│   │                                                                              │   │
│   │   Retention: 7 years (audit compliance)                                     │   │
│   │   Access: 1-5 seconds                                                       │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│                                                                                      │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 6. Entity Evolution & Feedback Mechanism

### 6.1 Entity Evolution Model

```typescript
interface Entity {
  id: string;
  type: EntityType;
  name: string;
  aliases: string[];
  
  // Attributes evolve over time
  attributes: Record<string, AttributeValue>;
  
  // Relationships to other entities
  relationships: Relationship[];
  
  // Evolution tracking
  version: number;
  created_at: string;
  updated_at: string;
  evolution_history: EvolutionEvent[];
  
  // Confidence in this entity
  confidence: number;
  source_count: number;           // How many sources confirm this entity
}

type EntityType = 
  | "vendor"
  | "customer"
  | "person"
  | "project"
  | "account"
  | "category"
  | "product"
  | "transaction_pattern";

interface AttributeValue {
  value: any;
  confidence: number;
  sources: string[];              // Where this attribute came from
  last_seen: string;
  seen_count: number;
}

interface Relationship {
  target_entity_id: string;
  relationship_type: RelationshipType;
  strength: number;               // 0-1, how strong is this relationship
  evidence: Evidence[];
  created_at: string;
  last_strengthened: string;
}

type RelationshipType =
  | "vendor_of"
  | "customer_of"
  | "employee_of"
  | "approver_for"
  | "category_of"
  | "project_member"
  | "similar_to"
  | "replaces"
  | "part_of";
```

### 6.2 Evolution Events

```typescript
interface EvolutionEvent {
  id: string;
  entity_id: string;
  timestamp: string;
  
  event_type: EvolutionEventType;
  
  // What triggered this evolution
  trigger: {
    type: "verification" | "context_capture" | "manual_edit" | "inference";
    source_id: string;            // Task ID, context event ID, etc.
    user_id?: string;
  };
  
  // Changes made
  changes: EntityChange[];
  
  // Before/after snapshots
  previous_state?: Partial<Entity>;
  new_state: Partial<Entity>;
}

type EvolutionEventType =
  | "entity_created"
  | "entity_merged"              // Two entities merged into one
  | "attribute_added"
  | "attribute_updated"
  | "attribute_confidence_changed"
  | "relationship_created"
  | "relationship_strengthened"
  | "relationship_weakened"
  | "alias_added";

interface EntityChange {
  field: string;
  old_value?: any;
  new_value: any;
  reason: string;
}
```

### 6.3 Feedback Loop: Verification → Entity Evolution

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           VERIFICATION FEEDBACK LOOP                                 │
├─────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                      │
│   HUMAN VERIFICATION                                                                 │
│   ──────────────────                                                                │
│                                                                                      │
│   User approves task: "AWS Invoice $1,247.83"                                       │
│         │                                                                            │
│         ▼                                                                            │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                      FEEDBACK PROCESSOR                                      │   │
│   │                                                                              │   │
│   │   1. Extract verification signals:                                          │   │
│   │      • Vendor confirmed: "Amazon Web Services"                               │   │
│   │      • Amount confirmed: $1,247.83                                          │   │
│   │      • Category confirmed: "Infrastructure"                                  │   │
│   │      • Context was useful: Email INV-2024-001234                            │   │
│   │                                                                              │   │
│   │   2. Identify entities to update:                                           │   │
│   │      • Vendor entity: vendor_aws_123                                        │   │
│   │      • Business profile: bp_acme_corp                                       │   │
│   │      • Category entity: cat_infrastructure                                  │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│         │                                                                            │
│         ▼                                                                            │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                      ENTITY UPDATES                                          │   │
│   │                                                                              │   │
│   │   Vendor "Amazon Web Services" (vendor_aws_123):                            │   │
│   │   ├─ billing_email: billing@amazon.com → confidence +0.1                    │   │
│   │   ├─ typical_amount_range: [$1000, $2000] → add $1,247.83                   │   │
│   │   ├─ typical_category: "Infrastructure" → confidence +0.1                   │   │
│   │   ├─ relationship to Business → strength +0.05                              │   │
│   │   └─ seen_count: 9 → 10                                                     │   │
│   │                                                                              │   │
│   │   Business Profile (bp_acme_corp):                                          │   │
│   │   ├─ vendor_patterns["AWS"] → add this transaction pattern                  │   │
│   │   ├─ approval_patterns → "AWS < $2000 typically auto-approved"              │   │
│   │   └─ category_preferences → "AWS → Infrastructure" confidence +0.1          │   │
│   │                                                                              │   │
│   │   Transaction Pattern (pattern_monthly_aws):                                │   │
│   │   ├─ Create if doesn't exist                                                │   │
│   │   ├─ frequency: "monthly"                                                   │   │
│   │   ├─ typical_day: "1-5"                                                     │   │
│   │   └─ variance_tolerance: 10%                                                │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│         │                                                                            │
│         ▼                                                                            │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                      FUTURE IMPACT                                           │   │
│   │                                                                              │   │
│   │   Next AWS invoice arrives:                                                  │   │
│   │   • Vendor recognized immediately (high confidence)                         │   │
│   │   • Amount within expected range? → +10% confidence                         │   │
│   │   • Timing matches pattern? → +5% confidence                                │   │
│   │   • Category auto-suggested: "Infrastructure"                               │   │
│   │   • Similar context search: check Gmail for billing@amazon.com             │   │
│   │                                                                              │   │
│   │   Result: Next similar transaction may need less human verification         │   │
│   └─────────────────────────────────────────────────────────────────────────────┘   │
│                                                                                      │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### 6.4 Business Profile Evolution

```typescript
interface BusinessProfile {
  id: string;
  tenant_id: string;
  name: string;
  
  // Business metadata
  industry: string;
  size: "small" | "medium" | "large";
  
  // Learned patterns
  vendor_patterns: VendorPattern[];
  approval_workflows: ApprovalWorkflow[];
  category_preferences: CategoryPreference[];
  
  // Entity mappings
  entity_mappings: EntityMapping[];
  
  // Evolution tracking
  version: number;
  evolution_history: ProfileEvolutionEvent[];
}

interface VendorPattern {
  vendor_id: string;
  vendor_name: string;
  
  // Transaction patterns
  typical_amounts: {
    min: number;
    max: number;
    mean: number;
    recent: number[];
  };
  typical_frequency: "daily" | "weekly" | "monthly" | "quarterly" | "annual" | "irregular";
  typical_categories: Array<{ category: string; confidence: number }>;
  
  // Context patterns
  typical_context_sources: string[];   // "gmail", "calendar", etc.
  email_patterns: string[];            // Regex patterns for relevant emails
  
  // Approval patterns
  auto_approve_threshold: number;      // Amount below which auto-approve is ok
  requires_receipt: boolean;
  requires_po: boolean;
  
  // Statistics
  transaction_count: number;
  approval_rate: number;
  average_confidence: number;
  last_transaction: string;
}

interface ApprovalWorkflow {
  name: string;
  conditions: ApprovalCondition[];
  actions: ApprovalAction[];
}

interface ApprovalCondition {
  field: string;                       // "amount", "vendor", "category"
  operator: "eq" | "gt" | "lt" | "in" | "contains";
  value: any;
}

interface ApprovalAction {
  type: "auto_approve" | "require_review" | "require_approval_chain" | "flag";
  params?: any;
}
```

### 6.5 Feedback API

```typescript
// When verification happens, send feedback to HybrIE-Memory
interface VerificationFeedback {
  task_id: string;
  decision: "approved" | "rejected" | "needs_context";
  user_id: string;
  timestamp: string;
  
  // What was verified
  transaction: {
    vendor_name: string;
    amount: number;
    currency: string;
    date: string;
    category: string;
  };
  
  // Context that was useful
  useful_context: Array<{
    context_item_id: string;
    usefulness: "very_useful" | "somewhat_useful" | "not_useful";
  }>;
  
  // Corrections made
  corrections?: {
    vendor_name?: string;
    amount?: number;
    category?: string;
    other?: Record<string, any>;
  };
  
  // User notes
  notes?: string;
}

// HybrIE-Memory processes feedback and returns update summary
interface FeedbackResponse {
  entities_updated: Array<{
    entity_id: string;
    changes: EntityChange[];
  }>;
  business_profile_updated: boolean;
  patterns_learned: string[];
  confidence_model_feedback_recorded: boolean;
}
```

---

## 7. Implementation Phases

### Phase 1: Foundation (Weeks 1-2)
- [ ] Define API contracts (OpenAPI spec)
- [ ] Implement shared auth between Console and Browser
- [ ] Basic task subscription in Browser Extension
- [ ] Simple context event schema

### Phase 2: Agent Integration (Weeks 3-4)
- [ ] Browser agent tool framework
- [ ] Task dispatch protocol
- [ ] Basic reasoning trace logging
- [ ] Session recording infrastructure

### Phase 3: Context & Scoring (Weeks 5-6)
- [ ] Context event capture (Email, Calendar)
- [ ] HybrIE confidence scoring integration
- [ ] Entity extraction pipeline
- [ ] Context display in Console

### Phase 4: Evolution & Feedback (Weeks 7-8)
- [ ] Business profile model
- [ ] Entity evolution tracking
- [ ] Verification feedback loop
- [ ] Pattern learning

### Phase 5: Polish & Scale (Weeks 9-10)
- [ ] Performance optimization
- [ ] Cold storage archival
- [ ] Advanced reasoning (LLM-as-judge)
- [ ] Dashboard & analytics

---

## 8. Open Questions

1. **Agent Orchestration**: Should we use LangChain, AutoGPT-style agents, or build custom?
2. **LLM Selection**: Which LLM for reasoning? Local (Llama) vs Cloud (GPT-4, Claude)?
3. **Screenshot Privacy**: How to handle sensitive data in screenshots? Redaction?
4. **Multi-tenant Isolation**: How to ensure business profiles don't leak between tenants?
5. **Offline Mode**: Should browser agent work when Console is unreachable?

---

## 9. Accounting Data Integration (Nango)

### 9.1 Overview

Nango serves as our unified API layer for accounting software integrations (Xero, QuickBooks, Sage). This section defines the complete integration architecture including admin oversight, telemetry, audit, and alerting.

```
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│                              NANGO INTEGRATION SYSTEM                                        │
├─────────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                              │
│   ┌─────────────────────────────────────────────────────────────────────────────────────┐   │
│   │                           ADMIN OVERLORD DASHBOARD                                   │   │
│   │                                                                                      │   │
│   │   • All Business Integrations Overview                                              │   │
│   │   • Connection Health Status (per business)                                         │   │
│   │   • Sync Telemetry (records synced, latency, errors)                               │   │
│   │   • Audit Log (who connected, when, what accessed)                                 │   │
│   │   • Manual Retrigger Controls                                                       │   │
│   │   • Alert Management (failures, stale data)                                        │   │
│   │   • Impersonation (view as specific business)                                      │   │
│   └─────────────────────────────────────────────────────────────────────────────────────┘   │
│                                          │                                                   │
│                                          ▼                                                   │
│   ┌─────────────────────────────────────────────────────────────────────────────────────┐   │
│   │                           BUSINESS PROFILE                                           │   │
│   │                                                                                      │   │
│   │   business_profile                                                                   │   │
│   │   ├── integrations[] ──────────────────────────────────────────────────────────────│   │
│   │   │       │                                                                         │   │
│   │   │       ▼                                                                         │   │
│   │   │   NangoConnection                                                               │   │
│   │   │   ├── connection_id (from Nango)                                               │   │
│   │   │   ├── provider: "xero" | "quickbooks" | "sage"                                 │   │
│   │   │   ├── tenant_id (for multi-tenant providers)                                   │   │
│   │   │   ├── status: "active" | "expired" | "error" | "disconnected"                 │   │
│   │   │   ├── last_sync_at                                                             │   │
│   │   │   └── enabled_syncs[]                                                          │   │
│   │   │                                                                                 │   │
│   │   └── sync_telemetry[] ────────────────────────────────────────────────────────────│   │
│   │           │                                                                         │   │
│   │           ▼                                                                         │   │
│   │       SyncTelemetry                                                                 │   │
│   │       ├── sync_type, status, duration                                              │   │
│   │       ├── records_added/updated/deleted                                            │   │
│   │       └── triggered_by                                                             │   │
│   │                                                                                      │   │
│   └─────────────────────────────────────────────────────────────────────────────────────┘   │
│                                                                                              │
│   ┌──────────────────────────────┐    ┌──────────────────────────────────────────────────┐  │
│   │       AUDIT LOG              │    │              ALERTS SYSTEM                        │  │
│   │                              │    │                                                   │  │
│   │  • integration_connected     │    │  Types:                                          │  │
│   │  • integration_disconnected  │    │  • sync_failed (3 consecutive)                   │  │
│   │  • sync_triggered            │    │  • connection_expired                            │  │
│   │  • sync_failed               │    │  • data_stale (no sync in X hours)              │  │
│   │  • data_accessed             │    │  • rate_limit_hit                               │  │
│   │  • admin_action              │    │                                                   │  │
│   └──────────────────────────────┘    └──────────────────────────────────────────────────┘  │
│                                                                                              │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 9.2 Database Models

#### 9.2.1 NangoConnection

```python
class NangoConnection(Base):
    __tablename__ = "nango_connections"
    
    id = Column(UUID, primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID, ForeignKey("business_profiles.id"), nullable=False)
    
    # Nango identifiers
    provider = Column(String, nullable=False)  # "xero", "quickbooks", "sage"
    connection_id = Column(String, nullable=False, unique=True)  # From Nango
    
    # Multi-tenant support (Xero)
    tenant_id = Column(String, nullable=True)
    tenant_name = Column(String, nullable=True)
    
    # Status tracking
    status = Column(String, default="active")  # active, expired, error, disconnected
    error_message = Column(Text, nullable=True)
    error_code = Column(String, nullable=True)
    
    # Connection metadata
    connected_by = Column(UUID, ForeignKey("users.id"), nullable=False)
    connected_at = Column(DateTime, default=datetime.utcnow)
    disconnected_at = Column(DateTime, nullable=True)
    disconnected_by = Column(UUID, ForeignKey("users.id"), nullable=True)
    
    # Sync configuration
    last_sync_at = Column(DateTime, nullable=True)
    sync_frequency = Column(String, default="realtime")  # realtime, hourly, daily
    enabled_syncs = Column(JSON, default=["bank-transactions"])
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    business_profile = relationship("BusinessProfile", back_populates="nango_connections")
    sync_telemetry = relationship("SyncTelemetry", back_populates="connection")
    alerts = relationship("IntegrationAlert", back_populates="connection")
```

#### 9.2.2 SyncTelemetry

```python
class SyncTelemetry(Base):
    __tablename__ = "sync_telemetry"
    
    id = Column(UUID, primary_key=True, default=uuid.uuid4)
    connection_id = Column(UUID, ForeignKey("nango_connections.id"), nullable=False)
    
    # Sync details
    sync_type = Column(String, nullable=False)  # "bank-transactions", "invoices", etc.
    nango_sync_id = Column(String, nullable=True)  # From Nango
    
    # Status
    status = Column(String, nullable=False)  # running, success, failed, partial
    error_message = Column(Text, nullable=True)
    error_code = Column(String, nullable=True)
    
    # Timing
    started_at = Column(DateTime, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    
    # Record counts
    records_added = Column(Integer, default=0)
    records_updated = Column(Integer, default=0)
    records_deleted = Column(Integer, default=0)
    
    # Trigger info
    triggered_by = Column(String, nullable=False)  # webhook, schedule, manual, admin
    triggered_by_user_id = Column(UUID, ForeignKey("users.id"), nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    connection = relationship("NangoConnection", back_populates="sync_telemetry")
```

#### 9.2.3 IntegrationAuditLog

```python
class IntegrationAuditLog(Base):
    __tablename__ = "integration_audit_logs"
    
    id = Column(UUID, primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID, ForeignKey("business_profiles.id"), nullable=False)
    
    # Actor
    user_id = Column(UUID, ForeignKey("users.id"), nullable=True)  # Null for system events
    is_admin_action = Column(Boolean, default=False)
    
    # Action details
    action = Column(String, nullable=False)
    # Actions: connected, disconnected, sync_triggered, sync_failed, 
    #          data_accessed, settings_changed, admin_resync, admin_disconnect
    
    provider = Column(String, nullable=True)  # xero, quickbooks, sage
    connection_id = Column(UUID, ForeignKey("nango_connections.id"), nullable=True)
    
    # Additional context
    details = Column(JSON, default={})  # Action-specific data
    
    # Request metadata
    ip_address = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
```

#### 9.2.4 IntegrationAlert

```python
class IntegrationAlert(Base):
    __tablename__ = "integration_alerts"
    
    id = Column(UUID, primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID, ForeignKey("business_profiles.id"), nullable=False)
    connection_id = Column(UUID, ForeignKey("nango_connections.id"), nullable=True)
    
    # Alert details
    alert_type = Column(String, nullable=False)
    # Types: sync_failed, connection_expired, data_stale, rate_limit, anomaly
    
    severity = Column(String, nullable=False)  # info, warning, critical
    title = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    
    # Status tracking
    status = Column(String, default="active")  # active, acknowledged, resolved
    acknowledged_by = Column(UUID, ForeignKey("users.id"), nullable=True)
    acknowledged_at = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(UUID, ForeignKey("users.id"), nullable=True)
    
    # Auto-resolution
    auto_resolve_on_success = Column(Boolean, default=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    connection = relationship("NangoConnection", back_populates="alerts")
```

### 9.3 API Endpoints

#### 9.3.1 Business User APIs

```yaml
# Connection Management
POST   /api/v1/integrations/connect:
  description: Initiate OAuth flow for new integration
  body: { provider: "xero" | "quickbooks" | "sage" }
  response: { auth_url: string }

GET    /api/v1/integrations:
  description: List integrations for current business
  response: { integrations: NangoConnection[] }

GET    /api/v1/integrations/{id}:
  description: Get integration details with recent syncs
  response: { connection: NangoConnection, recent_syncs: SyncTelemetry[] }

DELETE /api/v1/integrations/{id}:
  description: Disconnect integration
  response: { success: boolean }

POST   /api/v1/integrations/{id}/resync:
  description: Manually trigger resync
  body: { sync_types?: string[] }  # Optional, defaults to all enabled
  response: { sync_id: string, status: "started" }

# Sync History
GET    /api/v1/integrations/{id}/syncs:
  description: Get sync history for integration
  query: { limit?: number, offset?: number, status?: string }
  response: { syncs: SyncTelemetry[], total: number }

# Alerts
GET    /api/v1/alerts:
  description: Get alerts for current business
  query: { status?: string, severity?: string }
  response: { alerts: IntegrationAlert[] }

POST   /api/v1/alerts/{id}/acknowledge:
  description: Acknowledge an alert
  response: { alert: IntegrationAlert }
```

#### 9.3.2 Admin Overlord APIs

```yaml
# Overview
GET    /api/v1/admin/integrations:
  description: All integrations across all businesses
  query: { status?: string, provider?: string, business_id?: string }
  response: { integrations: NangoConnection[], total: number }

GET    /api/v1/admin/integrations/health:
  description: Health summary of all integrations
  response: {
    total: number,
    by_status: { active: number, expired: number, error: number },
    by_provider: { xero: number, quickbooks: number, sage: number },
    recent_failures: number
  }

# Per Integration Admin Actions
POST   /api/v1/admin/integrations/{id}/resync:
  description: Force resync as admin (with audit log)
  body: { reason?: string }
  response: { sync_id: string }

POST   /api/v1/admin/integrations/{id}/disconnect:
  description: Force disconnect as admin (with audit log)
  body: { reason: string }
  response: { success: boolean }

# Telemetry
GET    /api/v1/admin/telemetry:
  description: Global sync telemetry dashboard
  query: { from?: datetime, to?: datetime, provider?: string }
  response: {
    total_syncs: number,
    success_rate: float,
    avg_duration_ms: number,
    records_synced: number,
    by_provider: { ... },
    by_status: { ... }
  }

GET    /api/v1/admin/telemetry/failures:
  description: Recent failed syncs across all businesses
  query: { limit?: number }
  response: { failures: SyncTelemetry[] }

# Audit
GET    /api/v1/admin/audit-logs:
  description: All integration audit logs
  query: { 
    business_id?: string, 
    user_id?: string, 
    action?: string,
    from?: datetime,
    to?: datetime 
  }
  response: { logs: IntegrationAuditLog[], total: number }

# Alerts
GET    /api/v1/admin/alerts:
  description: All alerts across all businesses
  query: { status?: string, severity?: string }
  response: { alerts: IntegrationAlert[] }

POST   /api/v1/admin/alerts/{id}/resolve:
  description: Resolve alert as admin
  body: { resolution_note?: string }
  response: { alert: IntegrationAlert }
```

#### 9.3.3 Webhook APIs

```yaml
POST   /api/v1/webhooks/nango:
  description: Receive Nango webhook events
  headers: { X-Nango-Signature: string }
  body: {
    type: "sync" | "auth" | "connection",
    connectionId: string,
    providerConfigKey: string,
    syncType?: string,
    ...
  }
  
  # Event types handled:
  # - sync.success: Update connection.last_sync_at, create SyncTelemetry
  # - sync.failed: Update connection.status, create alert, log audit
  # - auth.expired: Update connection.status to "expired", create alert
  # - connection.deleted: Update connection.status to "disconnected"
```

### 9.4 Supported Providers

| Provider | Status | Scopes Required | Logo URL |
|----------|--------|-----------------|----------|
| **Xero** | ✅ Ready | `offline_access`, `openid`, `accounting.transactions.read`, `accounting.contacts.read`, `accounting.settings.read`, `accounting.bankfeed`, `bankfeeds` | https://www.xero.com/content/dam/xero/images/logos/xero-logo-blue.svg |
| **QuickBooks** | 🔜 Planned | TBD | https://quickbooks.intuit.com/etc/designs/quickbooks/clientlibs/images/logos/quickbooks-logo.svg |
| **Sage** | 🔜 Planned | TBD | https://www.sage.com/etc.clientlibs/sage/clientlibs/clientlib-site/resources/sage-logo.svg |

### 9.5 Admin Dashboard Views

#### 9.5.1 Integration Overview Table

```
┌──────────────┬───────────┬──────────┬─────────────┬─────────┬──────────────────┐
│ Business     │ Provider  │ Status   │ Last Sync   │ Records │ Actions          │
├──────────────┼───────────┼──────────┼─────────────┼─────────┼──────────────────┤
│ Acme Corp    │ Xero      │ ✅ Active│ 5 min ago   │ 1,234   │ [Resync] [View]  │
│ Beta Ltd     │ QuickBooks│ ⚠️ Stale │ 2 days ago  │ 456     │ [Resync] [Alert] │
│ Gamma Inc    │ Xero      │ ❌ Error │ 1 hr ago    │ -       │ [Fix] [View]     │
└──────────────┴───────────┴──────────┴─────────────┴─────────┴──────────────────┘
```

#### 9.5.2 Telemetry Dashboard

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                          SYNC TELEMETRY                                          │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│   Today's Summary                                                                │
│   ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐               │
│   │   1,234    │  │   98.5%    │  │   2.3s     │  │  45,678    │               │
│   │   Syncs    │  │  Success   │  │  Avg Time  │  │  Records   │               │
│   └────────────┘  └────────────┘  └────────────┘  └────────────┘               │
│                                                                                  │
│   Failed Syncs (18)                                                             │
│   ┌─────────┬───────────┬──────────────┬────────────┬─────────────────────────┐│
│   │ Time    │ Business  │ Provider     │ Sync Type  │ Error                   ││
│   ├─────────┼───────────┼──────────────┼────────────┼─────────────────────────┤│
│   │ 10:30   │ Gamma Inc │ Xero         │ bank-txns  │ Rate limit exceeded     ││
│   │ 09:15   │ Delta Co  │ QuickBooks   │ invoices   │ Token expired           ││
│   └─────────┴───────────┴──────────────┴────────────┴─────────────────────────┘│
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

#### 9.5.3 Alert Management

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           INTEGRATION ALERTS                                     │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│   Active Alerts (5)                                                             │
│   ┌──────────┬───────────┬────────────────────┬─────────────────┬─────────────┐│
│   │ Severity │ Business  │ Type               │ Message         │ Action      ││
│   ├──────────┼───────────┼────────────────────┼─────────────────┼─────────────┤│
│   │ 🔴 Crit  │ Gamma Inc │ sync_failed        │ 3 consecutive   │ [Investigate]│
│   │ 🟡 Warn  │ Beta Ltd  │ data_stale         │ No sync in 48h  │ [Resync]    ││
│   │ 🟡 Warn  │ Epsilon   │ connection_expired │ Re-auth needed  │ [Notify]    ││
│   └──────────┴───────────┴────────────────────┴─────────────────┴─────────────┘│
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### 9.6 Alert Rules

| Alert Type | Trigger Condition | Severity | Auto-Resolve |
|------------|-------------------|----------|--------------|
| `sync_failed` | 3 consecutive sync failures | Critical | On next successful sync |
| `connection_expired` | OAuth token expired | Warning | On re-authentication |
| `data_stale` | No successful sync in 24 hours | Warning | On next successful sync |
| `rate_limit_hit` | Provider rate limit reached | Info | After cooldown period |
| `anomaly_detected` | Unusual data patterns | Info | Manual only |

### 9.7 Environment Variables

```bash
# Nango Configuration (backend/.env)
NANGO_SECRET_KEY=your-nango-secret-key
NANGO_BASE_URL=https://api.nango.dev
NANGO_WEBHOOK_SECRET=your-webhook-verification-secret

# Alert Configuration
ALERT_STALE_DATA_THRESHOLD_HOURS=24
ALERT_CONSECUTIVE_FAILURES_THRESHOLD=3
```

---

## Appendix: Glossary

- **Broad Listening**: Passive context capture from browser activity
- **Active Search**: Agent-driven search triggered by task
- **Entity Evolution**: How entities (vendors, patterns) improve over time
- **Probabilistic Confidence**: ML-based confidence scoring
- **Deterministic Guardrails**: Rule-based confidence caps and flags
- **HybrIE**: Inference engine for scoring and reasoning
- **HybrIE-Memory**: Knowledge graph storing entities and context
- **Nango**: Unified API layer for third-party integrations (Xero, QuickBooks, Sage)
- **Sync Telemetry**: Metrics and logs for data synchronization operations
- **Integration Alert**: Automated notification for integration health issues

