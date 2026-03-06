import apiClient from '@/lib/api/client';
import type { OpsDomain } from '@/lib/api/ops-bootstrap';

export interface OpsHomeSnapshotBucket {
  key: string;
  label: string;
  count: number;
}

export interface OpsHomeSnapshotPreview {
  id: string;
  title: string;
  subtitle?: string | null;
  status: string;
  confidence?: number | null;
  entity_type?: string | null;
}

export interface OpsHomeSnapshotResponse {
  ops_domain: OpsDomain;
  business_profile_id: string;
  business_name?: string | null;
  month?: string | null;
  fetched_at: string;
  headline_label: string;
  headline_value: number;
  buckets: OpsHomeSnapshotBucket[];
  preview?: OpsHomeSnapshotPreview | null;
}

export interface OpsHomeSnapshotParams {
  ops_domain: OpsDomain;
  business_profile_id: string;
  month?: string | null;
}

export async function fetchOpsHomeSnapshot(
  params: OpsHomeSnapshotParams
): Promise<OpsHomeSnapshotResponse> {
  const response = await apiClient.get('/api/v1/ops/home-snapshot', {
    params: {
      ops_domain: params.ops_domain,
      business_profile_id: params.business_profile_id,
      month: params.month || undefined,
    },
  });
  return response.data as OpsHomeSnapshotResponse;
}
