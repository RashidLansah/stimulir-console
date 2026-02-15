export type PinnedItemType = 'task' | 'continuation' | 'note';

export type PinnedItem = {
  id: string;
  type: PinnedItemType;
  title: string;
  subtitle?: string | null;
  json?: any;
  text?: string;
  created_at: string;
};
