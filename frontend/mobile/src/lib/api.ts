import { API_URL } from './config';
import { supabase } from './supabase';
import type { NotificationItem, Task } from '../types/api';

export type MeResponse = {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  is_superadmin: boolean;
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

export async function logout() {
  await supabase.auth.signOut();
}

export async function fetchTasks(): Promise<Task[]> {
  return authFetch('/api/v1/tasks?limit=30');
}

export async function fetchNotifications(): Promise<NotificationItem[]> {
  const response = await authFetch('/api/v1/notifications?limit=30');
  return response.notifications || [];
}

export async function syncUser(): Promise<MeResponse> {
  return authFetch('/api/v1/users/sync', {
    method: 'POST',
  });
}

export async function fetchMe(): Promise<MeResponse> {
  return authFetch('/api/v1/users/me');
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
