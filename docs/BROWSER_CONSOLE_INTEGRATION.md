# Stimulir Browser ↔ Console Integration Architecture

## Overview

This document describes how **Stimulir Browser Extension** and **Stimulir Console** share user authentication, business profile context, and task execution flow.

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                         STIMULIR ECOSYSTEM                                       │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│  ┌──────────────────────┐                    ┌────────────────────────────────┐ │
│  │   STIMULIR CONSOLE   │                    │    STIMULIR BROWSER            │ │
│  │   (React + FastAPI)  │                    │    (Chrome Extension)          │ │
│  │                      │                    │                                │ │
│  │  • Task Dashboard    │ ◄────────────────► │  • Browser Agent               │ │
│  │  • Business Profiles │    WebSocket +     │  • DOM Observation             │ │
│  │  • Integration Mgmt  │    REST API        │  • Task Execution              │ │
│  │  • User Management   │                    │  • Context Extraction          │ │
│  └──────────────────────┘                    └────────────────────────────────┘ │
│             │                                            │                       │
│             │                                            │                       │
│             ▼                                            ▼                       │
│  ┌──────────────────────┐                    ┌────────────────────────────────┐ │
│  │      SUPABASE        │                    │     HYBRIE-MEMORY              │ │
│  │   (Auth + Database)  │                    │   (Knowledge Graph)            │ │
│  │                      │                    │                                │ │
│  │  • User Auth (JWT)   │                    │  • Entity Storage              │ │
│  │  • Profile Storage   │                    │  • Context Patterns            │ │
│  │  • Real-time Sync    │                    │  • Confidence Scoring          │ │
│  └──────────────────────┘                    └────────────────────────────────┘ │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## 1. Shared Authentication Flow

Both Console and Browser must authenticate with the **same Supabase instance** to share user identity.

### 1.1 Current State

| Component | Auth Method | Storage |
|-----------|-------------|---------|
| Console (Frontend) | Supabase Auth SDK | `localStorage` (session) |
| Console (Backend) | JWT verification via `SUPABASE_SERVICE_ROLE_KEY` | N/A |
| Browser Extension | Google OAuth (separate) | `chrome.storage.local` |

### 1.2 Target State: Unified Supabase Auth

```
┌───────────────────────────────────────────────────────────────────┐
│                    UNIFIED AUTH FLOW                               │
├───────────────────────────────────────────────────────────────────┤
│                                                                    │
│  User Sign In                                                      │
│       │                                                            │
│       ▼                                                            │
│  ┌──────────────────┐                                             │
│  │  Supabase Auth   │  ◄──────── Single Sign-On                   │
│  │  (OAuth/Email)   │                                             │
│  └────────┬─────────┘                                             │
│           │                                                        │
│           │ JWT Token                                              │
│           │                                                        │
│    ┌──────┴──────────────────────────┐                            │
│    │                                  │                            │
│    ▼                                  ▼                            │
│  ┌─────────────┐              ┌─────────────────┐                 │
│  │   Console   │              │ Browser Ext     │                 │
│  │  (Web App)  │              │ (Background.js) │                 │
│  └─────────────┘              └─────────────────┘                 │
│                                                                    │
└───────────────────────────────────────────────────────────────────┘
```

### 1.3 Browser Extension Auth Implementation

```typescript
// stimulir-browser/packages/storage/lib/auth/supabase.ts

import { createClient, SupabaseClient, User, Session } from '@supabase/supabase-js';
import { StorageEnum } from '../base/enums';
import { createStorage } from '../base/base';

interface AuthState {
  session: Session | null;
  user: User | null;
  isAuthenticated: boolean;
}

const SUPABASE_URL = process.env.VITE_SUPABASE_URL || '';
const SUPABASE_ANON_KEY = process.env.VITE_SUPABASE_ANON_KEY || '';

// Supabase client for browser extension
const supabase: SupabaseClient = createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
  auth: {
    storage: {
      // Use chrome.storage.local for persistence
      getItem: async (key) => {
        const result = await chrome.storage.local.get(key);
        return result[key] ?? null;
      },
      setItem: async (key, value) => {
        await chrome.storage.local.set({ [key]: value });
      },
      removeItem: async (key) => {
        await chrome.storage.local.remove(key);
      },
    },
    autoRefreshToken: true,
    persistSession: true,
  },
});

// Auth store for extension-wide access
const authStorage = createStorage<AuthState>('stimulir-auth', {
  session: null,
  user: null,
  isAuthenticated: false,
}, {
  storageEnum: StorageEnum.Local,
  liveUpdate: true,
});

export const authStore = {
  ...authStorage,
  supabase,
  
  async signInWithEmail(email: string, password: string) {
    const { data, error } = await supabase.auth.signInWithPassword({
      email,
      password,
    });
    if (error) throw error;
    
    await authStorage.set({
      session: data.session,
      user: data.user,
      isAuthenticated: true,
    });
    return data;
  },
  
  async signInWithOAuth(provider: 'google' | 'github') {
    // Opens OAuth in extension popup/tab
    const { data, error } = await supabase.auth.signInWithOAuth({
      provider,
      options: {
        redirectTo: chrome.runtime.getURL('options/index.html'),
      },
    });
    if (error) throw error;
    return data;
  },
  
  async signOut() {
    await supabase.auth.signOut();
    await authStorage.set({
      session: null,
      user: null,
      isAuthenticated: false,
    });
  },
  
  async getSession() {
    const { data } = await supabase.auth.getSession();
    return data.session;
  },
  
  async getUser() {
    const { data } = await supabase.auth.getUser();
    return data.user;
  },
  
  async getAccessToken(): Promise<string | null> {
    const session = await this.getSession();
    return session?.access_token ?? null;
  },
};
```

---

## 2. Business Profile Context

The browser extension needs to know which business profile the user is working under.

### 2.1 Business Profile Storage

```typescript
// stimulir-browser/packages/storage/lib/profile/business.ts

import { StorageEnum } from '../base/enums';
import { createStorage } from '../base/base';

export interface BusinessProfile {
  id: string;
  name: string;
  industry?: string;
  role: 'owner' | 'accountant' | 'staff';
  integration?: {
    provider: 'xero' | 'quickbooks' | 'sage';
    status: 'active' | 'expired' | 'error';
    tenantName?: string;
  };
}

export interface BusinessContextState {
  activeProfileId: string | null;
  profiles: BusinessProfile[];
  lastSyncAt: number | null;
}

const storage = createStorage<BusinessContextState>('business-context', {
  activeProfileId: null,
  profiles: [],
  lastSyncAt: null,
}, {
  storageEnum: StorageEnum.Local,
  liveUpdate: true,
});

export const businessStore = {
  ...storage,
  
  async setActiveProfile(profileId: string) {
    const current = await storage.get();
    await storage.set({
      ...current,
      activeProfileId: profileId,
    });
  },
  
  async getActiveProfile(): Promise<BusinessProfile | null> {
    const state = await storage.get();
    if (!state.activeProfileId) return null;
    return state.profiles.find(p => p.id === state.activeProfileId) ?? null;
  },
  
  async syncProfiles(accessToken: string) {
    const response = await fetch(`${CONSOLE_API_URL}/api/v1/business_profiles`, {
      headers: {
        'Authorization': `Bearer ${accessToken}`,
        'Content-Type': 'application/json',
      },
    });
    
    if (!response.ok) {
      throw new Error('Failed to fetch business profiles');
    }
    
    const profiles: BusinessProfile[] = await response.json();
    const current = await storage.get();
    
    await storage.set({
      ...current,
      profiles,
      lastSyncAt: Date.now(),
    });
    
    // Auto-select first profile if none active
    if (!current.activeProfileId && profiles.length > 0) {
      await this.setActiveProfile(profiles[0].id);
    }
    
    return profiles;
  },
};
```

### 2.2 Console API: User's Business Profiles

The Console already has this endpoint. We need to ensure the response includes integration status:

```python
# stimulir-console/backend/app/api/v1/business_profiles.py

@router.get("/", response_model=List[BusinessProfileOut])
async def list_business_profiles(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List all business profiles the current user has access to.
    Used by both Console frontend and Browser extension.
    """
    user_id = uuid.UUID(current_user["id"])
    
    # Get user's profile memberships
    result = await db.execute(
        select(ProfileMember)
        .options(selectinload(ProfileMember.profile))
        .where(ProfileMember.user_id == user_id)
    )
    memberships = result.scalars().all()
    
    profiles_out = []
    for membership in memberships:
        profile = membership.profile
        
        # Get active integration
        integration_result = await db.execute(
            select(NangoConnection)
            .where(
                NangoConnection.business_profile_id == profile.id,
                NangoConnection.status != ConnectionStatus.DISCONNECTED.value
            )
            .limit(1)
        )
        active_integration = integration_result.scalar_one_or_none()
        
        profiles_out.append({
            "id": profile.id,
            "name": profile.name,
            "industry": profile.industry,
            "role": membership.role,
            "integration": {
                "provider": active_integration.provider,
                "status": active_integration.status,
                "tenant_name": active_integration.tenant_name,
            } if active_integration else None,
        })
    
    return profiles_out
```

---

## 3. Task Flow: Console → Browser → Execution

This is the **core intelligence loop** where:
1. Console creates tasks from Nango sync data (LOW confidence)
2. Browser receives tasks for active business profile
3. Browser agent attempts autonomous execution
4. HybrIE-Memory stores context, updating confidence
5. High-confidence tasks auto-complete; low-confidence tasks need human review

### 3.1 Task Schema (Unified)

```typescript
// Shared type between Console and Browser

interface StimulirTask {
  id: string;                    // UUID
  businessProfileId: string;     // UUID - which business this task belongs to
  
  // Task Type
  taskType: 'invoice' | 'expense' | 'reconciliation' | 'categorization';
  
  // Task Description
  summary: string;               // Human-readable summary
  instructions: string;          // Agent-executable instructions
  
  // Source Data (from Nango sync)
  sourceData: {
    provider: 'xero' | 'quickbooks' | 'sage';
    recordType: 'bank_transaction' | 'invoice' | 'payment';
    recordId: string;
    amount?: number;
    description?: string;
    vendor?: string;
    date?: string;
  };
  
  // Confidence & Status
  confidenceScore: number;       // 0.0 - 1.0, starts LOW
  status: 'pending' | 'in_progress' | 'completed' | 'approved' | 'rejected';
  
  // Browser Agent Execution
  browserExecution?: {
    sessionId: string;           // Browser chat session
    startedAt: string;
    completedAt?: string;
    result?: 'success' | 'partial' | 'failed' | 'needs_human';
    contextGathered?: object;    // What the agent learned
  };
  
  // Timestamps
  createdAt: string;
  updatedAt: string;
}
```

### 3.2 Task Sync: Console → Browser

```typescript
// stimulir-browser/chrome-extension/src/background/services/taskSync.ts

import { authStore } from '@extension/storage';
import { businessStore } from '@extension/storage';
import { createLogger } from '../log';

const logger = createLogger('taskSync');
const CONSOLE_API_URL = process.env.VITE_CONSOLE_API_URL || 'http://localhost:8000';
const POLL_INTERVAL = 30_000; // 30 seconds

interface TaskSyncService {
  pendingTasks: StimulirTask[];
  isRunning: boolean;
}

class TaskSyncService {
  private tasks: Map<string, StimulirTask> = new Map();
  private pollTimer: NodeJS.Timer | null = null;
  private wsConnection: WebSocket | null = null;
  
  async start() {
    logger.info('Starting task sync service');
    await this.connectWebSocket();
    this.startPolling();
  }
  
  async stop() {
    if (this.pollTimer) clearInterval(this.pollTimer);
    if (this.wsConnection) this.wsConnection.close();
  }
  
  private async connectWebSocket() {
    const token = await authStore.getAccessToken();
    const profile = await businessStore.getActiveProfile();
    
    if (!token || !profile) {
      logger.warn('Cannot connect WebSocket: missing auth or profile');
      return;
    }
    
    const wsUrl = `${CONSOLE_API_URL.replace('http', 'ws')}/ws/tasks?token=${token}&profile=${profile.id}`;
    
    this.wsConnection = new WebSocket(wsUrl);
    
    this.wsConnection.onmessage = (event) => {
      const data = JSON.parse(event.data);
      
      switch (data.type) {
        case 'task_created':
        case 'task_updated':
          this.handleTaskUpdate(data.task);
          break;
        case 'task_deleted':
          this.tasks.delete(data.taskId);
          break;
      }
    };
    
    this.wsConnection.onerror = (error) => {
      logger.error('WebSocket error:', error);
    };
    
    this.wsConnection.onclose = () => {
      logger.info('WebSocket closed, will reconnect...');
      setTimeout(() => this.connectWebSocket(), 5000);
    };
  }
  
  private startPolling() {
    // Initial fetch
    this.fetchPendingTasks();
    
    // Periodic polling as fallback
    this.pollTimer = setInterval(() => {
      this.fetchPendingTasks();
    }, POLL_INTERVAL);
  }
  
  private async fetchPendingTasks() {
    const token = await authStore.getAccessToken();
    const profile = await businessStore.getActiveProfile();
    
    if (!token || !profile) return;
    
    try {
      const response = await fetch(
        `${CONSOLE_API_URL}/api/v1/tasks?business_profile_id=${profile.id}&status=pending`,
        {
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
        }
      );
      
      if (!response.ok) throw new Error('Failed to fetch tasks');
      
      const tasks: StimulirTask[] = await response.json();
      
      tasks.forEach(task => {
        this.tasks.set(task.id, task);
      });
      
      logger.info(`Synced ${tasks.length} pending tasks for profile ${profile.name}`);
      
      // Broadcast to side panel
      chrome.runtime.sendMessage({
        type: 'TASKS_UPDATED',
        tasks: Array.from(this.tasks.values()),
      });
      
    } catch (error) {
      logger.error('Failed to fetch tasks:', error);
    }
  }
  
  private handleTaskUpdate(task: StimulirTask) {
    this.tasks.set(task.id, task);
    
    // Broadcast update
    chrome.runtime.sendMessage({
      type: 'TASK_UPDATED',
      task,
    });
  }
  
  async getPendingTasks(): Promise<StimulirTask[]> {
    return Array.from(this.tasks.values())
      .filter(t => t.status === 'pending')
      .sort((a, b) => b.confidenceScore - a.confidenceScore);
  }
  
  async getTaskById(taskId: string): Promise<StimulirTask | undefined> {
    return this.tasks.get(taskId);
  }
}

export const taskSyncService = new TaskSyncService();
```

### 3.3 Task Execution: Browser Agent

```typescript
// stimulir-browser/chrome-extension/src/background/services/taskExecutor.ts

import { Executor } from '../agent/executor';
import { taskSyncService } from './taskSync';
import { authStore, businessStore } from '@extension/storage';
import BrowserContext from '../browser/context';
import { createLogger } from '../log';

const logger = createLogger('taskExecutor');
const CONSOLE_API_URL = process.env.VITE_CONSOLE_API_URL || 'http://localhost:8000';

interface ExecutionResult {
  success: boolean;
  confidence: number;
  contextGathered: object;
  error?: string;
}

export class TaskExecutor {
  private browserContext: BrowserContext;
  
  constructor(browserContext: BrowserContext) {
    this.browserContext = browserContext;
  }
  
  /**
   * Execute a Stimulir task using the browser agent
   */
  async executeTask(task: StimulirTask): Promise<ExecutionResult> {
    logger.info(`Executing task: ${task.id} - ${task.summary}`);
    
    // Update task status to in_progress
    await this.updateTaskStatus(task.id, 'in_progress');
    
    try {
      // Build agent instructions from task data
      const instructions = this.buildInstructions(task);
      
      // Create executor instance
      const executor = new Executor({
        taskId: task.id,
        task: instructions,
        browserContext: this.browserContext,
        options: {
          maxSteps: 20,
          planningInterval: 3,
        },
      });
      
      // Execute with context gathering
      const result = await executor.executeWithContextGathering();
      
      // Send context to HybrIE-Memory
      await this.storeContextInMemory(task, result.contextGathered);
      
      // Update task in Console with results
      await this.completeTask(task.id, result);
      
      return result;
      
    } catch (error) {
      logger.error(`Task execution failed: ${task.id}`, error);
      
      await this.updateTaskStatus(task.id, 'pending', {
        error: error.message,
        needsHuman: true,
      });
      
      return {
        success: false,
        confidence: 0,
        contextGathered: {},
        error: error.message,
      };
    }
  }
  
  /**
   * Build agent-executable instructions from task data
   */
  private buildInstructions(task: StimulirTask): string {
    const { sourceData, taskType, summary } = task;
    
    // Generate contextual instructions based on task type
    switch (taskType) {
      case 'reconciliation':
        return `
          Task: ${summary}
          
          Bank Transaction Details:
          - Amount: ${sourceData.amount}
          - Description: ${sourceData.description}
          - Date: ${sourceData.date}
          - Vendor (if known): ${sourceData.vendor || 'Unknown'}
          
          Instructions:
          1. Navigate to the accounting software (${sourceData.provider})
          2. Find the matching transaction or create a new entry
          3. Categorize the transaction appropriately
          4. Gather any additional context about the vendor
          5. Complete the reconciliation
          
          If you cannot complete this task autonomously, gather as much
          context as possible about the transaction and vendor.
        `;
        
      case 'invoice':
        return `
          Task: ${summary}
          
          Invoice Details:
          - Amount: ${sourceData.amount}
          - Vendor: ${sourceData.vendor}
          - Date: ${sourceData.date}
          
          Instructions:
          1. Navigate to the accounting software (${sourceData.provider})
          2. Find or create the invoice entry
          3. Verify vendor details are correct
          4. Process the invoice as required
        `;
        
      case 'categorization':
        return `
          Task: ${summary}
          
          Transaction Details:
          - Amount: ${sourceData.amount}
          - Description: ${sourceData.description}
          - Current Category: Unknown
          
          Instructions:
          1. Analyze the transaction description
          2. Research the vendor if needed (open new tab)
          3. Determine the appropriate expense category
          4. Return the suggested category and confidence level
        `;
        
      default:
        return summary;
    }
  }
  
  /**
   * Update task status in Console
   */
  private async updateTaskStatus(
    taskId: string, 
    status: string, 
    additionalData?: object
  ) {
    const token = await authStore.getAccessToken();
    
    await fetch(`${CONSOLE_API_URL}/api/v1/tasks/${taskId}`, {
      method: 'PATCH',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        status,
        browser_execution: {
          sessionId: taskId,
          updatedAt: new Date().toISOString(),
          ...additionalData,
        },
      }),
    });
  }
  
  /**
   * Complete task and update confidence
   */
  private async completeTask(taskId: string, result: ExecutionResult) {
    const token = await authStore.getAccessToken();
    
    await fetch(`${CONSOLE_API_URL}/api/v1/tasks/${taskId}`, {
      method: 'PATCH',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        status: result.success ? 'completed' : 'pending',
        confidence_score: result.confidence,
        browser_execution: {
          sessionId: taskId,
          completedAt: new Date().toISOString(),
          result: result.success ? 'success' : 'needs_human',
          contextGathered: result.contextGathered,
        },
      }),
    });
  }
  
  /**
   * Store gathered context in HybrIE-Memory
   */
  private async storeContextInMemory(task: StimulirTask, context: object) {
    const profile = await businessStore.getActiveProfile();
    
    // Send to HybrIE-Memory API
    try {
      await fetch(`${HYBRIE_MEMORY_URL}/api/v1/context`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          businessProfileId: profile?.id,
          taskId: task.id,
          taskType: task.taskType,
          sourceData: task.sourceData,
          contextGathered: context,
          timestamp: new Date().toISOString(),
        }),
      });
    } catch (error) {
      logger.warn('Failed to store context in HybrIE-Memory:', error);
    }
  }
}
```

---

## 4. Console Backend: Task Endpoints for Browser

### 4.1 WebSocket for Real-time Task Updates

```python
# stimulir-console/backend/app/api/v1/ws.py

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, Depends
from typing import Dict, Set
import json
import uuid

router = APIRouter()

# Track active connections per business profile
active_connections: Dict[str, Set[WebSocket]] = {}

@router.websocket("/ws/tasks")
async def websocket_tasks(
    websocket: WebSocket,
    token: str = Query(...),
    profile: str = Query(...),
):
    """WebSocket endpoint for real-time task updates."""
    
    # Verify token and profile access
    # ... (auth verification logic)
    
    await websocket.accept()
    
    # Add to connections for this profile
    if profile not in active_connections:
        active_connections[profile] = set()
    active_connections[profile].add(websocket)
    
    try:
        while True:
            # Keep connection alive, receive any client messages
            data = await websocket.receive_text()
            # Handle ping/pong, etc.
            
    except WebSocketDisconnect:
        active_connections[profile].discard(websocket)


async def broadcast_task_update(profile_id: str, event_type: str, task: dict):
    """Broadcast task updates to all connected clients for a profile."""
    if profile_id not in active_connections:
        return
    
    message = json.dumps({
        "type": event_type,
        "task": task,
    })
    
    for connection in active_connections[profile_id].copy():
        try:
            await connection.send_text(message)
        except:
            active_connections[profile_id].discard(connection)
```

### 4.2 Task API for Browser

```python
# stimulir-console/backend/app/api/v1/tasks.py

@router.get("/", response_model=List[TaskOut])
async def list_tasks(
    business_profile_id: Optional[UUID] = Query(None),
    status: Optional[str] = Query(None),
    task_type: Optional[str] = Query(None),
    min_confidence: Optional[float] = Query(None),
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List tasks with optional filters.
    Used by Console dashboard and Browser extension.
    """
    query = select(Task)
    
    # Filter by business profile
    if business_profile_id:
        # Verify user has access to this profile
        role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Access denied")
        query = query.where(Task.business_profile_id == business_profile_id)
    else:
        # Get all profiles user has access to
        user_profiles = await get_user_profile_ids(current_user["id"], db)
        query = query.where(Task.business_profile_id.in_(user_profiles))
    
    # Additional filters
    if status:
        query = query.where(Task.status == status)
    if task_type:
        query = query.where(Task.task_type == task_type)
    if min_confidence is not None:
        query = query.where(Task.confidence_score >= min_confidence)
    
    query = query.offset(skip).limit(limit).order_by(Task.created_at.desc())
    
    result = await db.execute(query)
    return result.scalars().all()


@router.patch("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: UUID,
    update: TaskUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Update task status, confidence, or browser execution data.
    Called by Browser extension after task execution.
    """
    task = await db.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    # Verify access
    role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Apply updates
    if update.status:
        task.status = update.status
    if update.confidence_score is not None:
        task.confidence_score = update.confidence_score
    if update.browser_execution:
        task.extracted_data = {
            **task.extracted_data,
            "browser_execution": update.browser_execution,
        }
    
    await db.commit()
    await db.refresh(task)
    
    # Broadcast update via WebSocket
    await broadcast_task_update(
        str(task.business_profile_id),
        "task_updated",
        TaskOut.from_orm(task).dict()
    )
    
    return task
```

---

## 5. Confidence Scoring with HybrIE

The Browser agent doesn't just execute tasks—it **gathers context** that feeds into HybrIE for confidence updates.

### 5.1 Context-to-Confidence Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        CONFIDENCE EVOLUTION                                  │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  Task Created (Nango Sync)                                                   │
│       │                                                                      │
│       ▼                                                                      │
│  ┌─────────────────────┐                                                    │
│  │ Confidence: 0.1     │  ← Raw transaction, no context                     │
│  │ Status: pending     │                                                    │
│  └──────────┬──────────┘                                                    │
│             │                                                                │
│             ▼                                                                │
│  ┌─────────────────────┐                                                    │
│  │ Browser Agent       │  → Navigates to vendor website                     │
│  │ Gathers Context     │  → Extracts company info                           │
│  │                     │  → Finds previous transactions                     │
│  └──────────┬──────────┘                                                    │
│             │                                                                │
│             ▼                                                                │
│  ┌─────────────────────┐                                                    │
│  │ HybrIE-Memory       │  ← Stores entity: "Vendor X"                       │
│  │ Updates Graph       │  ← Links: Vendor X → Category Y                    │
│  │                     │  ← Pattern: "AWS" → "Cloud Services"               │
│  └──────────┬──────────┘                                                    │
│             │                                                                │
│             ▼                                                                │
│  ┌─────────────────────┐                                                    │
│  │ HybrIE Inference    │  → Pattern Match Score: 0.85                       │
│  │ Calculates Conf.    │  → Vendor Confidence: 0.92                         │
│  │                     │  → Category Confidence: 0.78                       │
│  └──────────┬──────────┘                                                    │
│             │                                                                │
│             ▼                                                                │
│  ┌─────────────────────┐                                                    │
│  │ Confidence: 0.85    │  ← Weighted average                                │
│  │ Status: pending     │  ← Still needs human approval (< 0.95)             │
│  └─────────────────────┘                                                    │
│                                                                              │
│  ════════════════════════════════════════════════════════════════════════   │
│                                                                              │
│  After Human Approval:                                                       │
│       │                                                                      │
│       ▼                                                                      │
│  ┌─────────────────────┐                                                    │
│  │ HybrIE-Memory       │  ← Reinforcement: "User confirmed Vendor X         │
│  │ Pattern Learning    │     is Category Y"                                 │
│  └──────────┬──────────┘                                                    │
│             │                                                                │
│             ▼                                                                │
│  Next similar transaction:                                                   │
│  ┌─────────────────────┐                                                    │
│  │ Confidence: 0.96    │  ← Pattern recognized                              │
│  │ Status: auto_approved│ ← No human needed!                                │
│  └─────────────────────┘                                                    │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 5.2 Confidence Thresholds

```python
# stimulir-console/backend/app/core/confidence.py

class ConfidenceThresholds:
    # Task auto-completion thresholds
    AUTO_APPROVE = 0.95      # Task can be auto-completed
    HIGH = 0.80              # High confidence, minimal review needed
    MEDIUM = 0.50            # Medium confidence, review recommended
    LOW = 0.30               # Low confidence, needs human input
    NEEDS_CONTEXT = 0.10     # Very low, browser should gather context first
    
    @classmethod
    def get_action(cls, confidence: float) -> str:
        if confidence >= cls.AUTO_APPROVE:
            return "auto_complete"
        elif confidence >= cls.HIGH:
            return "quick_review"
        elif confidence >= cls.MEDIUM:
            return "standard_review"
        elif confidence >= cls.LOW:
            return "detailed_review"
        else:
            return "gather_context"
```

---

## 6. Implementation Phases

### Phase 1: Shared Authentication (Week 1)
- [ ] Add Supabase auth to Browser extension
- [ ] Create auth storage module
- [ ] Build sign-in UI in extension options page
- [ ] Test cross-platform auth token sharing

### Phase 2: Business Profile Context (Week 1-2)
- [ ] Create business profile storage in extension
- [ ] Add profile sync endpoint usage
- [ ] Build profile switcher in side panel
- [ ] Handle multi-profile scenarios

### Phase 3: Task Sync (Week 2-3)
- [ ] Implement WebSocket connection in extension
- [ ] Build task polling fallback
- [ ] Create task display in side panel
- [ ] Add task filter by business profile

### Phase 4: Task Execution (Week 3-4)
- [ ] Extend Executor with context gathering
- [ ] Build task-to-instructions converter
- [ ] Implement task status updates to Console
- [ ] Test full execution loop

### Phase 5: HybrIE Integration (Week 4-5)
- [ ] Connect context storage to HybrIE-Memory
- [ ] Implement confidence calculation
- [ ] Add pattern learning from approvals
- [ ] Test confidence evolution over time

---

## 7. Environment Variables

### Console Backend `.env`
```env
# Existing
DATABASE_URL=...
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_ROLE_KEY=...

# New for Browser integration
WS_ENABLED=true
HYBRIE_MEMORY_URL=http://localhost:8002
```

### Browser Extension `.env`
```env
# Supabase (same as Console frontend)
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=...

# Console API
VITE_CONSOLE_API_URL=http://localhost:8000
VITE_CONSOLE_WS_URL=ws://localhost:8000

# HybrIE-Memory (optional direct connection)
VITE_HYBRIE_MEMORY_URL=http://localhost:8002
```

---

## 8. Security Considerations

1. **Token Security**: Never expose `SERVICE_ROLE_KEY` to frontend/extension
2. **CORS**: Console backend must allow extension origin
3. **WebSocket Auth**: Verify JWT on connection, not just message
4. **Business Profile Access**: Always verify user membership before returning data
5. **Task Execution Limits**: Implement rate limiting on browser task execution
6. **Context Privacy**: Ensure browser-gathered context respects user privacy settings


