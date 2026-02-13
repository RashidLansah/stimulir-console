export interface Task {
  id: string;
  summary: string;
  status: string;
  task_type: string;
  confidence_score: number;
}

export interface NotificationItem {
  id: string;
  title: string;
  message?: string | null;
  type: string;
  is_read: boolean;
  created_at: string;
}
