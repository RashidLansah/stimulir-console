export interface PeerAdmissionNotificationPayload {
  admission_id?: string | null
  requested_by_user_id?: string | null
  requested_by_label?: string | null
  business_profile_id?: string | null
  business_profile_name?: string | null
  peer_id?: string | null
  peer_label?: string | null
  peer_role?: string | null
  compute_profile?: string | null
  compute_profile_label?: string | null
  note?: string | null
  requested_at?: string | null
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function asString(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  return trimmed || null
}

export function getPeerAdmissionNotificationPayload(
  data: Record<string, unknown> | null | undefined,
): PeerAdmissionNotificationPayload | null {
  const root = asRecord(data)
  const request = asRecord(root?.peer_admission_request)
  if (!request) return null

  return {
    admission_id: asString(request.admission_id),
    requested_by_user_id: asString(request.requested_by_user_id),
    requested_by_label: asString(request.requested_by_label),
    business_profile_id: asString(request.business_profile_id),
    business_profile_name: asString(request.business_profile_name),
    peer_id: asString(request.peer_id),
    peer_label: asString(request.peer_label),
    peer_role: asString(request.peer_role),
    compute_profile: asString(request.compute_profile),
    compute_profile_label: asString(request.compute_profile_label),
    note: asString(request.note),
    requested_at: asString(request.requested_at),
  }
}

export function formatPeerAdmissionNotificationMessage(
  payload: PeerAdmissionNotificationPayload | null,
): string {
  if (!payload) {
    return 'A peer admission request is waiting for review.'
  }

  const lines = [
    payload.peer_label ? `Peer: ${payload.peer_label}` : null,
    payload.peer_id ? `Peer ID: ${payload.peer_id}` : null,
    payload.peer_role ? `Role: ${payload.peer_role}` : null,
    payload.compute_profile_label ? `Compute profile: ${payload.compute_profile_label}` : null,
    payload.business_profile_name ? `Workspace: ${payload.business_profile_name}` : null,
    payload.requested_by_label ? `Requested by: ${payload.requested_by_label}` : null,
    payload.note ? `Note: ${payload.note}` : null,
  ].filter(Boolean)

  return lines.length > 0
    ? lines.join('\n')
    : 'A peer admission request is waiting for review.'
}
