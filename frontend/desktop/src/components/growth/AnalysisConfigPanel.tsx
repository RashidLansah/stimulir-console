/**
 * AnalysisConfigPanel - Configure AI analysis settings for a project
 *
 * Simplified settings:
 * - Enable/disable automatic analysis
 * - Minimum engagement score threshold
 * - Use playbook context toggle
 * - Temperature control
 */
import { useState, useEffect } from 'react';
import { cn } from '@/lib/utils';
import {
  Settings,
  Zap,
  Save,
  Loader2,
  ChevronDown,
  ChevronUp,
  ToggleLeft,
  ToggleRight,
  BookOpen,
} from 'lucide-react';
import apiClient from '@/lib/api/client';

interface AnalysisConfigPanelProps {
  projectId: string;
  className?: string;
}

export function AnalysisConfigPanel({ projectId, className }: AnalysisConfigPanelProps) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [configExists, setConfigExists] = useState(false);

  // Form state - simplified
  const [enabled, setEnabled] = useState(true);
  const [minEngagement, setMinEngagement] = useState(0);
  const [usePlaybook, setUsePlaybook] = useState(true);
  const [temperature, setTemperature] = useState(0.7);

  useEffect(() => {
    fetchConfig();
  }, [projectId]);

  const fetchConfig = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiClient.get(`/api/v1/growth/projects/${projectId}/analysis-config`);
      const data = response.data;

      // Check if this is a real config or a default placeholder
      // Backend returns a config with created_at even for defaults, so check if it's stored
      setConfigExists(data.id && data.created_at);

      // Update form state from response
      setEnabled(data.enabled ?? true);
      setMinEngagement(data.min_engagement_score ?? 0);
      setUsePlaybook(data.use_playbook ?? true);
      setTemperature(data.temperature ?? 0.7);
    } catch (err: any) {
      // Only show error for non-404 cases
      if (err.response?.status !== 404) {
        setError('Failed to load config');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      const payload = {
        enabled,
        min_engagement_score: minEngagement,
        use_playbook: usePlaybook,
        temperature,
        // Set defaults for other required fields
        required_keywords: [],
        excluded_keywords: [],
        analyze_pain_points: true,
        analyze_competitors: true,
        analyze_trends: true,
        generate_responses: true,
        model_name: 'anthropic/claude-sonnet-4-5',
        max_tokens: 4096,
      };

      // Always use POST - backend handles create or update
      await apiClient.post(`/api/v1/growth/projects/${projectId}/analysis-config`, payload);

      setConfigExists(true);
      setError(null);
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className={cn("flex items-center justify-center p-4", className)}>
        <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className={cn("border border-border rounded-lg overflow-hidden", className)}>
      {/* Header */}
      <div
        className="flex items-center justify-between p-3 bg-card border border-border rounded-lg cursor-pointer hover:bg-secondary/60 transition-colors"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-2">
          <Settings className="w-4 h-4 text-muted-foreground" />
          <span className="font-medium text-sm">Analysis Settings</span>
          <span className={cn(
            "px-2 py-0.5 rounded border bg-white dark:bg-card text-xs font-semibold",
            enabled
              ? "text-green-700 border-green-300 dark:text-green-300 dark:border-green-700"
              : "text-slate-700 border-slate-400 dark:text-slate-300 dark:border-slate-700"
          )}>
            {enabled ? 'Active' : 'Disabled'}
          </span>
        </div>
        {expanded ? (
          <ChevronUp className="w-4 h-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="w-4 h-4 text-muted-foreground" />
        )}
      </div>

      {/* Content */}
      {expanded && (
        <div className="p-4 space-y-4 border-t border-border">
          {error && (
            <div className="p-2 bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm rounded">
              {error}
            </div>
          )}

          {/* Enable toggle */}
          <div className="flex items-center justify-between">
            <div>
              <label className="text-sm font-medium">Enable Auto-Analysis</label>
              <p className="text-xs text-muted-foreground">
                Automatically analyze new signals with AI
              </p>
            </div>
            <button
              onClick={() => setEnabled(!enabled)}
              className="focus:outline-none"
            >
              {enabled ? (
                <ToggleRight className="w-8 h-8 text-green-500" />
              ) : (
                <ToggleLeft className="w-8 h-8 text-gray-400" />
              )}
            </button>
          </div>

          {enabled && (
            <>
              {/* Min Engagement */}
              <div>
                <label className="text-sm font-medium flex items-center gap-1">
                  <Zap className="w-4 h-4" />
                  Minimum Engagement Score
                </label>
                <p className="text-xs text-muted-foreground mb-2">
                  Only analyze signals with this many upvotes/likes
                </p>
                <input
                  type="range"
                  min="0"
                  max="100"
                  value={minEngagement}
                  onChange={(e) => setMinEngagement(parseInt(e.target.value))}
                  className="w-full"
                />
                <div className="flex justify-between text-xs text-muted-foreground">
                  <span>0</span>
                  <span className="font-medium">{minEngagement}</span>
                  <span>100</span>
                </div>
              </div>

              {/* Playbook toggle */}
              <div className="flex items-center justify-between p-3 bg-card border border-border rounded-lg">
                <div className="flex items-center gap-2">
                  <BookOpen className="w-4 h-4 text-muted-foreground" />
                  <div>
                    <span className="text-sm font-medium">Use Playbook Context</span>
                    <p className="text-xs text-muted-foreground">
                      Feed ICP and playbook info to AI for better analysis
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setUsePlaybook(!usePlaybook)}
                  className="focus:outline-none"
                >
                  {usePlaybook ? (
                    <ToggleRight className="w-7 h-7 text-green-500" />
                  ) : (
                    <ToggleLeft className="w-7 h-7 text-gray-400" />
                  )}
                </button>
              </div>

              {/* Temperature */}
              <div>
                <label className="text-sm font-medium">Temperature</label>
                <p className="text-xs text-muted-foreground mb-2">
                  Higher = more creative, Lower = more focused
                </p>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.1"
                  value={temperature}
                  onChange={(e) => setTemperature(parseFloat(e.target.value))}
                  className="w-full"
                />
                <div className="flex justify-between text-xs text-muted-foreground">
                  <span>Focused (0)</span>
                  <span className="font-medium">{temperature}</span>
                  <span>Creative (1)</span>
                </div>
              </div>
            </>
          )}

          {/* Save Button */}
          <button
            onClick={handleSave}
            disabled={saving}
            className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 disabled:opacity-50"
          >
            {saving ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Save className="w-4 h-4" />
            )}
            {saving ? 'Saving...' : 'Save Settings'}
          </button>
        </div>
      )}
    </div>
  );
}

export default AnalysisConfigPanel;
