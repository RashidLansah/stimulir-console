import { useMemo, useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { Building2, Briefcase, Factory, Save } from 'lucide-react';
import { useAuth } from '@/lib/auth/auth-context';

export function SignupBusinessDetails() {
  const navigate = useNavigate();
  const { user, loading, completeSignupBusinessDetails } = useAuth();

  const industrySuggestions = useMemo(
    () => [
      'SaaS',
      'Agency',
      'E-commerce',
      'Professional Services',
      'Accounting / Bookkeeping',
      'Marketplace',
      'Real Estate',
      'Construction',
    ],
    []
  );

  const roleSuggestions = useMemo(
    () => [
      'Founder / Operator',
      'Founder / Operator (Finance)',
      'Founder / Operator (Growth)',
      'Founder / Operator (Engineering)',
      'Operations Lead',
      'Finance Manager',
      'Bookkeeper / Accountant',
    ],
    []
  );

  const [businessName, setBusinessName] = useState(user?.signup_business_name ?? '');
  const [industry, setIndustry] = useState(user?.signup_industry ?? '');
  const [jobRole, setJobRole] = useState(user?.signup_job_role ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (loading) {
    return (
      <div className="min-h-screen bg-gradient-to-b from-[#fffaf0] via-background to-[#fff5da] flex items-center justify-center">
        <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  // If they are already approved, this screen is unnecessary.
  if (user.signup_status === 'approved') {
    return <Navigate to="/ops/finance" replace />;
  }

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await completeSignupBusinessDetails(businessName, industry, jobRole);
      navigate('/signup/status', { replace: true });
    } catch (err: any) {
      setError(err?.message || 'Failed to save details');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-b from-[#fffaf0] via-background to-[#fff5da] flex items-center justify-center p-4">
      <div className="w-full max-w-lg">
        <div className="bg-card border border-[#c9a07a]/30 rounded-2xl shadow-lg shadow-[#c9a07a]/10 p-8">
          <div className="mb-6 text-center">
            <div className="mx-auto mb-4 h-14 w-14 rounded-full bg-[#c9a07a]/15 flex items-center justify-center">
              <Building2 className="h-6 w-6 text-[#b38755]" />
            </div>
            <h1 className="text-2xl font-semibold text-foreground">Complete your business details</h1>
            <p className="mt-2 text-sm text-muted-foreground">
              Required for console access and admin approval.
            </p>
          </div>

          {error && (
            <div className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
              {error}
            </div>
          )}

          <form onSubmit={onSubmit} className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                Business name
              </label>
              <div className="relative">
                <input
                  value={businessName}
                  onChange={(e) => setBusinessName(e.target.value)}
                  className="w-full rounded-lg border border-[#c9a07a]/35 bg-background px-4 py-2.5 pr-10 text-sm focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/35"
                  placeholder="Acme, Inc."
                  required
                />
                <Factory className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                Industry
              </label>
              <div className="relative">
                <input
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                  list="onboarding-industry-options"
                  className="w-full rounded-lg border border-[#c9a07a]/35 bg-background px-4 py-2.5 pr-10 text-sm focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/35"
                  placeholder="Agency, SaaS, E-commerce"
                  required
                />
                <datalist id="onboarding-industry-options">
                  {industrySuggestions.map((item) => (
                    <option key={item} value={item} />
                  ))}
                </datalist>
                <Briefcase className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                Your role
              </label>
              <input
                value={jobRole}
                onChange={(e) => setJobRole(e.target.value)}
                list="onboarding-role-options"
                className="w-full rounded-lg border border-[#c9a07a]/35 bg-background px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-[#c9a07a]/35"
                placeholder="Founder / Operator"
                required
              />
              <datalist id="onboarding-role-options">
                {roleSuggestions.map((item) => (
                  <option key={item} value={item} />
                ))}
              </datalist>
            </div>

            <button
              type="submit"
              disabled={saving}
              className="mt-2 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-[#FFC800] px-5 py-2.5 text-sm font-semibold text-[#4a3600] shadow hover:brightness-95 disabled:opacity-60"
            >
              <Save className="h-4 w-4" />
              {saving ? 'Saving…' : 'Save and continue'}
            </button>
          </form>

          <div className="mt-4 text-center text-xs text-muted-foreground">
            Signed in as <span className="font-medium text-foreground">{user.email}</span>
          </div>
        </div>
      </div>
    </div>
  );
}
