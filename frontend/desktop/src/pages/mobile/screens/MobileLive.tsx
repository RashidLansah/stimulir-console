import type { OpsDomain } from '../MobileOpsShell';
import { WorkerStatusPopover } from '@/components/tasks/WorkerStatusPanel';

export function MobileLive({ opsDomain }: { opsDomain: OpsDomain }) {
  return (
    <div className="flex h-full flex-col overflow-hidden pb-[calc(4rem+env(safe-area-inset-bottom))]">
      <WorkerStatusPopover isOpen={true} onClose={() => undefined} opsDomain={opsDomain} variant="screen" />
    </div>
  );
}
