import apiClient from '@/lib/api/client';

export interface BankStatementUploadResult {
  business_profile_id: string;
  uploaded_by: string;
  input_file_url: string;
  content_type: string;
  size_bytes: number;
}

export interface BankStatementJobResult {
  job_id: string;
  choreo_event_id?: string;
  choreo_run_ids?: string[];
}

export interface BankStatementJobStatus {
  job_id: string;
  status: 'queued' | 'processing' | 'completed' | 'failed' | string;
  progress: number;
  output_csv_url?: string | null;
  output_json_url?: string | null;
  error?: string | null;
}

export interface BankStatementIngestResult {
  job_id: string;
  business_profile_id: string;
  tasks_created: number;
  tasks_deduped: number;
  task_ids: string[];
}

export async function uploadBankStatement(
  file: File,
  businessProfileId: string,
): Promise<BankStatementUploadResult> {
  const form = new FormData();
  form.append('business_profile_id', businessProfileId);
  form.append('file', file);
  const res = await apiClient.post<BankStatementUploadResult>('/api/v1/bank-statements/uploads', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
}

export async function createBankStatementJob(payload: {
  business_profile_id: string;
  input_file_url: string;
  month_key?: string;
  currency?: string;
}): Promise<BankStatementJobResult> {
  const res = await apiClient.post<BankStatementJobResult>('/api/v1/bank-statements/jobs', payload);
  return res.data;
}

export async function getBankStatementJob(jobId: string): Promise<BankStatementJobStatus> {
  const res = await apiClient.get<BankStatementJobStatus>(`/api/v1/bank-statements/jobs/${jobId}`);
  return res.data;
}

export async function ingestBankStatementJob(
  jobId: string,
  businessProfileId: string,
): Promise<BankStatementIngestResult> {
  const res = await apiClient.post<BankStatementIngestResult>(
    `/api/v1/bank-statements/jobs/${jobId}/ingest`,
    { business_profile_id: businessProfileId },
  );
  return res.data;
}

export async function pollUntilTerminal(
  jobId: string,
  opts?: { timeoutMs?: number; intervalMs?: number },
): Promise<BankStatementJobStatus> {
  const timeoutMs = opts?.timeoutMs ?? 180_000;
  const intervalMs = opts?.intervalMs ?? 1500;
  const started = Date.now();
  for (;;) {
    const job = await getBankStatementJob(jobId);
    if (job.status === 'completed' || job.status === 'failed') {
      return job;
    }
    if (Date.now() - started > timeoutMs) {
      throw new Error('Bank statement processing timed out');
    }
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
