export interface TaskCardParityFixture {
  id: string;
  summary: string;
  status: string;
  confidence: number;
  amount?: number | null;
  currency?: string | null;
  tags?: string[];
  createdAt?: string | null;
  extractedData?: Record<string, unknown>;
}

export interface InboxThreadParityFixture {
  id: string;
  title: string;
  preview: string;
  updatedAt: string;
  messageCount: number;
  tags?: string[];
}

export interface LiveParityFixture {
  opsDomain: 'finance' | 'engineering' | 'growth' | 'legal';
  researchActive: boolean;
  bookkeeperActive: boolean;
  growthActive: boolean;
  lastCheckedAt: string;
}

export interface MoreParityFixture {
  activeProfileName: string;
  profileCount: number;
  currentMonth: string;
  opsDomain: 'finance' | 'engineering' | 'growth' | 'legal';
}
