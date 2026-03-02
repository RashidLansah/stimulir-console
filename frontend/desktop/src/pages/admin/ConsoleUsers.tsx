import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  BellRing,
  MailQuestion,
  ShieldCheck,
  ShieldX,
  Trash2,
  Users,
  UserCog,
} from 'lucide-react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';

type SignupStatusFilter = 'all' | 'pending_approval' | 'approved' | 'rejected';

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
  created_at: string;
  updated_at: string | null;
  memberships: ConsoleUserMembership[];
}

interface ConsoleUsersProps {
  embedded?: boolean;
}

export function ConsoleUsers({ embedded = false }: ConsoleUsersProps) {
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<SignupStatusFilter>('all');
  const [users, setUsers] = useState<ConsoleUser[]>([]);
  const [activeUserId, setActiveUserId] = useState<string | null>(null);

  const loadUsers = async () => {
    setLoading(true);
    try {
      const response = await apiClient.get('/api/v1/admin/console-users');
      const allUsers = response.data as ConsoleUser[];

      if (statusFilter === 'all') {
        setUsers(allUsers);
      } else {
        setUsers(allUsers.filter((u) => u.signup_status === statusFilter));
      }
    } catch (error) {
      addToast('Failed to load console users', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadUsers();
  }, [statusFilter]);

  const statusBadge = (status: string) => {
    if (status === 'approved') {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-[#c9a07a]/20 px-2.5 py-1 text-xs font-medium text-[#8b6841]">
          <CheckCircle2 className="w-3 h-3" />
          Approved
        </span>
      );
    }
    if (status === 'rejected') {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-600">
          <ShieldX className="w-3 h-3" />
          Rejected
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#ffc800]/20 px-2.5 py-1 text-xs font-medium text-[#a97d00]">
        <MailQuestion className="w-3 h-3" />
        Pending
      </span>
    );
  };

  const ownerMemberships = (memberships: ConsoleUserMembership[]) => (
    memberships.length === 0 ? (
      <span className="text-xs text-muted-foreground">No business assigned</span>
    ) : (
      <span className="text-xs">
        {memberships.map((membership) => `${membership.profile_name} (${membership.role})`).join(' | ')}
      </span>
    )
  );

  const userRole = (user: ConsoleUser) => (
    user.is_superadmin
      ? 'Superadmin'
      : user.memberships.some((m) => m.role === 'owner')
        ? 'Owner'
        : 'Member'
  );

  const handleApprove = async (userId: string) => {
    try {
      setActiveUserId(userId);
      await apiClient.post(`/api/v1/admin/signup-requests/${userId}/approve`, {
        approval_notes: null,
      });
      addToast('User approved', 'success');
      await loadUsers();
    } catch (error) {
      addToast('Failed to approve user', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const handleReject = async (userId: string) => {
    try {
      setActiveUserId(userId);
      const shouldReject = await confirm({
        title: 'Reject user signup?',
        message: 'This will set the user status to rejected. They can be approved again only by submitting a new request.',
        confirmText: 'Reject',
        cancelText: 'Cancel',
        destructive: true,
      });
      if (!shouldReject) {
        setActiveUserId(null);
        return;
      }

      await apiClient.post(`/api/v1/admin/signup-requests/${userId}/reject`, {
        approval_notes: 'Rejected by superadmin from Console Users.',
      });
      addToast('User rejected', 'success');
      await loadUsers();
    } catch (error) {
      addToast('Failed to reject user', 'error');
    } finally {
      setActiveUserId(null);
    }
  };

  const handleDelete = async (userId: string) => {
    const shouldDelete = await confirm({
      title: 'Delete user record?',
      message: 'This removes the user from console-level onboarding records. They can sign up again later.',
      confirmText: 'Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDelete) return;

    try {
      setActiveUserId(userId);
      await apiClient.delete(`/api/v1/admin/console-users/${userId}`);
      addToast('User deleted', 'success');
      await loadUsers();
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to delete user', 'error');
    } finally {
      setActiveUserId(null);
    }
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
                onChange={(e) => setStatusFilter(e.target.value as SignupStatusFilter)}
                className="rounded border border-[#c9a07a]/40 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/40"
              >
                <option value="all">All</option>
                <option value="pending_approval">Pending</option>
                <option value="approved">Approved</option>
                <option value="rejected">Rejected</option>
              </select>
            </div>
            <p className="text-xs text-muted-foreground">
              <ShieldCheck className="inline-block h-3 w-3 mr-1" />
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
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {user.signup_requested_at
                          ? new Date(user.signup_requested_at).toLocaleString()
                          : '—'}
                      </td>
                      <td className="px-4 py-3">
                        {user.signup_status === 'pending_approval' ? (
                          <div className="flex items-center justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => handleNudge(user)}
                              disabled={activeUserId === user.id}
                              className="inline-flex items-center gap-1 rounded bg-[#c9a07a]/20 px-2.5 py-1.5 text-xs text-[#6f5433] transition hover:bg-[#c9a07a]/30 disabled:opacity-50"
                            >
                              <BellRing className="h-3 w-3" />
                              Nudge
                            </button>
                            <button
                              type="button"
                              onClick={() => handleReject(user.id)}
                              disabled={activeUserId === user.id}
                              className="inline-flex items-center gap-1 rounded bg-rose-100 px-2.5 py-1.5 text-xs text-rose-700 transition hover:bg-rose-200 disabled:opacity-50"
                            >
                              <ShieldX className="h-3 w-3" />
                              Reject
                            </button>
                            <button
                              type="button"
                              onClick={() => handleApprove(user.id)}
                              disabled={activeUserId === user.id}
                              className="inline-flex items-center gap-1 rounded bg-[#FFC800]/20 px-2.5 py-1.5 text-xs font-medium text-[#6b5300] transition hover:bg-[#FFC800]/35 disabled:opacity-50"
                            >
                              <CheckCircle2 className="h-3 w-3" />
                              Approve
                            </button>
                            <button
                              type="button"
                              onClick={() => handleDelete(user.id)}
                              disabled={activeUserId === user.id}
                              className="inline-flex items-center gap-1 rounded bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
                            >
                              <Trash2 className="h-3 w-3" />
                              Delete
                            </button>
                          </div>
                        ) : user.signup_status === 'rejected' ? (
                          <div className="flex items-center justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => handleDelete(user.id)}
                              disabled={activeUserId === user.id}
                              className="inline-flex items-center gap-1 rounded bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
                            >
                              <Trash2 className="h-3 w-3" />
                              Delete
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => navigate('/admin/businesses')}
                            className="ml-auto inline-flex items-center gap-1 rounded bg-[#c9a07a]/15 px-2.5 py-1.5 text-xs text-[#8a6840] transition hover:bg-[#c9a07a]/30"
                          >
                            <UserCog className="h-3 w-3" />
                            Manage
                          </button>
                        )}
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
      </section>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-b from-[#fffaf0] via-background to-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card/90 px-4 md:px-8 py-4 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold text-foreground">Console Users</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Manage all Console users and signup approvals.
            </p>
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

      <div className="mx-auto max-w-7xl space-y-4 px-4 md:px-8 py-6">
        {usersTableSection}
        {ownershipNoteSection}
      </div>
    </div>
  );
}
