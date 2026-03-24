import { useState, useEffect } from 'react';
import { X, Brain, FileText, ArrowRight, Database, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { financeMemoryApi, type ProfilePattern } from '@/lib/api/finance-memory';
import { motion, AnimatePresence } from 'framer-motion';

interface EvidencePathDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  businessProfileId: string;
  entityId?: string;
  entityType?: string;
}

interface PathNode {
  label?: string;
  id?: string | number;
  properties?: {
    payload?: Record<string, unknown>;
    entity_id?: string;
    [key: string]: unknown;
  };
}

export function EvidencePathDrawer({
  isOpen,
  onClose,
  businessProfileId,
  entityId,
  entityType,
}: EvidencePathDrawerProps) {
  const [loading, setLoading] = useState(false);
  const [path, setPath] = useState<PathNode[]>([]);
  const [patterns, setPatterns] = useState<ProfilePattern[]>([]);
  const [selectedPatternId, setSelectedPatternId] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !businessProfileId) return;
    setLoading(true);
    Promise.all([
      financeMemoryApi.getProfilePatterns(businessProfileId, { limit: 10 }).catch(() => ({ patterns: [] })),
      entityId
        ? financeMemoryApi.getEvidencePath(businessProfileId, { sourceId: entityId }).catch(() => ({ path: [] }))
        : Promise.resolve({ path: [] }),
    ]).then(([patternsRes, pathRes]) => {
      setPatterns(patternsRes.patterns || []);
      setPath((pathRes as { path: PathNode[] }).path || []);
    }).finally(() => setLoading(false));
  }, [isOpen, businessProfileId, entityId]);

  const loadEvidenceForPattern = async (patternId: string) => {
    setSelectedPatternId(patternId);
    setLoading(true);
    try {
      const result = await financeMemoryApi.getEvidencePath(businessProfileId, { patternId });
      setPath(result.path || []);
    } catch {
      setPath([]);
    }
    setLoading(false);
  };

  if (!isOpen) return null;

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        className="fixed inset-0 z-50 bg-black/30"
        onClick={onClose}
      >
        <motion.div
          initial={{ x: '100%' }}
          animate={{ x: 0 }}
          exit={{ x: '100%' }}
          transition={{ type: 'spring', damping: 25, stiffness: 200 }}
          className="absolute right-0 top-0 h-full w-[420px] max-w-[90vw] bg-card border-l border-border shadow-xl overflow-hidden flex flex-col"
          onClick={(e) => e.stopPropagation()}
        >
          {/* Header */}
          <div className="px-4 py-3 border-b border-border flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Brain className="w-4 h-4 text-primary" />
              <span className="text-sm font-semibold text-foreground">Evidence Path</span>
            </div>
            <button onClick={onClose} className="p-1 rounded hover:bg-secondary/60 transition-colors">
              <X className="w-4 h-4 text-muted-foreground" />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto">
            {loading ? (
              <div className="p-8 text-center text-muted-foreground">
                <RefreshCw className="w-5 h-5 animate-spin mx-auto mb-2" />
                <p className="text-sm">Loading evidence...</p>
              </div>
            ) : (
              <div className="p-4 space-y-4">
                {/* Pattern Selector */}
                {patterns.length > 0 && (
                  <div>
                    <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">
                      Select a pattern to trace
                    </div>
                    <div className="space-y-1.5">
                      {patterns.map((pattern) => (
                        <button
                          key={pattern.id}
                          onClick={() => loadEvidenceForPattern(pattern.id)}
                          className={cn(
                            'w-full text-left p-2.5 rounded-lg border transition-colors',
                            selectedPatternId === pattern.id
                              ? 'border-primary/40 bg-primary/5'
                              : 'border-border hover:border-primary/20 hover:bg-secondary/30'
                          )}
                        >
                          <div className="flex items-center gap-2">
                            <div className="w-7 h-7 rounded-full bg-primary/10 flex items-center justify-center shrink-0">
                              <span className="text-[10px] font-bold text-primary">
                                {Math.round((pattern.confidence || 0) * 100)}%
                              </span>
                            </div>
                            <div className="min-w-0 flex-1">
                              <div className="text-xs font-medium text-foreground truncate">{pattern.summary}</div>
                              <div className="text-[10px] text-muted-foreground">{pattern.evidence_count} observations</div>
                            </div>
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Evidence Path Chain */}
                {path.length > 0 && (
                  <div>
                    <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">
                      Evidence chain
                    </div>
                    <div className="space-y-1">
                      {path.map((node, i) => {
                        const label = node.label || 'Unknown';
                        const payload = node.properties?.payload as Record<string, unknown> | undefined;
                        const summary = payload?.summary || payload?.detail || payload?.description || payload?.event_key || '';
                        const nodeEntityId = (node.properties?.entity_id || payload?.id || '') as string;

                        return (
                          <div key={`${node.id}-${i}`}>
                            <div className="flex items-start gap-2 p-2.5 rounded-lg bg-secondary/20">
                              <div className={cn(
                                'w-6 h-6 rounded flex items-center justify-center shrink-0 mt-0.5',
                                label === 'Pattern' ? 'bg-primary/15 text-primary' :
                                label === 'PatternObservation' ? 'bg-amber-100 text-amber-700' :
                                label === 'SourceRef' ? 'bg-emerald-100 text-emerald-700' :
                                'bg-secondary text-muted-foreground'
                              )}>
                                {label === 'Pattern' ? <Brain className="w-3 h-3" /> :
                                 label === 'SourceRef' ? <Database className="w-3 h-3" /> :
                                 <FileText className="w-3 h-3" />}
                              </div>
                              <div className="min-w-0 flex-1">
                                <div className="text-[10px] text-muted-foreground uppercase font-medium">{label}</div>
                                {summary && (
                                  <div className="text-xs text-foreground mt-0.5">{String(summary)}</div>
                                )}
                                {nodeEntityId && (
                                  <div className="text-[10px] text-muted-foreground mt-0.5 font-mono truncate">{nodeEntityId}</div>
                                )}
                              </div>
                            </div>
                            {i < path.length - 1 && (
                              <div className="flex justify-center py-0.5">
                                <ArrowRight className="w-3 h-3 text-muted-foreground/40 rotate-90" />
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Empty state */}
                {path.length === 0 && patterns.length === 0 && (
                  <div className="py-8 text-center text-muted-foreground">
                    <Brain className="w-8 h-8 mx-auto mb-2 opacity-30" />
                    <p className="text-sm font-medium">No evidence data yet</p>
                    <p className="text-xs mt-1">Evidence paths populate as Stimulir processes tasks and learns patterns</p>
                  </div>
                )}

                {path.length === 0 && patterns.length > 0 && !selectedPatternId && (
                  <div className="py-6 text-center text-muted-foreground">
                    <p className="text-xs">Select a pattern above to see its evidence chain</p>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="px-4 py-2 border-t border-border bg-secondary/20 text-center">
            <span className="text-[10px] text-muted-foreground">
              {entityType ? `Evidence for ${entityType}` : 'Pattern evidence traversal from the knowledge graph'}
            </span>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  );
}
