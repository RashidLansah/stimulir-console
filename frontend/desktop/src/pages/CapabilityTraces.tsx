import React from 'react';
import { CapabilityTracesViewer } from '@/components/admin/CapabilityTracesViewer';
import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { cn } from '@/lib/utils';
import { resolveBackToAppPath } from '@/lib/navigation/continuity';

/**
 * Standalone admin page for browsing capability invocation traces.
 * Can be used as a dedicated route or embedded into AdminDashboard as a tab.
 */
export function CapabilityTraces() {
  return (
    <div className="min-h-screen bg-background">
      {/* Top bar */}
      <header className="sticky top-0 z-10 border-b border-border bg-card/80 px-8 py-4 backdrop-blur-xl">
        <div className="max-w-7xl mx-auto flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Link
              to="/admin/capabilities"
              className="flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
            >
              <ArrowLeft className="h-4 w-4" />
              Admin
            </Link>
            <span className="text-muted-foreground/40">/</span>
            <h1 className="text-lg font-semibold">Capability Traces</h1>
          </div>
          <Link
            to={resolveBackToAppPath()}
            className="rounded-xl border border-border bg-card px-3 py-2 text-xs font-semibold text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
          >
            Back to App
          </Link>
        </div>
      </header>

      <main className="max-w-7xl mx-auto w-full px-4 py-6 sm:px-6 lg:px-8 pb-20">
        <CapabilityTracesViewer />
      </main>
    </div>
  );
}
