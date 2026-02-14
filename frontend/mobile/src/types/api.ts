export interface Task {
  id: string;
  summary: string;
  status: string;
  task_type: string;
  confidence_score: number | null;
  created_at?: string | null;
  verified_at?: string | null;
  extracted_data?: Record<string, any>;
  tags?: string[];
  business_profile_id?: string | null;
  deep_link_path?: string;
}

export interface NotificationItem {
  id: string;
  title: string;
  message?: string | null;
  type: string;
  is_read: boolean;
  created_at: string;
  task_id?: string | null;
  business_profile_id?: string | null;
  data?: Record<string, unknown>;
}

export interface BusinessProfile {
  id: string;
  name: string;
  industry?: string | null;
}
