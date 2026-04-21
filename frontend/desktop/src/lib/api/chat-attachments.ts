import apiClient from '@/lib/api/client';

export interface UploadedChatAttachment {
  id: string;
  name: string;
  kind: 'image' | 'file';
  mime_type: string;
  size_bytes: number;
  file_url: string;
  document_id?: string | null;
  bucket?: string | null;
  storage_key?: string | null;
  preview_text?: string | null;
  preview_source?: string | null;
  summary?: string | null;
  ops_domain: 'finance' | 'engineering' | 'growth' | 'legal';
  uploaded_by: string;
}

export async function uploadChatAttachment(
  file: File,
  businessProfileId: string,
  opsDomain: 'finance' | 'engineering' | 'growth' | 'legal',
): Promise<UploadedChatAttachment> {
  const form = new FormData();
  form.append('business_profile_id', businessProfileId);
  form.append('ops_domain', opsDomain);
  form.append('file', file);

  const response = await apiClient.post<UploadedChatAttachment>('/api/v1/chat-attachments/uploads', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
}
