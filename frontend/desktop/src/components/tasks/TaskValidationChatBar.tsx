import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { Beaker, Camera, ChevronDown, ChevronUp, FileText, Image, Link2, Monitor, Plus, Radar, Send, Terminal, UserPlus } from 'lucide-react';
import type { Task } from './TaskCard';
import { buildSeedContext, parseAgentIntent, type ViewMode } from '@/lib/tasks/agent-intent';
import { cn } from '@/lib/utils';
import { getToolsIntendedForOpsDomain } from '@/lib/context-studio/intended-tools';
import { useToast } from '@/components/ui/toaster';
import { HoverTooltip } from '@/components/ui/hover-tooltip';
import { useDesktopVoiceMode } from '@/lib/voice/use-desktop-voice-mode';
import { useBusiness } from '@/lib/business-context';
import {
  chooseDesktopWorkspace,
  detectLocalRuntimeClientPlatform,
  hydrateDesktopLocalRuntimePrefs,
  isPlaceholderWorkspacePath,
  persistDesktopLocalRuntimePrefs,
  readDeveloperWorkerPrefs,
  readTaskChatExecutionTarget,
  readTaskChatPermissionProfile,
  requestDesktopLocalSystemAccessApproval,
} from '@/lib/local-runtime/preferences';

interface TaskValidationChatBarProps {
  opsDomain?: 'finance' | 'engineering' | 'growth';
  viewMode: ViewMode;
  currentTask: Task | null;
  selectedTask: Task | null;
  visibleTasks: Task[];
  laneCounts: Record<'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed', number>;
  onApprove: (taskId: string) => Promise<void> | void;
  onReject: (taskId: string) => Promise<void> | void;
  onSkip: (taskId: string) => Promise<void> | void;
  onContext: (taskId: string) => Promise<void> | void;
  onAsk: (seed: string, query: string, taskId?: string) => Promise<void> | void;
  onError: (message: string) => void;
  onAttachBankStatement?: (file: File) => Promise<void> | void;
  bankStatementUploadBusy?: boolean;
  voiceModeVisible?: boolean;
  voiceModeEnabled?: boolean;
  voiceModePending?: boolean;
  voiceModePreview?: boolean;
  onVoiceModeRequested?: () => Promise<void> | void;
  extraActions?: Array<{
    id: string;
    label: string;
    onClick: () => Promise<void> | void;
    disabled?: boolean;
    tone?: 'default' | 'approve' | 'reject' | 'neutral' | 'accent';
  }>;
}

type ExecutionTarget = 'cloud' | 'local_project';
type PermissionProfile = 'default' | 'full';

type MentionSuggestion = {
  key: string;
  command: string;
  label: string;
  description?: string;
  icon: React.ReactNode;
};

function getMentionBounds(text: string, cursor: number): { start: number; end: number } | null {
  if (!text) return null;
  const end = Math.max(0, Math.min(cursor, text.length));
  let i = end - 1;
  while (i >= 0 && !/\s/.test(text[i] || '')) i--;
  const start = i + 1;
  if (text[start] !== '@') return null;
  return { start, end };
}

function appendCommand(text: string, command: string): string {
  if (!text.trim()) return `${command} `;
  if (text.endsWith(' ')) return `${text}${command} `;
  return `${text} ${command} `;
}

function VoiceModeGlyph({ active, busy }: { active: boolean; busy: boolean }) {
  return (
    <span
      className={cn(
        'inline-flex h-4 w-4 items-end justify-center gap-0.5',
        (active || busy) && 'motion-safe:animate-pulse'
      )}
      aria-hidden="true"
    >
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-2.5' : active ? 'h-2' : 'h-1.5 opacity-75')} />
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-4' : active ? 'h-3.5' : 'h-2.5 opacity-85')} />
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-3' : active ? 'h-4' : 'h-3 opacity-90')} />
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-2' : active ? 'h-2.5' : 'h-2 opacity-80')} />
    </span>
  );
}

export function TaskValidationChatBar({
  opsDomain = 'finance',
  viewMode,
  currentTask,
  selectedTask,
  visibleTasks,
  laneCounts,
  onApprove,
  onReject,
  onSkip,
  onContext,
  onAsk,
  onError,
  onAttachBankStatement,
  bankStatementUploadBusy = false,
  voiceModeVisible = false,
  voiceModeEnabled = false,
  voiceModePending = false,
  voiceModePreview = false,
  onVoiceModeRequested,
  extraActions,
}: TaskValidationChatBarProps) {
  const { addToast } = useToast();
  const { activeProfile } = useBusiness();
  const [input, setInput] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [caretPos, setCaretPos] = useState<number>(0);
  const [mentionSelectedIndex, setMentionSelectedIndex] = useState(0);
  const [mentionDismissed, setMentionDismissed] = useState(false);
  const [toolsMenuOpen, setToolsMenuOpen] = useState(false);
  const [composerCollapsed, setComposerCollapsed] = useState(false);
  const composerRef = useRef<HTMLDivElement | null>(null);
  const suppressNextSuggestionClickRef = useRef(false);
  const statementFileInputRef = useRef<HTMLInputElement | null>(null);
  const statementImageInputRef = useRef<HTMLInputElement | null>(null);
  const statementCameraInputRef = useRef<HTMLInputElement | null>(null);
  const [executionTarget, setExecutionTarget] = useState<ExecutionTarget>(() => readTaskChatExecutionTarget());
  const [permissionProfile, setPermissionProfile] = useState<PermissionProfile>(() => readTaskChatPermissionProfile());
  const [workspacePath, setWorkspacePath] = useState(() => readDeveloperWorkerPrefs().workspacePath);

  const clientPlatform = useMemo<'desktop' | 'web'>(() => {
    const platform = detectLocalRuntimeClientPlatform();
    return platform === 'desktop' ? 'desktop' : 'web';
  }, []);
  const isMobileClient = useMemo(() => {
    const ua = typeof navigator !== 'undefined' ? navigator.userAgent.toLowerCase() : '';
    return ua.includes('iphone') || ua.includes('ipad') || ua.includes('android') || ua.includes('mobile');
  }, []);
  const localModeAllowed = clientPlatform === 'desktop';
  const canAttachStatement = Boolean(onAttachBankStatement) && !bankStatementUploadBusy;
  const cameraCaptureEnabled = false;
  const primaryAttachLabel = isMobileClient ? 'Camera' : 'Screenshot';
  const shouldRenderVoiceMode = !isMobileClient && voiceModeVisible;
  const voiceModeDesktopOnly = clientPlatform !== 'desktop';
  const voiceDelegatedToContextStudio = typeof onVoiceModeRequested === 'function';

  const openStatementPicker = useCallback(
    (mode: 'camera' | 'photos' | 'files') => {
      if (!onAttachBankStatement || bankStatementUploadBusy) return;
      if (mode === 'camera') {
        // Camera/screenshot capture disabled for now in action bar.
        return;
      }
      if (mode === 'photos') {
        statementImageInputRef.current?.click();
        return;
      }
      statementFileInputRef.current?.click();
    },
    [bankStatementUploadBusy, onAttachBankStatement]
  );

  const handleStatementInputChange = useCallback(
    async (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.currentTarget.value = '';
      if (!file || !onAttachBankStatement) return;
      await onAttachBankStatement(file);
    },
    [onAttachBankStatement]
  );

  const targetTask = useMemo(() => {
    if (viewMode === 'swipe') return currentTask;
    return selectedTask || visibleTasks[0] || null;
  }, [viewMode, currentTask, selectedTask, visibleTasks]);

  const executionHint = useMemo(() => {
    if (executionTarget !== 'local_project') return 'Cloud runtime';
    if (!localModeAllowed) return 'Local mode disabled on web';
    if (isPlaceholderWorkspacePath(workspacePath)) return 'Choose a local workspace when you start a local action';
    return `Local runtime (${workspacePath})`;
  }, [executionTarget, localModeAllowed, workspacePath]);

  const currentMention = useMemo(() => {
    const bounds = getMentionBounds(input, caretPos);
    if (!bounds) return '';
    return input.slice(bounds.start, bounds.end);
  }, [caretPos, input]);

  useEffect(() => {
    if (!localModeAllowed) return;
    void hydrateDesktopLocalRuntimePrefs().then((prefs) => {
      if (!prefs) return;
      setExecutionTarget(prefs.executionTarget);
      setPermissionProfile(prefs.permissionProfile);
      setWorkspacePath(prefs.workspacePath);
    });
  }, [localModeAllowed]);

  const insertMention = useCallback(
    (command: string) => {
      setInput((prev) => {
        const bounds = getMentionBounds(prev, caretPos);
        if (!bounds) return prev;
        const next = `${prev.slice(0, bounds.start)}${command} ${prev.slice(bounds.end)}`;
        return next.replace(/\s{2,}/g, ' ');
      });

      const nextCaret = (() => {
        const bounds = getMentionBounds(input, caretPos);
        if (!bounds) return caretPos;
        return bounds.start + command.length + 1;
      })();

      setCaretPos(nextCaret);
      requestAnimationFrame(() => {
        const el = textareaRef.current;
        if (!el) return;
        try {
          el.focus();
          el.setSelectionRange(nextCaret, nextCaret);
        } catch {
          // ignore
        }
      });
    },
    [caretPos, input]
  );

  const applySuggestionSelection = useCallback(
    (suggestion: MentionSuggestion, idx: number, mode: 'tools' | 'mention') => {
      setMentionSelectedIndex(idx);
      if (mode === 'tools') {
        setInput((prev) => appendCommand(prev, suggestion.command).replace(/\s{2,}/g, ' '));
        requestAnimationFrame(() => {
          const el = textareaRef.current;
          if (!el) return;
          try {
            el.focus();
            const nextPos = el.value.length;
            setCaretPos(nextPos);
            el.setSelectionRange(nextPos, nextPos);
          } catch {
            // ignore
          }
        });
      } else {
        insertMention(suggestion.command);
      }
      setToolsMenuOpen(false);
    },
    [insertMention]
  );

  const buildSuggestions = useCallback(
    (needleRaw: string): MentionSuggestion[] => {
      if (!needleRaw.startsWith('@')) return [];
      const needle = needleRaw.toLowerCase();

      const suggestions: MentionSuggestion[] = [];

    // Always available: developer worker attach (handled inside Context Studio on send)
    if (['@developer', '@dev', '@developer-worker', '@dev-worker', '@developer_worker'].some((c) => c.startsWith(needle))) {
      suggestions.push({
        key: 'developer_worker',
        command: '@developer',
        label: 'Developer Worker',
        description: 'Attach local/cloud runtime tools in Context Studio',
        icon: (
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
            <Terminal className="h-4 w-4" />
          </span>
        ),
      });
    }

    const intended = new Set(getToolsIntendedForOpsDomain(opsDomain));
    if (intended.has('github') && '@github'.startsWith(needle)) {
      suggestions.push({
        key: 'github',
        command: '@github',
        label: 'GitHub',
        description: 'Repos and pull requests',
        icon: (
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
            <Link2 className="h-4 w-4" />
          </span>
        ),
      });
    }
    if (intended.has('linear') && '@linear'.startsWith(needle)) {
      suggestions.push({
        key: 'linear',
        command: '@linear',
        label: 'Linear',
        description: 'Issues and workflow',
        icon: (
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
            <Link2 className="h-4 w-4" />
          </span>
        ),
      });
    }
    if (intended.has('notion') && '@notion'.startsWith(needle)) {
      suggestions.push({
        key: 'notion',
        command: '@notion',
        label: 'Notion',
        description: 'Docs and databases',
        icon: (
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
            <Link2 className="h-4 w-4" />
          </span>
        ),
      });
    }
    if (intended.has('accounting') && '@accounting'.startsWith(needle)) {
      suggestions.push({
        key: 'accounting',
        command: '@accounting',
        label: 'Accounting',
        description: 'Use connected accounting integration context',
        icon: (
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
            <FileText className="h-4 w-4" />
          </span>
        ),
      });
    }

    if (opsDomain === 'growth') {
      if (['@radar', '@demand-radar', '@growth_radar'].some((c) => c.startsWith(needle))) {
        suggestions.push({
          key: 'growth_radar',
          command: '@radar',
          label: 'Demand Radar',
          description: 'Scan for fresh demand signals',
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
              <Radar className="h-4 w-4" />
            </span>
          ),
        });
      }
      if (['@experiment', '@market-sim', '@market-simulation', '@growth_experiment'].some((c) => c.startsWith(needle))) {
        suggestions.push({
          key: 'growth_experiment',
          command: '@experiment',
          label: 'Experiment Lab',
          description: 'Run a growth experiment',
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
              <Beaker className="h-4 w-4" />
            </span>
          ),
        });
      }
      if (['@lead', '@apply-lead', '@lead-apply', '@apply_lead'].some((c) => c.startsWith(needle))) {
        suggestions.push({
          key: 'growth_lead',
          command: '@lead',
          label: 'Lead',
          description: 'Apply current context to a pinned lead',
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-secondary/60 text-foreground/70">
              <UserPlus className="h-4 w-4" />
            </span>
          ),
        });
      }
    }

      return suggestions;
    },
    [opsDomain]
  );

  const mentionSuggestions: MentionSuggestion[] = useMemo(() => buildSuggestions(currentMention), [buildSuggestions, currentMention]);
  const toolsSuggestions: MentionSuggestion[] = useMemo(() => buildSuggestions('@'), [buildSuggestions]);

  useEffect(() => {
    setMentionSelectedIndex(0);
    if (mentionDismissed) setMentionDismissed(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentMention]);

  const suggestionsOpen = !mentionDismissed && mentionSuggestions.length > 0;
  const toolsOpen = toolsMenuOpen && toolsSuggestions.length > 0;

  useEffect(() => {
    if (!toolsOpen && !suggestionsOpen) return;

    const handleOutside = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (composerRef.current && composerRef.current.contains(target)) return;
      setToolsMenuOpen(false);
      setMentionDismissed(true);
    };

    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('touchstart', handleOutside, { passive: true });
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('touchstart', handleOutside);
    };
  }, [suggestionsOpen, toolsOpen]);

  const submitCommand = useCallback(async (rawText: string) => {
    const text = rawText.trim();
    if (!text || isSubmitting) return;
    setIsSubmitting(true);

    try {
      const intent = parseAgentIntent(text);
      if (intent.action !== 'ask' && !targetTask) {
        onError('Select a task first or switch to swipe mode.');
        return;
      }

      switch (intent.action) {
        case 'approve':
          await onApprove(targetTask!.id);
          setInput('');
          return;
        case 'reject':
          await onReject(targetTask!.id);
          setInput('');
          return;
        case 'skip':
          await onSkip(targetTask!.id);
          setInput('');
          return;
        case 'context':
          await onContext(targetTask!.id);
          setInput('');
          return;
        case 'ask': {
          const baseSeed = buildSeedContext(viewMode, targetTask, visibleTasks, laneCounts);
          const seed = `${baseSeed}\nExecution preference: target=${executionTarget}; permission_profile=${permissionProfile}; workspace_path=${workspacePath}.`;
          await onAsk(seed, text, targetTask?.id);
          return;
        }
      }
    } finally {
      setIsSubmitting(false);
    }
  }, [executionTarget, isSubmitting, laneCounts, onApprove, onAsk, onContext, onError, onReject, onSkip, permissionProfile, targetTask, viewMode, visibleTasks]);

  const submit = async () => {
    await submitCommand(input);
    setInput('');
  };

  const openSystemAccessSettings = useCallback(
    async (reason: 'manual' | 'elevated' = 'manual') => {
      const opener = window.electron?.openFullDiskAccessSettings;
      if (typeof opener !== 'function') {
        addToast('Open macOS System Settings > Privacy & Security > Full Disk Access to approve local system access.', 'info');
        return;
      }
      const opened = await opener();
      addToast(
        opened
          ? reason === 'elevated'
            ? 'Review Full Disk Access in System Settings to approve local full access.'
            : 'Opened System Settings for Full Disk Access.'
          : 'Open macOS System Settings > Privacy & Security > Full Disk Access to approve local system access.',
        opened ? 'info' : 'warning',
      );
    },
    [addToast]
  );

  const chooseWorkspace = useCallback(async (): Promise<string | null> => {
    if (!window.electron?.chooseWorkspace) {
      addToast('Workspace selection is available in the desktop app only.', 'warning');
      return null;
    }
    try {
      const selected = await chooseDesktopWorkspace();
      if (!selected) return null;
      setWorkspacePath(selected);
      await persistDesktopLocalRuntimePrefs({
        executionTarget,
        permissionProfile,
        workspacePath: selected,
      });
      addToast(`Using local workspace: ${selected}`, 'success');
      return selected;
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to select local workspace';
      addToast(message, 'error');
      return null;
    }
  }, [addToast, executionTarget, permissionProfile]);

  const setTarget = (value: ExecutionTarget) => {
    const apply = async () => {
      const next = value === 'local_project' && !localModeAllowed ? 'cloud' : value;
      let nextWorkspacePath = workspacePath;
      if (next === 'local_project' && isPlaceholderWorkspacePath(workspacePath)) {
        const selected = await chooseWorkspace();
        if (!selected) {
          setExecutionTarget('cloud');
          await persistDesktopLocalRuntimePrefs({
            executionTarget: 'cloud',
            permissionProfile,
            workspacePath,
          });
          addToast('Select a local workspace to continue in local mode.', 'info');
          return;
        }
        nextWorkspacePath = selected;
      }
      setExecutionTarget(next);
      await persistDesktopLocalRuntimePrefs({
        executionTarget: next,
        permissionProfile,
        workspacePath: nextWorkspacePath,
      });
    };
    void apply();
  };

  const setPermission = (value: PermissionProfile) => {
    const apply = async () => {
      if (localModeAllowed && executionTarget === 'local_project' && value === 'full') {
        const approval = await requestDesktopLocalSystemAccessApproval(workspacePath);
        if (approval && !approval.approved) {
          if (approval.settingsOpened) {
            addToast('Review Full Disk Access in System Settings, then enable Full access again.', 'info');
          } else {
            addToast('Full local access was not approved.', 'warning');
          }
          setPermissionProfile('default');
          await persistDesktopLocalRuntimePrefs({
            executionTarget,
            permissionProfile: 'default',
            workspacePath,
          });
          return;
        }
        if (approval?.approved) {
          await openSystemAccessSettings('elevated');
        }
      }

      setPermissionProfile(value);
      await persistDesktopLocalRuntimePrefs({
        executionTarget,
        permissionProfile: value,
        workspacePath,
      });
    };

    void apply();
  };

  const ensureVoiceLocalPreflight = useCallback(async (): Promise<boolean> => {
    if (!localModeAllowed || executionTarget !== 'local_project') return true;
    let effectiveWorkspacePath = workspacePath;
    if (isPlaceholderWorkspacePath(workspacePath)) {
      const selected = await chooseWorkspace();
      if (!selected) {
        addToast('Select a local workspace to use Voice Mode locally.', 'info');
        return false;
      }
      effectiveWorkspacePath = selected;
    }
    if (permissionProfile === 'full') {
      const approval = await requestDesktopLocalSystemAccessApproval(effectiveWorkspacePath);
      if (approval && !approval.approved) {
        if (approval.settingsOpened) {
          addToast('Review Full Disk Access in System Settings, then try Voice Mode again.', 'info');
        } else {
          addToast('Full local access was not approved.', 'warning');
        }
        return false;
      }
      if (approval?.approved) {
        await openSystemAccessSettings('elevated');
      }
    }
    return true;
  }, [addToast, executionTarget, localModeAllowed, openSystemAccessSettings, permissionProfile, workspacePath, chooseWorkspace]);

  const {
    active: voiceActive,
    busy: voiceBusy,
    helperText: voiceHelperText,
    title: voiceButtonTitle,
    actionable: voiceActionable,
    toggle: toggleVoiceMode,
  } = useDesktopVoiceMode({
    visible: shouldRenderVoiceMode && !voiceDelegatedToContextStudio,
    configured: voiceModeEnabled,
    accessPending: voiceModePending,
    desktopOnly: voiceModeDesktopOnly,
    preview: voiceModePreview,
    businessProfileId: activeProfile?.id ?? null,
    opsDomain,
    taskId: targetTask?.id ?? null,
    contextId: targetTask?.id ?? null,
    threadId: null,
    addToast,
    onBeforeStart: ensureVoiceLocalPreflight,
    onError,
  });

  const effectiveVoiceActive = voiceDelegatedToContextStudio ? false : voiceActive;
  const effectiveVoiceBusy = voiceDelegatedToContextStudio ? false : voiceBusy;
  const effectiveVoiceActionable = voiceDelegatedToContextStudio
    ? shouldRenderVoiceMode && voiceModeEnabled && !voiceModePending
    : voiceActionable;
  const effectiveVoiceButtonTitle = voiceDelegatedToContextStudio
    ? 'Open Context Studio and start Voice Mode'
    : voiceButtonTitle;
  const effectiveVoiceHelperText = voiceDelegatedToContextStudio
    ? 'Voice starts in Context Studio live shell.'
    : voiceHelperText;

  const handleVoiceButtonClick = useCallback(() => {
    if (voiceDelegatedToContextStudio) {
      void onVoiceModeRequested?.();
      return;
    }
    toggleVoiceMode();
  }, [onVoiceModeRequested, toggleVoiceMode, voiceDelegatedToContextStudio]);

  const toggleComposerCollapsed = useCallback(() => {
    setComposerCollapsed((prev) => {
      const next = !prev;
      if (next) {
        setToolsMenuOpen(false);
        setMentionDismissed(true);
      } else {
        requestAnimationFrame(() => textareaRef.current?.focus());
      }
      return next;
    });
  }, []);

  return (
    <div className="border-t border-border bg-card px-4 py-3">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-1.5">
        {extraActions && extraActions.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {extraActions.map((action) => (
              <button
                key={action.id}
                type="button"
                onClick={action.onClick}
                disabled={action.disabled || isSubmitting}
                className={cn(
                  'rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors',
                  action.disabled || isSubmitting
                    ? 'border-border bg-secondary/50 text-muted-foreground cursor-not-allowed'
                    : action.tone === 'approve'
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                      : action.tone === 'reject'
                        ? 'border-red-200 bg-red-50 text-red-700 hover:bg-red-100'
                        : action.tone === 'neutral'
                          ? 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                          : action.tone === 'accent'
                            ? 'border-[hsl(var(--primary,28_41%_63%)/0.25)] bg-[hsl(var(--accent,28_30%_95%))] text-[hsl(var(--primary,28_41%_63%))] hover:bg-secondary/70'
                            : 'border-border bg-card text-foreground hover:bg-secondary/70'
                )}
              >
                {action.label}
              </button>
            ))}
          </div>
        )}
        <div className="flex min-h-7 flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px]">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-muted-foreground/80">Continue in</span>
            <select
              value={executionTarget}
              onChange={(e) => setTarget(e.target.value as ExecutionTarget)}
              className="h-8 rounded-md border border-border bg-background px-2.5 text-[11px] text-foreground"
            >
              <option value="cloud">Cloud</option>
              <option value="local_project" disabled={!localModeAllowed}>
                Local
              </option>
            </select>
            {executionTarget === 'local_project' ? (
              <>
                <span className="text-muted-foreground/80">Permissions</span>
                <select
                  value={permissionProfile}
                  onChange={(e) => setPermission(e.target.value as PermissionProfile)}
                  className="h-8 rounded-md border border-border bg-background px-2.5 text-[11px] text-foreground"
                >
                  <option value="default">Partial access</option>
                  <option value="full">Full access</option>
                </select>
              </>
            ) : null}
            <span className="text-muted-foreground/65">{executionHint}</span>
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={toggleComposerCollapsed}
              className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] font-medium text-muted-foreground/85 transition-colors hover:bg-secondary/50 hover:text-foreground"
              aria-expanded={!composerCollapsed}
              aria-label={composerCollapsed ? 'Show validation chat box' : 'Hide validation chat box'}
              title={composerCollapsed ? 'Show chat' : 'Hide chat'}
            >
              {composerCollapsed ? (
                <>
                  <ChevronUp className="h-3.5 w-3.5" />
                  <span>Show chat</span>
                </>
              ) : (
                <>
                  <ChevronDown className="h-3.5 w-3.5" />
                  <span>Hide chat</span>
                </>
              )}
            </button>
            <span className="text-muted-foreground/80">Esc to exit chat</span>
          </div>
        </div>
        {!composerCollapsed ? (
          <div
            ref={composerRef}
            className="flex items-end gap-2.5 rounded-2xl border border-border bg-card px-3 py-2.5 shadow-sm transition-shadow focus-within:border-primary/40 focus-within:shadow-[0_0_0_3px_hsl(var(--primary)/0.10)]"
          >
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setToolsMenuOpen((v) => !v);
                  setMentionDismissed(false);
                  requestAnimationFrame(() => textareaRef.current?.focus());
                }}
                className="inline-flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl border border-border bg-card text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
                aria-label="Open tools"
                title="Tools"
              >
                <Plus className="h-4 w-4" />
              </button>
              <div className="relative w-full flex-1">
               {toolsOpen || suggestionsOpen ? (
                 <div className="absolute bottom-full left-0 right-0 z-50 mb-2 overflow-hidden rounded-2xl border border-border bg-card shadow-lg">
                   <div className="px-3 py-2 text-[10px] font-semibold text-muted-foreground/70">Tools</div>
                   <div className="px-3 pb-2">
                     <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => openStatementPicker('camera')}
                          disabled={!canAttachStatement || !cameraCaptureEnabled}
                          className={cn(
                            'flex-1 rounded-xl border px-3 py-2 text-[12px] font-semibold transition-colors',
                            canAttachStatement && cameraCaptureEnabled
                              ? 'border-border bg-[hsl(var(--accent,28_30%_95%))] text-foreground hover:bg-secondary/50'
                              : 'border-border bg-secondary/30 text-muted-foreground/70 cursor-not-allowed'
                          )}
                          title="Camera/Screenshot currently unavailable"
                        >
                          <span className="inline-flex items-center justify-center gap-1.5">
                            {isMobileClient ? <Camera className="h-3.5 w-3.5" /> : <Monitor className="h-3.5 w-3.5" />}
                            {primaryAttachLabel}
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={() => openStatementPicker('photos')}
                          disabled={!canAttachStatement}
                          className={cn(
                            'flex-1 rounded-xl border px-3 py-2 text-[12px] font-semibold transition-colors',
                            canAttachStatement
                              ? 'border-border bg-[hsl(var(--accent,28_30%_95%))] text-foreground hover:bg-secondary/50'
                              : 'border-border bg-secondary/30 text-muted-foreground/70 cursor-not-allowed'
                          )}
                          title="Select statement photo"
                        >
                         <span className="inline-flex items-center justify-center gap-1.5">
                           <Image className="h-3.5 w-3.5" />
                           Photos
                         </span>
                       </button>
                        <button
                          type="button"
                          onClick={() => openStatementPicker('files')}
                          disabled={!canAttachStatement}
                          className={cn(
                            'flex-1 rounded-xl border px-3 py-2 text-[12px] font-semibold transition-colors',
                            canAttachStatement
                              ? 'border-border bg-[hsl(var(--accent,28_30%_95%))] text-foreground hover:bg-secondary/50'
                              : 'border-border bg-secondary/30 text-muted-foreground/70 cursor-not-allowed'
                          )}
                          title="Select statement PDF"
                        >
                          <span className="inline-flex items-center justify-center gap-1.5">
                            <FileText className="h-3.5 w-3.5" />
                            {bankStatementUploadBusy ? 'Processing...' : 'Files'}
                          </span>
                        </button>
                     </div>
                   </div>
                   <div className="max-h-[240px] overflow-auto">
                     {(toolsOpen ? toolsSuggestions : mentionSuggestions).map((suggestion, idx) => (
                       <button
                         key={suggestion.key}
                         type="button"
                         onPointerDown={(e) => {
                           e.preventDefault();
                           suppressNextSuggestionClickRef.current = true;
                           applySuggestionSelection(suggestion, idx, toolsOpen ? 'tools' : 'mention');
                         }}
                         onClick={(e) => {
                           e.preventDefault();
                           if (suppressNextSuggestionClickRef.current) {
                             suppressNextSuggestionClickRef.current = false;
                             return;
                           }
                           applySuggestionSelection(suggestion, idx, toolsOpen ? 'tools' : 'mention');
                         }}
                         onKeyDown={(e) => {
                           if (e.key !== 'Enter' && e.key !== ' ') return;
                           e.preventDefault();
                           applySuggestionSelection(suggestion, idx, toolsOpen ? 'tools' : 'mention');
                         }}
                        className={cn(
                          'flex w-full items-center gap-3 px-3 py-2 text-left transition-colors',
                          idx === mentionSelectedIndex ? 'bg-secondary/60' : 'hover:bg-secondary/60'
                        )}
                      >
                        <div className="flex-shrink-0">{suggestion.icon}</div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-[12px] font-semibold text-foreground">{suggestion.label}</span>
                            <span className="flex-shrink-0 font-mono text-[11px] text-muted-foreground">
                              {suggestion.command}
                            </span>
                          </div>
                          {suggestion.description ? (
                            <div className="mt-0.5 truncate text-[11px] text-muted-foreground/75">{suggestion.description}</div>
                          ) : null}
                        </div>
                      </button>
                    ))}
                  </div>
                  <div className="border-t border-border px-3 py-2 text-[10px] text-muted-foreground/60">
                    Use ↑↓ to select, Enter to insert, Esc to close
                  </div>
                </div>
              ) : null}

              <textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                  setCaretPos(e.target.selectionStart ?? e.target.value.length);
                  if (mentionDismissed) setMentionDismissed(false);
                }}
                onClick={(e) => {
                  const el = e.currentTarget;
                  setCaretPos(el.selectionStart ?? el.value.length);
                }}
                onKeyDown={(e) => {
                  if (toolsOpen && e.key === 'Escape') {
                    e.preventDefault();
                    e.stopPropagation();
                    setToolsMenuOpen(false);
                    return;
                  }
                  const activeSuggestions = toolsOpen ? toolsSuggestions : mentionSuggestions;
                  if ((toolsOpen || suggestionsOpen) && activeSuggestions.length > 0) {
                    if (e.key === 'ArrowDown') {
                      e.preventDefault();
                      setMentionSelectedIndex((prev) => (prev + 1) % activeSuggestions.length);
                      return;
                    }
                    if (e.key === 'ArrowUp') {
                      e.preventDefault();
                      setMentionSelectedIndex((prev) => (prev - 1 + activeSuggestions.length) % activeSuggestions.length);
                      return;
                    }
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      const picked = activeSuggestions[mentionSelectedIndex] ?? activeSuggestions[0];
                      if (picked) {
                        const nextIdx = activeSuggestions.findIndex((item) => item.key === picked.key);
                        applySuggestionSelection(
                          picked,
                          nextIdx >= 0 ? nextIdx : mentionSelectedIndex,
                          toolsOpen ? 'tools' : 'mention'
                        );
                      }
                      return;
                    }
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    e.stopPropagation(); // prevent global Esc from closing the chat; Esc should close the tool menu first
                    setMentionDismissed(true);
                    setToolsMenuOpen(false);
                    return;
                  }
                  }

                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    submit();
                  }
                }}
                rows={1}
                placeholder="Ask about active task, or type approve/reject/skip/context..."
                className="max-h-32 min-h-[36px] w-full flex-1 resize-none bg-transparent py-0.5 text-[14px] leading-relaxed text-foreground outline-none placeholder:text-muted-foreground/50"
              />
            </div>
          </div>
          <HoverTooltip
            content={shouldRenderVoiceMode ? effectiveVoiceHelperText || effectiveVoiceButtonTitle : undefined}
            align="end"
            bubbleClassName="max-w-none whitespace-nowrap"
          >
            <button
              type="button"
              onClick={handleVoiceButtonClick}
              aria-pressed={effectiveVoiceActive}
              aria-disabled={!shouldRenderVoiceMode || !effectiveVoiceActionable || effectiveVoiceBusy}
              disabled={!shouldRenderVoiceMode || !effectiveVoiceActionable}
              title={effectiveVoiceButtonTitle}
              className={cn(
                'inline-flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl border transition-all',
                !shouldRenderVoiceMode
                  ? 'hidden'
                  : effectiveVoiceActive
                    ? 'border-[hsl(var(--primary,28_41%_63%))] bg-[hsl(var(--primary,28_41%_63%))] text-white shadow-sm'
                    : voiceModePending || !effectiveVoiceActionable
                      ? 'border-border bg-card text-muted-foreground/60 cursor-not-allowed'
                      : effectiveVoiceActionable
                        ? 'border-border bg-card text-[hsl(var(--primary,28_41%_63%))] hover:bg-secondary/60'
                        : 'border-border bg-card text-muted-foreground/60 cursor-not-allowed'
              )}
            >
              <VoiceModeGlyph active={effectiveVoiceActive} busy={effectiveVoiceBusy} />
            </button>
          </HoverTooltip>
          <button
            type="button"
            onClick={submit}
            disabled={!input.trim() || isSubmitting}
            className={cn(
              'inline-flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl transition-all',
              input.trim() && !isSubmitting
                ? 'bg-[hsl(var(--primary,28_41%_63%))] text-white shadow-sm hover:shadow-md hover:-translate-y-px active:translate-y-0'
                : 'bg-[hsl(var(--accent,28_30%_95%))] text-[hsl(var(--primary,28_41%_63%)/0.40)] cursor-not-allowed'
            )}
            aria-label="Send validation command"
          >
            <Send className="h-4 w-4" />
          </button>
          </div>
        ) : null}
        <input
          ref={statementCameraInputRef}
          type="file"
          accept="image/*"
          capture="environment"
          className="hidden"
          onChange={handleStatementInputChange}
        />
        <input
          ref={statementImageInputRef}
          type="file"
          accept="image/*,.heic,.heif"
          className="hidden"
          onChange={handleStatementInputChange}
        />
        <input
          ref={statementFileInputRef}
          type="file"
          accept=".pdf,application/pdf"
          className="hidden"
          onChange={handleStatementInputChange}
        />
      </div>
    </div>
  );
}
