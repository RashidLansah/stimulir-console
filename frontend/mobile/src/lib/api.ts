import { API_URL } from './config';
import { supabase } from './supabase';
import type { BusinessProfile, NotificationItem, Task } from '../types/api';

export type MeResponse = {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  is_superadmin: boolean;
};

export type ChatRole = 'user' | 'assistant' | 'system';

export type SimpleChatMessage = {
  role: ChatRole;
  content: string;
};

export type SimpleChatRequest = {
  messages: SimpleChatMessage[];
  mode: 'chat' | 'browser' | 'code' | 'auto' | 'channels';
  context?: Record<string, any>;
};

export type SimpleChatResponse = {
  success: boolean;
  content?: string;
  error?: string;
  model?: string;
};

async function getAccessToken(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;
  if (!token) {
    throw new Error('Not authenticated');
  }
  return token;
}

async function authFetch(path: string, init?: RequestInit) {
  const token = await getAccessToken();
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      ...(init?.headers || {}),
    },
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(body || `Request failed (${res.status})`);
  }

  if (res.status === 204) return null;
  return res.json();
}

export async function login(email: string, password: string) {
  const { error } = await supabase.auth.signInWithPassword({ email, password });
  if (error) throw error;
}

export async function signUpWithPassword(params: {
  email: string;
  password: string;
  signupBusinessName: string;
  signupIndustry: string;
  signupJobRole: string;
}) {
  const redirectTo = 'stimulir://auth/callback';
  const { error } = await supabase.auth.signUp({
    email: params.email,
    password: params.password,
    options: {
      emailRedirectTo: redirectTo,
      data: {
        signup_business_name: params.signupBusinessName.trim(),
        signup_industry: params.signupIndustry.trim(),
        signup_job_role: params.signupJobRole.trim(),
      },
    },
  });
  if (error) throw error;
}

export async function logout() {
  await supabase.auth.signOut();
}

export async function fetchTasks(): Promise<Task[]> {
  return authFetch('/api/v1/tasks?limit=100');
}

export async function fetchTaskById(taskId: string): Promise<Task> {
  return authFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}`);
}

export async function fetchTasksForProfile(businessProfileId: string): Promise<Task[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId, limit: '100' });
  return authFetch(`/api/v1/tasks?${qs.toString()}`);
}

export async function updateTaskStatus(params: {
  taskId: string;
  status: string;
  verifiedAt?: string | null;
}): Promise<Task> {
  const payload: any = { status: params.status };
  if (typeof params.verifiedAt !== 'undefined') {
    payload.verified_at = params.verifiedAt;
  }
  return authFetch(`/api/v1/tasks/${encodeURIComponent(params.taskId)}` , {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function fetchTaskContinuation(taskId: string): Promise<any> {
  return authFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}/continuation`);
}

export async function fetchNotifications(): Promise<NotificationItem[]> {
  const response = await authFetch('/api/v1/notifications?limit=30');
  return response.notifications || [];
}

export async function markNotificationRead(notificationId: string): Promise<void> {
  await authFetch(`/api/v1/notifications/${notificationId}/read`, {
    method: 'POST',
  });
}

export async function openNotification(
  notificationId: string
): Promise<{ deep_link_path: string; continuation_context: any }> {
  return authFetch(`/api/v1/notifications/${notificationId}/open`, {
    method: 'POST',
  });
}

export async function fetchBusinessProfiles(): Promise<BusinessProfile[]> {
  return authFetch('/api/v1/business-profiles?limit=100');
}

export async function syncUser(): Promise<MeResponse> {
  return authFetch('/api/v1/users/sync', {
    method: 'POST',
  });
}

export async function fetchMe(): Promise<MeResponse> {
  return authFetch('/api/v1/users/me');
}

export async function simpleChat(request: SimpleChatRequest): Promise<SimpleChatResponse> {
  const domain = String(request?.context?.domain || request?.context?.metadata?.domain || '').toLowerCase().trim();
  const base = domain === 'growth_ops'
    ? '/api/v1/growth'
    : domain === 'engineering_ops'
    ? '/api/v1/engineering-chat'
    : '/api/v1/finance-chat';
  return authFetch(`${base}/chat`, {
    method: 'POST',
    body: JSON.stringify(request),
  });
}

export async function simpleChatStream(params: {
  request: SimpleChatRequest;
  onChunk: (content: string) => void;
  onDone: () => void;
  onError: (error: string) => void;
  onEvent?: (event: Record<string, any>) => void;
  signal?: AbortSignal;
}): Promise<void> {
  const domain = String(params.request?.context?.domain || params.request?.context?.metadata?.domain || '').toLowerCase().trim();
  const base = domain === 'growth_ops'
    ? '/api/v1/growth'
    : domain === 'engineering_ops'
    ? '/api/v1/engineering-chat'
    : '/api/v1/finance-chat';
  const url = `${API_URL}${base}/chat/stream`;

  const nonStreamingFallback = async () => {
    const res = await simpleChat(params.request);
    if (!res?.success) {
      params.onError(res?.error || 'Chat request failed');
      return;
    }

    const full = String(res.content || '');
    const chunkSize = 160;
    for (let i = 0; i < full.length; i += chunkSize) {
      if (params.signal?.aborted) {
        const err: any = new Error('Aborted');
        err.name = 'AbortError';
        throw err;
      }
      params.onChunk(full.slice(i, i + chunkSize));
      // Keep UI responsive but fast.
      // eslint-disable-next-line no-await-in-loop
      await new Promise((r) => setTimeout(r, 12));
    }
    params.onDone();
  };

  try {
    const token = await getAccessToken();
    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(params.request),
      signal: params.signal,
    });

    if (!response.ok) {
      const errorText = await response.text();
      params.onError(`HTTP ${response.status}: ${errorText}`);
      return;
    }

    // RN fetch streaming support varies; gracefully fall back.
    const reader = (response as any).body?.getReader?.();
    if (!reader) {
      await nonStreamingFallback();
      return;
    }

    const decoder = new TextDecoder();
    let buffer = '';

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          params.onDone();
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const dataStr = line.slice(6);
          if (dataStr.trim() === '[DONE]') {
            params.onDone();
            return;
          }
          try {
            const data = JSON.parse(dataStr);
            if (data.type === 'content' && data.content) {
              params.onChunk(String(data.content));
            } else if (data.type === 'done') {
              params.onDone();
              return;
            } else if (data.type === 'error') {
              params.onError(String(data.error || 'Unknown streaming error'));
              return;
            } else {
              params.onEvent?.(data);
            }
          } catch {
            // ignore malformed JSON
          }
        }
      }
    } catch (err: any) {
      // If streaming breaks on-device, fall back to non-streaming.
      if (err?.name === 'AbortError') throw err;
      await nonStreamingFallback();
    }
  } catch (err: any) {
    if (err?.name === 'AbortError') throw err;
    params.onError(err?.message || 'Streaming request failed');
  }
}

export async function registerNotificationEndpoint(params: {
  token: string;
  platform: 'ios' | 'macos' | 'web';
  environment: 'sandbox' | 'production';
}) {
  return authFetch('/api/v1/notification-endpoints/', {
    method: 'POST',
    body: JSON.stringify({
      platform: params.platform,
      channel: 'apns',
      token: params.token,
      environment: params.environment,
      metadata: {
        app: 'mobile',
      },
    }),
  });
}
