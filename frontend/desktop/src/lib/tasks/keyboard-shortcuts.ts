export interface ShortcutInput {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
}

export function isSelectAllShortcut(input: ShortcutInput): boolean {
  const isModifier = input.ctrlKey || input.metaKey;
  return isModifier && input.key.toLowerCase() === 'a';
}
