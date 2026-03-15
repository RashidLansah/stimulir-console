import { capabilitiesApi, type CapabilityScope } from '@/lib/api/capabilities';
import { toCapabilityOpsDomain } from '@/lib/capabilities/scope';

function buildNotificationScope(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): CapabilityScope {
  return {
    businessProfileId: params.businessProfileId || undefined,
    opsDomain: toCapabilityOpsDomain(params.opsDomain),
    // Notifications are shared workspace data and should not split by the current UI mode.
    mode: 'govern',
    modeContext: 'workspace',
  };
}

export async function markNotificationReadViaCapability(params: {
  notificationId: string;
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): Promise<{ status?: string; notification_id?: string }> {
  const response = await capabilitiesApi.execute({
    key: 'mark_notification_read',
    scope: buildNotificationScope(params),
    args: { notificationId: params.notificationId },
    confirmed: true,
  });
  return (response.result.data?.result || {}) as { status?: string; notification_id?: string };
}

export async function openNotificationViaCapability(params: {
  notificationId: string;
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): Promise<{ deep_link_path: string; continuation_context: Record<string, unknown> }> {
  const response = await capabilitiesApi.execute({
    key: 'open_notification',
    scope: buildNotificationScope(params),
    args: { notificationId: params.notificationId },
    confirmed: true,
  });
  return (response.result.data?.result || {}) as {
    deep_link_path: string;
    continuation_context: Record<string, unknown>;
  };
}

export async function markAllNotificationsReadViaCapability(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): Promise<{ status?: string }> {
  const response = await capabilitiesApi.execute({
    key: 'mark_all_notifications_read',
    scope: buildNotificationScope(params),
    confirmed: true,
  });
  return (response.result.data?.result || {}) as { status?: string };
}

export async function deleteNotificationViaCapability(params: {
  notificationId: string;
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): Promise<{ status?: string; notification_id?: string }> {
  const response = await capabilitiesApi.execute({
    key: 'delete_notification',
    scope: buildNotificationScope(params),
    args: { notificationId: params.notificationId },
    confirmed: true,
  });
  return (response.result.data?.result || {}) as { status?: string; notification_id?: string };
}

export async function clearNotificationsViaCapability(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): Promise<{ status?: string; deleted_count?: number }> {
  const response = await capabilitiesApi.execute({
    key: 'clear_notifications',
    scope: buildNotificationScope(params),
    confirmed: true,
  });
  return (response.result.data?.result || {}) as { status?: string; deleted_count?: number };
}

export async function listNotificationsViaCapability(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
  limit?: number;
  offset?: number;
  unreadOnly?: boolean;
}): Promise<{ notifications: Record<string, unknown>[]; totalCount: number; unreadCount: number }> {
  const response = await capabilitiesApi.execute({
    key: 'list_notifications',
    scope: buildNotificationScope(params),
    args: {
      limit: params.limit,
      offset: params.offset,
      unreadOnly: params.unreadOnly,
    },
    confirmed: true,
  });
  return {
    notifications: Array.isArray(response.result.data?.notifications) ? response.result.data?.notifications as Record<string, unknown>[] : [],
    totalCount: Number(response.result.data?.totalCount || 0),
    unreadCount: Number(response.result.data?.unreadCount || 0),
  };
}

export async function getUnreadNotificationCountViaCapability(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): Promise<number> {
  const response = await capabilitiesApi.execute({
    key: 'get_notification_unread_count',
    scope: buildNotificationScope(params),
    confirmed: true,
  });
  return Number(response.result.data?.count || 0);
}
