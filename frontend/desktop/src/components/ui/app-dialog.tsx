import { createPortal } from 'react-dom';
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { createContext, useContext } from 'react';
import { AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import { cn } from '@/lib/utils';

type AppDialogMode = 'alert' | 'confirm' | 'prompt' | 'select';
type AppDialogResult<T extends AppDialogMode> = T extends 'prompt'
  ? string | null
  : T extends 'select'
    ? string | null
  : T extends 'alert'
    ? void
    : boolean;

type AppDialogSelectOption = {
  value: string;
  label: string;
  description?: ReactNode;
};

type AppDialogRequest<T extends AppDialogMode = AppDialogMode> = {
  mode: T;
  title: string;
  message?: ReactNode;
  inputLabel?: string;
  defaultValue?: string;
  placeholder?: string;
  options?: AppDialogSelectOption[];
  confirmText?: string;
  cancelText?: string;
  destructive?: boolean;
  resolve: (value: AppDialogResult<T>) => void;
};

interface AppDialogContextValue {
  alert: (options: Omit<AppDialogRequest<'alert'>, 'mode' | 'resolve'>) => Promise<void>;
  confirm: (options: Omit<AppDialogRequest<'confirm'>, 'mode' | 'resolve'>) => Promise<boolean>;
  prompt: (options: Omit<AppDialogRequest<'prompt'>, 'mode' | 'resolve'>) => Promise<string | null>;
  select: (options: Omit<AppDialogRequest<'select'>, 'mode' | 'resolve'>) => Promise<string | null>;
}

const AppDialogContext = createContext<AppDialogContextValue | undefined>(undefined);

function normalizeClass(
  mode: AppDialogMode,
  destructive?: boolean
) {
  if (destructive) {
    return {
      icon: <AlertTriangle className="h-5 w-5 text-[hsl(var(--destructive))]" />,
      iconBg: 'bg-[hsl(var(--destructive)/0.15)]',
      confirmClass: 'bg-[hsl(var(--destructive))] text-[hsl(var(--destructive-foreground))] hover:opacity-90',
    } as const;
  }

  if (mode === 'alert') {
    return {
      icon: <Info className="h-5 w-5 text-[hsl(var(--chat-accent,28_41%_63%))]" />,
      iconBg: 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))]',
      confirmClass: 'bg-[hsl(var(--chat-accent,28_41%_63%))] text-[hsl(var(--chat-accent-foreground,0_0%_100%))] hover:opacity-90',
    } as const;
  }

  return {
    icon: <CheckCircle2 className="h-5 w-5 text-[hsl(var(--chat-accent,28_41%_63%))]" />,
    iconBg: 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))]',
    confirmClass: 'bg-[hsl(var(--chat-accent,28_41%_63%))] text-[hsl(var(--chat-accent-foreground,0_0%_100%))] hover:opacity-90',
  } as const;
}

export function AppDialogProvider({ children }: { children: ReactNode }) {
  const [dialog, setDialog] = useState<AppDialogRequest | null>(null);
  const [inputValue, setInputValue] = useState('');

  const openDialog = useCallback(<T extends AppDialogMode>(
    request: Omit<AppDialogRequest<T>, 'resolve'>
  ): Promise<AppDialogResult<T>> => {
    return new Promise((resolve) => {
      setDialog({
        ...(request as AppDialogRequest<T>),
        // Persist a single runtime resolve function; we only ever call it with
        // values compatible with the active dialog mode.
        resolve: resolve as AppDialogRequest['resolve'],
      });
      if (request.mode === 'prompt') {
        setInputValue((request.defaultValue || '').trim());
      } else if (request.mode === 'select') {
        const fallback = String((request.options || [])[0]?.value || '').trim();
        setInputValue((request.defaultValue || fallback || '').trim());
      } else {
        setInputValue('');
      }
    }) as Promise<AppDialogResult<T>>;
  }, []);

  const alert = useCallback((options: Omit<AppDialogRequest<'alert'>, 'mode' | 'resolve'>) =>
    openDialog({ ...options, mode: 'alert' }), [openDialog]);

  const confirm = useCallback((options: Omit<AppDialogRequest<'confirm'>, 'mode' | 'resolve'>) =>
    openDialog({ ...options, mode: 'confirm' }), [openDialog]);

  const prompt = useCallback((options: Omit<AppDialogRequest<'prompt'>, 'mode' | 'resolve'>) =>
    openDialog({ ...options, mode: 'prompt' }), [openDialog]);
  const select = useCallback((options: Omit<AppDialogRequest<'select'>, 'mode' | 'resolve'>) =>
    openDialog({ ...options, mode: 'select' }), [openDialog]);

  const handleCancel = useCallback(() => {
    setDialog((current) => {
      if (current) {
        const value = current.mode === 'prompt' || current.mode === 'select'
          ? null
          : current.mode === 'alert'
            ? undefined
            : false;
        current.resolve(value as any);
      }
      return null;
    });
  }, []);

  const handleConfirm = useCallback(() => {
    setDialog((current) => {
      if (current) {
        const value = current.mode === 'prompt'
          ? ((inputValue || '').trim() || null)
          : current.mode === 'select'
            ? ((inputValue || '').trim() || null)
          : current.mode === 'alert'
            ? undefined
            : true;
        current.resolve(value as any);
      }
      return null;
    });
  }, [inputValue]);

  const ctx = useMemo<AppDialogContextValue>(() => ({
    alert,
    confirm,
    prompt,
    select,
  }), [alert, confirm, prompt, select]);

  const messageElement = useMemo(() => {
    if (!dialog) {
      return null;
    }

    const style = normalizeClass(dialog.mode || 'confirm', dialog.destructive);

    return (
      <div
        className="fixed inset-0 z-[1190] grid place-items-center p-4"
        role="dialog"
        aria-labelledby="app-dialog-title"
        aria-modal="true"
      >
        <button
          type="button"
          aria-label="Dismiss dialog"
          className="absolute inset-0 bg-black/35 backdrop-blur-sm z-0"
          onClick={handleCancel}
        />
        <div className="relative z-10 w-[min(90vw,28rem)] rounded-xl border border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)]">
          <div className="px-5 py-4 border-b border-[hsl(var(--chat-border,30_10%_90%))] flex items-start gap-3">
            <div className={cn(
              'mt-0.5 inline-flex h-9 w-9 items-center justify-center rounded-xl transition-colors',
              style.iconBg
            )}>
              {style.icon}
            </div>
            <div className="flex-1">
              <h3 id="app-dialog-title" className="text-base font-semibold text-foreground">
                {dialog?.title}
              </h3>
              {dialog?.message && (
                <div className="mt-1 text-sm text-muted-foreground leading-relaxed">
                  {typeof dialog.message === 'string' ? (
                    <p className="whitespace-pre-wrap">{dialog.message}</p>
                  ) : (
                    dialog.message
                  )}
                </div>
              )}
            </div>
          </div>

          {(dialog?.mode === 'prompt') && (
            <div className="px-5 py-4 space-y-1.5">
              {dialog?.inputLabel && (
                <label className="text-xs font-medium text-muted-foreground">
                  {dialog.inputLabel}
                </label>
              )}
              <input
                autoFocus
                value={inputValue}
                onChange={(event) => setInputValue(event.target.value)}
                placeholder={dialog?.placeholder}
                className="w-full rounded-lg border border-[hsl(var(--chat-border,30_10%_90%))] bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-[hsl(var(--chat-accent,28_41%_63%))/0.5]"
              />
            </div>
          )}

          {(dialog?.mode === 'select') && (
            <div className="px-5 py-4 space-y-2">
              {dialog?.inputLabel && (
                <label className="text-xs font-medium text-muted-foreground">
                  {dialog.inputLabel}
                </label>
              )}
              <div className="max-h-56 space-y-2 overflow-y-auto rounded-lg border border-[hsl(var(--chat-border,30_10%_90%))] bg-background p-2">
                {(dialog.options || []).map((option) => {
                  const selected = String(inputValue) === String(option.value);
                  return (
                    <button
                      key={option.value}
                      type="button"
                      onClick={() => setInputValue(String(option.value))}
                      className={cn(
                        'w-full rounded-lg border px-3 py-2 text-left transition-colors',
                        selected
                          ? 'border-[hsl(var(--chat-accent,28_41%_63%))] bg-[hsl(var(--chat-accent-soft,28_30%_95%))]'
                          : 'border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,28_30%_95%))]'
                      )}
                    >
                      <div className="text-sm font-medium text-foreground">{option.label}</div>
                      {option.description ? (
                        <div className="mt-0.5 text-xs text-muted-foreground">{option.description}</div>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="px-5 py-3 border-t border-[hsl(var(--chat-border,30_10%_90%))] flex justify-end gap-2">
            {(dialog?.mode === 'confirm' || dialog?.mode === 'prompt' || dialog?.mode === 'select') && (
              <button
                type="button"
                onClick={handleCancel}
                className="px-3 py-2 rounded-lg border border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-sm text-muted-foreground transition-colors hover:bg-[hsl(var(--chat-accent-soft,28_30%_95%))] hover:text-foreground"
              >
                {dialog?.cancelText || 'Cancel'}
              </button>
            )}
            <button
              type="button"
              onClick={handleConfirm}
              disabled={dialog?.mode === 'select' && !(inputValue || '').trim()}
              className={cn(
                "px-3 py-2 rounded-lg text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
                style.confirmClass
              )}
            >
              {dialog?.confirmText || (dialog?.mode === 'prompt' ? 'Submit' : dialog?.mode === 'select' ? 'Select' : 'Confirm')}
            </button>
          </div>
        </div>
      </div>
    );
  }, [dialog, handleCancel, handleConfirm, inputValue]);


  useEffect(() => {
    if (!dialog) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        handleCancel();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [dialog, handleCancel]);

  return (
    <AppDialogContext.Provider value={ctx}>
      {children}
      {dialog && createPortal(messageElement, document.body)}
    </AppDialogContext.Provider>
  );
}

export function useAppDialog() {
  const context = useContext(AppDialogContext);
  if (!context) {
    throw new Error('useAppDialog must be used within AppDialogProvider');
  }
  return context;
}
