import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CheckCircle2, RefreshCw, UserX, AlertCircle, UserCheck, Trash2, BellRing } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import { useAppDialog } from '@/components/ui/app-dialog';

type SignupStatusFilter = 'pending_approval' | 'approved' | 'rejected';

interface SignupRequest {
  id: string;
  email: string;
  full_name: string | null;
  is_superadmin: boolean;
  signup_status: SignupStatusFilter;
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
  approved_at: string | null;
  approval_notes: string | null;
}

interface SignupRequestsProps {
  embedded?: boolean;
}

export function SignupRequests({ embedded = false }: SignupRequestsProps) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const [statusFilter, setStatusFilter] = useState<SignupStatusFilter>('pending_approval');
  const [requests, setRequests] = useState<SignupRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeRequestId, setActiveRequestId] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!user) {
      return;
    }

    const load = async () => {
      setLoading(true);
      try {
        const response = await apiClient.get('/api/v1/admin/signup-requests', {
          params: { status: statusFilter },
        });
        setRequests(response.data as SignupRequest[]);
      } catch (error) {
        addToast('Failed to load signup requests', 'error');
      } finally {
        setLoading(false);
      }
    };

    void load();
  }, [statusFilter, user, addToast]);

  const refreshNotes = (requestId: string, value: string) => {
    setNotes((prev) => ({
      ...prev,
      [requestId]: value,
    }));
  };

  const handleApprove = async (requestId: string) => {
    try {
      setActiveRequestId(requestId);
      await apiClient.post(`/api/v1/admin/signup-requests/${requestId}/approve`, {
        approval_notes: notes[requestId] || null,
      });
      addToast('Signup request approved', 'approve');
      setRequests((current) => current.filter((req) => req.id !== requestId));
    } catch (error) {
      addToast('Failed to approve request', 'error');
    } finally {
      setActiveRequestId(null);
    }
  };

  const handleReject = async (requestId: string) => {
    const shouldReject = await confirm({
      title: 'Reject signup request?',
      message: 'This will mark the request as rejected. You can still delete the record later.',
      confirmText: 'Reject',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldReject) {
      return;
    }
    try {
      setActiveRequestId(requestId);
      await apiClient.post(`/api/v1/admin/signup-requests/${requestId}/reject`, {
        approval_notes: notes[requestId] || null,
      });
      addToast('Signup request rejected', 'reject');
      setRequests((current) => current.filter((req) => req.id !== requestId));
    } catch (error) {
      addToast('Failed to reject request', 'error');
    } finally {
      setActiveRequestId(null);
    }
  };

  const handleDelete = async (requestId: string) => {
    const shouldDelete = await confirm({
      title: 'Delete signup user record?',
      message: 'This removes the console signup record. The person can sign up again later.',
      confirmText: 'Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDelete) {
      return;
    }

    try {
      setActiveRequestId(requestId);
      await apiClient.delete(`/api/v1/admin/console-users/${requestId}`);
      addToast('User deleted', 'success');
      setRequests((current) => current.filter((req) => req.id !== requestId));
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to delete user', 'error');
    } finally {
      setActiveRequestId(null);
    }
  };

  const handleNudge = async (request: SignupRequest) => {
    try {
      setActiveRequestId(request.id);
      const response = await apiClient.post(`/api/v1/admin/signup-requests/${request.id}/nudge`);
      const target = response?.data?.nudge_target === 'admin_review' ? 'admin reviewers' : 'the user';
      addToast(`Nudge sent to ${target}`, 'success');
      setRequests((current) =>
        current.map((row) => (row.id === request.id ? { ...row, ...(response.data as Partial<SignupRequest>) } : row))
      );
    } catch (error: any) {
      addToast(error?.response?.data?.detail || 'Failed to send nudge', 'error');
    } finally {
      setActiveRequestId(null);
    }
  };

  const statusBadge = (status: SignupStatusFilter) => {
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
          <UserX className="w-3 h-3" />
          Rejected
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#ffc800]/20 px-2.5 py-1 text-xs font-medium text-[#a97d00]">
        <RefreshCw className="w-3 h-3" />
        Pending
      </span>
    );
  };

  const content = (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            {!embedded && (
              <button
                onClick={() => navigate('/admin/businesses')}
                className="text-sm text-muted-foreground hover:text-foreground"
              >
                ← Back to Admin
              </button>
            )}
            <h1 className={embedded ? 'text-xl font-semibold text-foreground' : 'text-2xl font-semibold text-foreground'}>
              Signup Requests
            </h1>
            <p className="text-sm text-muted-foreground">
              Review user signup approvals before they can access the app.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <label className="text-sm text-muted-foreground" htmlFor="signup-status-filter">
              Status
            </label>
            <select
              id="signup-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as SignupStatusFilter)}
              className="rounded border border-[#c9a07a]/40 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/40"
            >
              <option value="pending_approval">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
            </select>
          </div>
      </div>

      {loading ? (
        <div className="rounded-xl border border-border bg-card p-6 text-center text-sm text-muted-foreground">
          Loading signup requests...
        </div>
      ) : requests.length === 0 ? (
        <div className="rounded-xl border border-border bg-card p-6 text-center text-sm text-muted-foreground">
          No requests found for this status.
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[#c9a07a]/30 bg-card/95 shadow-sm">
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-gradient-to-r from-[#fffae6] to-[#fff2d2] text-left">
                <th className="px-4 py-3 font-medium">Email</th>
                <th className="px-4 py-3 font-medium">Business</th>
                <th className="px-4 py-3 font-medium">Industry / Role</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Requested</th>
                <th className="px-4 py-3 font-medium">Follow-up</th>
                <th className="px-4 py-3 font-medium text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((request, index) => (
                <tr
                  key={request.id}
                  className={index % 2 === 0 ? 'bg-background/40' : 'bg-card'}
                >
                  <td className="px-4 py-3">
                    <div>
                      <p className="font-medium text-foreground">{request.email}</p>
                      <p className="text-xs text-muted-foreground">
                        {request.full_name || 'No name on file'}
                        {request.is_superadmin ? ' • Superadmin' : ''}
                      </p>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    {request.signup_business_name || 'Unknown'}
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">
                    <p>{request.signup_industry || '—'}</p>
                    <p>{request.signup_job_role || '—'}</p>
                  </td>
                  <td className="px-4 py-3">
                    {statusBadge(request.signup_status)}
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">
                    {request.signup_requested_at
                      ? new Date(request.signup_requested_at).toLocaleString()
                      : 'Unknown'}
                  </td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">
                    <p>User reminders: {request.details_reminder_count || 0}</p>
                    <p>Admin nudges: {request.admin_nudge_count || 0}</p>
                  </td>
                  <td className="px-4 py-3">
                    {request.signup_status === 'pending_approval' ? (
                      <div className="space-y-2">
                        <input
                          type="text"
                          value={notes[request.id] || ''}
                          onChange={(e) => refreshNotes(request.id, e.target.value)}
                          className="w-full rounded border border-[#c9a07a]/40 px-2 py-1 text-xs bg-background focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/35"
                          placeholder="Optional notes"
                        />
                        <div className="flex items-center justify-end gap-2">
                          <button
                            onClick={() => handleNudge(request)}
                            disabled={activeRequestId === request.id}
                            className="rounded bg-[#c9a07a]/20 px-2 py-1.5 text-xs font-medium text-[#6f5433] transition hover:bg-[#c9a07a]/30 disabled:opacity-60"
                          >
                            <BellRing className="w-3 h-3 inline mr-1" /> Nudge
                          </button>
                          <button
                            onClick={() => handleReject(request.id)}
                            disabled={activeRequestId === request.id}
                            className="rounded bg-rose-100 px-2 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-200 disabled:opacity-60"
                          >
                            <UserX className="w-3 h-3 inline mr-1" /> Reject
                          </button>
                          <button
                            onClick={() => handleApprove(request.id)}
                            disabled={activeRequestId === request.id}
                            className="rounded bg-[#FFC800]/20 px-2 py-1.5 text-xs font-medium text-[#6b5300] transition hover:bg-[#FFC800]/35 disabled:opacity-60"
                          >
                            <UserCheck className="w-3 h-3 inline mr-1" /> Approve
                          </button>
                          <button
                            onClick={() => handleDelete(request.id)}
                            disabled={activeRequestId === request.id}
                            className="rounded bg-rose-50 px-2 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-60"
                          >
                            <Trash2 className="w-3 h-3 inline mr-1" /> Delete
                          </button>
                        </div>
                      </div>
                    ) : request.signup_status === 'rejected' ? (
                      <div className="flex items-center justify-end">
                        <button
                          onClick={() => handleDelete(request.id)}
                          disabled={activeRequestId === request.id}
                          className="rounded bg-rose-50 px-2 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-60"
                        >
                          <Trash2 className="w-3 h-3 inline mr-1" /> Delete
                        </button>
                      </div>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                        <AlertCircle className="w-3 h-3" />
                        Completed
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );

  if (embedded) {
    return <section className="space-y-4">{content}</section>;
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-[#fffaf0] via-background to-[#fff4d7] p-4 md:p-8">
      <div className="mx-auto max-w-6xl space-y-4">{content}</div>
    </div>
  );
}
