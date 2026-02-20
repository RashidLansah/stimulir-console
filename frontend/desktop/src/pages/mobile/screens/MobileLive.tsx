import type { OpsDomain } from '../MobileOpsShell';
import { WorkerStatusPopover } from '@/components/tasks/WorkerStatusPanel';

export function MobileLive({ opsDomain }: { opsDomain: OpsDomain }) {
  return (
    <div className="flex h-[calc(100dvh-var(--mobile-tabs-h,4rem)-env(safe-area-inset-bottom))] min-h-0 flex-col overflow-hidden">
      <WorkerStatusPopover isOpen={true} onClose={() => undefined} opsDomain={opsDomain} variant="screen" />
    </div>
  );
}
