import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  BellRing,
  Eye,
  MailQuestion,
  RotateCcw,
  Shield,
  ShieldCheck,
  ShieldX,
  Trash2,
  UserCog,
  Users,
  X,
  Zap,
} from 'lucide-react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useAuth } from '@/lib/auth/auth-context';
import {
  ACTIVE_PROFILE_STORAGE_KEY,
  getActiveImpersonationSession,
  IMPERSONATION_CHANGE_EVENT,
  setImpersonationSession,
  type ImpersonationSession,
} from '@/lib/auth/impersonation';

type SignupStatusFilter = 'all' | 'pending_approval' | 'approved' | 'rejected';
type QueuedActionType = 'approve' | 'reject' | 'delete';

interface ConsoleUserMembership {
  profile_id: string;
  profile_name: string;
  role: string;
  joined_at: string | null;
}

interface ConsoleUser {
  id: string;
  email: string;
  full_name: string | null;
  is_superadmin: boolean;
  signup_status: string;
  signup_business_name: string | null;
  signup_industry: string | null;
  signup_job_role: string | null;
  signup_requested_at: string | null;
  approval_requested_at: string | null;
  details_reminder_count: number;
  details_last_reminder_at: string | null;
  admin_nudge_count: number;
  admin_last_nudged_at: string | null;
  approved_by: string | null;
  approved_by_email: string | null;
  approved_at: string | null;
  approval_notes: string | null;
  last_sign_in_at: string | null;
  auth_created_at: string | null;
  created_at: string;
  updated_at: string | null;
  memberships: ConsoleUserMembership[];
}

interface QueuedAction {
  type: QueuedActionType;
  userId: string;
  notes: string | null;
  label: string;
}

interface ConsoleUsersProps {
  embedded?: boolean;
}

const ACTION_UNDO_WINDOW_MS = 7000;

export function ConsoleUsers({ embedded = false }: ConsoleUsersProps) {
  const { user: currentUser } = useAuth();
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<SignupStatusFilter>('all');
  const [users, setUsers] = useState<ConsoleUser[]>([]);
  const [activeUserId, setActiveUserId] = useState<string | null>(null);
  const [manageUserId, setManageUserId] = useState<string | null>(null);
  const [manageNotes, setManageNotes] = useState('');
  const [queuedAction, setQueuedAction] = useState<QueuedAction | null>(null);
  const [impersonation, setImpersonation] = useState<ImpersonationSession | null>(() =>
    getActiveImpersonationSession(String(currentUser?.id || '').trim() || null)
  );
  const queuedActionTimerRef = useRef<number | null>(null);

  const clearQueuedTimer = () => {
    if (queuedActionTimerRef.current !== null) {
      window.clearTimeout(queuedActionTimerRef.current);
      queuedActionTimerRef.current = null;
    }
  };

  const clearQueuedAction = () => {
    clearQueuedTimer();
    setQueuedAction(null);
  };

  const loadUsers = async () => {
    setLoading(true);
    try {
      const response = await apiClient.get('/api/v1/admin/console-users');
      const allUsers = response.data as ConsoleUser[];

      if (statusFilter === 'all') {
        setUsers(allUsers);
      } else {
        setUsers(allUsers.filter((user) => user.signup_status === statusFilter));
      }
    } catch {
      addToast('Failed to load console users', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadUsers();
  }, [statusFilter]);

  useEffect(() => {
    return () => {
      clearQueuedTimer();
    };
  }, []);

  useEffect(() => {
    const syncImpersonation = () => {
      setImpersonation(getActiveImpersonationSession(String(currentUser?.id || '').trim() || null));
    };

    syncImpersonation();
    window.addEventListener('storage', syncImpersonation);
    window.addEventListener(IMPERSONATION_CHANGE_EVENT, syncImpersonation as EventListener);

    return () => {
      window.removeEventListener('storage', syncImpersonation);
      window.removeEventListener(IMPERSONATION_CHANGE_EVENT, syncImpersonation as EventListener);
    };
  }, [currentUser?.id]);

  const managedUser = useMemo(
    () => users.find((user) => user.id === manageUserId) || null,
    [manageUserId, users]
  );

  useEffect(() => {
    if (!manageUserId) {
      return;
    }
    if (!managedUser) {
      setManageUserId(null);
      setManageNotes('');
    }
  }, [manageUserId, managedUser]);

  useEffect(() => {
    if (!manageUserId) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setManageUserId(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [manageUserId]);

  const formatDate = (value: string | null, fallback = '—') => {
    if (!value) {
      return fallback;
    }
    return new Date(value).toLocaleString();
  };

  const resolveUserCreatedAt = (user: ConsoleUser) => user.auth_created_at || user.created_at;
  const resolveImpersonationProfileId = (user: ConsoleUser) =>
    user.memberships.find((membership) => membership.role === 'owner')?.profile_id || user.memberships[0]?.profile_id || null;

  const statusBadge = (status: string) => {
    if (status === 'approved') {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-[#c9a07a]/20 px-2.5 py-1 text-xs font-medium text-[#8b6841]">
          <CheckCircle2 className="h-3 w-3" />
          Approved
        </span>
      );
    }
    if (status === 'rejected') {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-600">
          <ShieldX className="h-3 w-3" />
          Rejected
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#ffc800]/20 px-2.5 py-1 text-xs font-medium text-[#a97d00]">
        <MailQuestion className="h-3 w-3" />
        Pending
      </span>
    );
  };

  const userRole = (user: ConsoleUser) => {
    if (user.is_superadmin) {
      return 'Superadmin';
    }
    if (user.memberships.some((membership) => membership.role === 'owner')) {
      return 'Owner';
    }
    return 'Member';
  };

  const ownerMemberships = (memberships: ConsoleUserMembership[]) =>
    memberships.length === 0 ? (
      <span className="text-xs text-muted-foreground">No business assigned</span>
    ) : (
      <span className="text-xs">
        {memberships.map((membership) => `${membership.profile_name} (${membership.role})`).join(' | ')}
      </span>
    );

  const openManageDialog = (user: ConsoleUser) => {
    setManageUserId(user.id);
    setManageNotes(user.approval_notes || '');
  };

  const approveNow = async (userId: string, approvalNotes: string | null) => {
    try {
      setActiveUserId(userId);
      await apiClient.post(`/api/v1/admin/signup-requests/${userId}/approve`, {
        approval_notes: approvalNotes,
      });
      addToast('User approved', 'success');
      await loadUsers();
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to approve user', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const rejectNow = async (userId: string, approvalNotes: string | null) => {
    try {
      setActiveUserId(userId);
      await apiClient.post(`/api/v1/admin/signup-requests/${userId}/reject`, {
        approval_notes: approvalNotes || 'Rejected by superadmin from Console Users.',
      });
      addToast('User rejected', 'success');
      await loadUsers();
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to reject user', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const deleteNow = async (userId: string) => {
    try {
      setActiveUserId(userId);
      await apiClient.delete(`/api/v1/admin/console-users/${userId}`);
      addToast('User deleted', 'success');
      if (manageUserId === userId) {
        setManageUserId(null);
        setManageNotes('');
      }
      await loadUsers();
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to delete user', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const runQueuedAction = async (action: QueuedAction) => {
    clearQueuedAction();
    if (action.type === 'approve') {
      await approveNow(action.userId, action.notes);
      return;
    }
    if (action.type === 'reject') {
      await rejectNow(action.userId, action.notes);
      return;
    }
    await deleteNow(action.userId);
  };

  const queueAction = (action: QueuedAction) => {
    clearQueuedAction();
    setQueuedAction(action);
    queuedActionTimerRef.current = window.setTimeout(() => {
      void runQueuedAction(action);
    }, ACTION_UNDO_WINDOW_MS);
    addToast(`${action.label} queued. Undo is available for 7 seconds.`, 'success');
  };

  const handleApprove = (userId: string, approvalNotes: string | null = null) => {
    queueAction({
      type: 'approve',
      userId,
      notes: approvalNotes,
      label: 'Approve user',
    });
  };

  const handleReject = async (userId: string, approvalNotes: string | null = null) => {
    const shouldReject = await confirm({
      title: 'Reject user signup?',
      message: 'This will queue rejection. You can undo for 7 seconds.',
      confirmText: 'Queue Reject',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldReject) {
      return;
    }

    queueAction({
      type: 'reject',
      userId,
      notes: approvalNotes,
      label: 'Reject user',
    });
  };

  const handleDelete = async (userId: string) => {
    const shouldDelete = await confirm({
      title: 'Delete user record?',
      message: 'This will queue deletion. You can undo for 7 seconds before it is executed.',
      confirmText: 'Queue Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDelete) {
      return;
    }

    queueAction({
      type: 'delete',
      userId,
      notes: null,
      label: 'Delete user',
    });
  };

  const undoQueuedAction = () => {
    if (!queuedAction) {
      return;
    }
    clearQueuedAction();
    addToast('Queued action cancelled', 'success');
  };

  const handleNudge = async (user: ConsoleUser) => {
    try {
      setActiveUserId(user.id);
      const response = await apiClient.post(`/api/v1/admin/signup-requests/${user.id}/nudge`);
      const target = response?.data?.nudge_target === 'admin_review' ? 'admin reviewers' : 'the user';
      addToast(`Nudge sent to ${target}`, 'success');
      await loadUsers();
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to send nudge', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const handleSuperadminToggle = async (user: ConsoleUser) => {
    const makeSuperadmin = !user.is_superadmin;
    const shouldContinue = await confirm({
      title: makeSuperadmin ? 'Make this user superadmin?' : 'Remove superadmin access?',
      message: makeSuperadmin
        ? 'This grants global Overlord permissions.'
        : 'This removes global Overlord permissions.',
      confirmText: makeSuperadmin ? 'Make Superadmin' : 'Remove Superadmin',
      cancelText: 'Cancel',
      destructive: !makeSuperadmin,
    });
    if (!shouldContinue) {
      return;
    }

    try {
      setActiveUserId(user.id);
      await apiClient.patch(`/api/v1/admin/console-users/${user.id}/superadmin`, {
        is_superadmin: makeSuperadmin,
      });
      addToast(makeSuperadmin ? 'User promoted to superadmin' : 'Superadmin access removed', 'success');
      await loadUsers();
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to update superadmin role', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const handleImpersonate = async (user: ConsoleUser) => {
    if (!currentUser?.id) {
      addToast('You must be signed in to impersonate a user', 'error');
      return;
    }
    if (user.signup_status !== 'approved') {
      addToast('Only approved users can be impersonated', 'warning');
      return;
    }

    try {
      setActiveUserId(user.id);
      const response = await apiClient.post(`/api/v1/admin/impersonate/${user.id}`);
      const impersonatedUser = response.data?.impersonated_user as
        | { id?: string; email?: string; full_name?: string | null }
        | undefined;

      if (!impersonatedUser?.id || !impersonatedUser.email) {
        throw new Error('Impersonation payload was incomplete');
      }

      const defaultProfileId = resolveImpersonationProfileId(user);
      const existingSession = getActiveImpersonationSession(String(currentUser.id));
      const previousProfileId =
        existingSession?.previousProfileId ??
        (String(localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim() || null);
      if (defaultProfileId) {
        localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, defaultProfileId);
      } else {
        localStorage.removeItem(ACTIVE_PROFILE_STORAGE_KEY);
      }

      setImpersonationSession({
        adminUserId: String(currentUser.id),
        userId: impersonatedUser.id,
        email: impersonatedUser.email,
        fullName: impersonatedUser.full_name || null,
        startedAt: new Date().toISOString(),
        previousProfileId,
      });
      addToast(`Now viewing the app as ${impersonatedUser.email}`, 'success');
      setManageUserId(null);
      navigate('/', { replace: true });
      window.setTimeout(() => window.location.reload(), 0);
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || 'Failed to impersonate user', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const usersTableSection = (
    <div className="rounded-xl border border-[#c9a07a]/30 bg-card/95 p-4 shadow-sm">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <label htmlFor="console-users-status-filter" className="text-sm text-muted-foreground">
            Status
          </label>
          <select
            id="console-users-status-filter"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value as SignupStatusFilter)}
            className="rounded border border-[#c9a07a]/40 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/40"
          >
            <option value="all">All</option>
            <option value="pending_approval">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>
        </div>
        <p className="text-xs text-muted-foreground">
          <ShieldCheck className="mr-1 inline-block h-3 w-3" />
          Note: Business owner and role management is handled inside business profiles.
        </p>
      </div>

      {loading ? (
        <div className="py-6 text-center text-sm text-muted-foreground">Loading users...</div>
      ) : users.length === 0 ? (
        <div className="py-8 text-center text-sm text-muted-foreground">
          No users found for selected status.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-gradient-to-r from-[#fffbef] to-[#fff3d6] text-left text-sm">
                <th className="px-4 py-3 font-medium">User</th>
                <th className="px-4 py-3 font-medium">Role</th>
                <th className="px-4 py-3 font-medium">Businesses</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Created</th>
                <th className="px-4 py-3 font-medium">Last Sign-In</th>
                <th className="px-4 py-3 font-medium">Requested</th>
                <th className="px-4 py-3 font-medium text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.id} className="border-t border-border">
                  <td className="px-4 py-3">
                    <p className="font-medium text-foreground">{user.email}</p>
                    <p className="text-xs text-muted-foreground">
                      {user.full_name || 'No name'} {user.signup_business_name ? `• ${user.signup_business_name}` : ''}
                    </p>
                    {(user.details_reminder_count > 0 || user.admin_nudge_count > 0) && (
                      <p className="text-[11px] text-muted-foreground">
                        reminders: {user.details_reminder_count || 0}, nudges: {user.admin_nudge_count || 0}
                      </p>
                    )}
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">{userRole(user)}</td>
                  <td className="px-4 py-3">{ownerMemberships(user.memberships)}</td>
                  <td className="px-4 py-3">{statusBadge(user.signup_status)}</td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">{formatDate(resolveUserCreatedAt(user))}</td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">
                    {formatDate(user.last_sign_in_at, 'Never')}
                  </td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">{formatDate(user.signup_requested_at)}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => void handleImpersonate(user)}
                        disabled={
                          activeUserId === user.id ||
                          user.signup_status !== 'approved' ||
                          impersonation?.userId === user.id
                        }
                        title={user.signup_status !== 'approved' ? 'Only approved users can be impersonated' : undefined}
                        className="inline-flex items-center gap-1 rounded bg-primary/10 px-2.5 py-1.5 text-xs text-primary transition hover:bg-primary hover:text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Eye className="h-3 w-3" />
                        {impersonation?.userId === user.id ? 'Impersonating' : 'Impersonate'}
                      </button>
                      <button
                        type="button"
                        onClick={() => openManageDialog(user)}
                        className="inline-flex items-center gap-1 rounded bg-[#c9a07a]/15 px-2.5 py-1.5 text-xs text-[#8a6840] transition hover:bg-[#c9a07a]/30"
                      >
                        <UserCog className="h-3 w-3" />
                        Manage
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );

  const ownershipNoteSection = (
    <div className="rounded-xl border border-[#ffc800]/40 bg-[#fff9e6] p-4">
      <p className="text-xs text-muted-foreground">
        <Users className="mr-2 inline-block h-3.5 w-3.5" />
        Business owners can add/remove team members from Business Profiles, while console-level approval ensures account onboarding is validated.
      </p>
    </div>
  );

  const queuedActionBanner = queuedAction ? (
    <div className="fixed bottom-5 right-5 z-[1250] w-full max-w-md rounded-xl border border-[#c9a07a]/35 bg-card p-4 shadow-xl">
      <p className="text-sm font-semibold text-foreground">{queuedAction.label} is queued</p>
      <p className="mt-1 text-xs text-muted-foreground">Auto-runs in 7 seconds. Undo or run now.</p>
      <div className="mt-3 flex items-center justify-end gap-2">
        <button
          type="button"
          onClick={undoQueuedAction}
          className="inline-flex items-center gap-1 rounded bg-muted px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-secondary"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Undo
        </button>
        <button
          type="button"
          onClick={() => void runQueuedAction(queuedAction)}
          className="inline-flex items-center gap-1 rounded bg-[#FFC800]/30 px-3 py-1.5 text-xs font-medium text-[#6b5300] transition hover:bg-[#FFC800]/45"
        >
          <Zap className="h-3.5 w-3.5" />
          Run Now
        </button>
      </div>
    </div>
  ) : null;

  const manageUserDialog = managedUser ? (
    <div className="fixed inset-0 z-[1100] flex items-center justify-center p-4">
      <button
        type="button"
        className="absolute inset-0 bg-black/40 backdrop-blur-sm"
        onClick={() => setManageUserId(null)}
        aria-label="Close user management dialog"
      />
      <div className="relative z-10 w-full max-w-3xl overflow-hidden rounded-2xl border border-border bg-card shadow-2xl">
        <div className="border-b border-border bg-gradient-to-r from-[#fff7e8] to-card px-5 py-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Console User</p>
              <h3 className="mt-1 text-lg font-semibold text-foreground">{managedUser.email}</h3>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                {statusBadge(managedUser.signup_status)}
                <span className="inline-flex items-center rounded-full bg-muted px-2.5 py-1 text-xs font-medium text-muted-foreground">
                  {userRole(managedUser)}
                </span>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setManageUserId(null)}
              className="rounded-md border border-border bg-background p-2 text-muted-foreground transition hover:text-foreground"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="space-y-5 px-5 py-5">
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-border bg-background p-4">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Business Profile</p>
              <p className="mt-2 text-sm text-foreground">{managedUser.signup_business_name || 'Unknown'}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {managedUser.signup_industry || 'Industry missing'} • {managedUser.signup_job_role || 'Role missing'}
              </p>
            </div>
            <div className="rounded-xl border border-border bg-background p-4">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Timeline</p>
              <p className="mt-2 text-xs text-muted-foreground">Account created: {formatDate(resolveUserCreatedAt(managedUser))}</p>
              <p className="mt-1 text-xs text-muted-foreground">Last sign-in: {formatDate(managedUser.last_sign_in_at, 'Never')}</p>
              <p className="mt-1 text-xs text-muted-foreground">Requested: {formatDate(managedUser.signup_requested_at)}</p>
              <p className="mt-1 text-xs text-muted-foreground">Approved: {formatDate(managedUser.approved_at)}</p>
              <p className="mt-1 text-xs text-muted-foreground">Approved by: {managedUser.approved_by_email || '—'}</p>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-background p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Impersonation</p>
            <p className="mt-1 text-sm text-muted-foreground">
              View the app using this user&apos;s business scope and permissions. Business-level impersonation is disabled.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleImpersonate(managedUser)}
                disabled={
                  activeUserId === managedUser.id ||
                  managedUser.signup_status !== 'approved' ||
                  impersonation?.userId === managedUser.id
                }
                className="inline-flex items-center gap-1 rounded bg-primary/10 px-3 py-1.5 text-xs font-medium text-primary transition hover:bg-primary hover:text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Eye className="h-3.5 w-3.5" />
                {impersonation?.userId === managedUser.id ? 'Impersonating' : 'Impersonate User'}
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-background p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Superadmin Access</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Promote trusted operators when they should manage global console settings.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleSuperadminToggle(managedUser)}
                disabled={activeUserId === managedUser.id}
                className="inline-flex items-center gap-1 rounded bg-[#c9a07a]/20 px-3 py-1.5 text-xs font-medium text-[#6f5433] transition hover:bg-[#c9a07a]/30 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Shield className="h-3.5 w-3.5" />
                {managedUser.is_superadmin ? 'Remove Superadmin' : 'Make Superadmin'}
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-background p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Signup Review</p>
            <textarea
              value={manageNotes}
              onChange={(event) => setManageNotes(event.target.value)}
              placeholder="Optional approval or rejection notes"
              className="mt-3 min-h-20 w-full rounded border border-[#c9a07a]/35 bg-card px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/35"
            />
            <div className="mt-3 flex flex-wrap gap-2">
              {managedUser.signup_status === 'pending_approval' && (
                <>
                  <button
                    type="button"
                    onClick={() => handleNudge(managedUser)}
                    disabled={activeUserId === managedUser.id}
                    className="inline-flex items-center gap-1 rounded bg-[#c9a07a]/20 px-3 py-1.5 text-xs font-medium text-[#6f5433] transition hover:bg-[#c9a07a]/30 disabled:opacity-50"
                  >
                    <BellRing className="h-3.5 w-3.5" />
                    Nudge
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleReject(managedUser.id, manageNotes || null)}
                    disabled={activeUserId === managedUser.id}
                    className="inline-flex items-center gap-1 rounded bg-rose-100 px-3 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-200 disabled:opacity-50"
                  >
                    <ShieldX className="h-3.5 w-3.5" />
                    Reject
                  </button>
                  <button
                    type="button"
                    onClick={() => handleApprove(managedUser.id, manageNotes || null)}
                    disabled={activeUserId === managedUser.id}
                    className="inline-flex items-center gap-1 rounded bg-[#FFC800]/25 px-3 py-1.5 text-xs font-medium text-[#6b5300] transition hover:bg-[#FFC800]/40 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Approve
                  </button>
                </>
              )}
              {managedUser.signup_status === 'approved' && (
                <button
                  type="button"
                  onClick={() => navigate('/admin/businesses')}
                  className="inline-flex items-center gap-1 rounded bg-[#c9a07a]/15 px-3 py-1.5 text-xs font-medium text-[#8a6840] transition hover:bg-[#c9a07a]/30"
                >
                  <UserCog className="h-3.5 w-3.5" />
                  Manage in Businesses
                </button>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-rose-200 bg-rose-50/60 p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-rose-700">Danger Zone</p>
            <p className="mt-1 text-xs text-rose-700/90">
              Delete is available only for pending or rejected console users.
            </p>
            <button
              type="button"
              onClick={() => void handleDelete(managedUser.id)}
              disabled={activeUserId === managedUser.id || managedUser.signup_status === 'approved'}
              className="mt-3 inline-flex items-center gap-1 rounded bg-rose-100 px-3 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-200 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Delete User
            </button>
          </div>
        </div>
      </div>
    </div>
  ) : null;

  if (embedded) {
    return (
      <section className="space-y-4">
        <div>
          <h2 className="text-xl font-semibold text-foreground">Console Users</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Manage all Console users and owner-level approval state.
          </p>
        </div>
        {usersTableSection}
        {ownershipNoteSection}
        {manageUserDialog}
        {queuedActionBanner}
      </section>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-b from-[#fffaf0] via-background to-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card/90 px-4 py-4 backdrop-blur md:px-8">
        <div className="mx-auto flex max-w-7xl items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold text-foreground">Console Users</h1>
            <p className="mt-1 text-sm text-muted-foreground">Manage all Console users and signup approvals.</p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => navigate('/admin/businesses')}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-muted-foreground hover:text-foreground"
            >
              ← Back to Admin
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-7xl space-y-4 px-4 py-6 md:px-8">
        {usersTableSection}
        {ownershipNoteSection}
      </div>
      {manageUserDialog}
      {queuedActionBanner}
    </div>
  );
}
