import { useCallback, useEffect, useState } from 'react';
import { BookOpen, ChevronDown, ChevronRight, Cpu, FileCode2, Loader2, Play, RefreshCw, Save, Sparkles, Wrench } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { cn } from '@/lib/utils';

interface SkillSummary {
  id: string;
  name: string;
  domain: string;
  output_format: string;
  trigger_patterns: string[];
  inline: boolean;
}

interface SkillDetail extends SkillSummary {
  version: string;
  requires_data: string[];
  widget_type: string;
  skill_md: string;
  schema_raw: Record<string, any>;
}

interface TestResult {
  matched: boolean;
  skill_id?: string;
  skill_name?: string;
  match_method: string;
  score: number;
}

const FORMAT_ICONS: Record<string, typeof Sparkles> = {
  inline_widget: Sparkles,
  tool_intents: Wrench,
  artifact: FileCode2,
  prose: BookOpen,
};

const FORMAT_LABELS: Record<string, string> = {
  inline_widget: 'Inline Widget',
  tool_intents: 'Tool Action',
  artifact: 'Artifact',
  prose: 'Prose',
};

const DOMAIN_COLORS: Record<string, string> = {
  finance_ops: 'bg-emerald-100 text-emerald-700',
  growth_ops: 'bg-blue-100 text-blue-700',
  engineering_ops: 'bg-purple-100 text-purple-700',
};

export function SkillsManager() {
  const [skills, setSkills] = useState<SkillSummary[]>([]);
  const [selectedSkill, setSelectedSkill] = useState<SkillDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [editedMd, setEditedMd] = useState('');
  const [editedSchema, setEditedSchema] = useState('');
  const [testMessage, setTestMessage] = useState('');
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [expandedSkill, setExpandedSkill] = useState<string | null>(null);

  const fetchSkills = useCallback(async () => {
    try {
      setLoading(true);
      const res = await apiClient.get('/api/v1/admin/skills-manager/skills');
      setSkills(res.data);
    } catch (err) {
      console.error('Failed to load skills:', err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSkills();
  }, [fetchSkills]);

  const selectSkill = async (skillId: string) => {
    try {
      const res = await apiClient.get(`/api/v1/admin/skills-manager/skills/${skillId}`);
      const detail = res.data as SkillDetail;
      setSelectedSkill(detail);
      setEditedMd(detail.skill_md);
      setEditedSchema(JSON.stringify(detail.schema_raw, null, 2));
      setExpandedSkill(skillId);
    } catch (err) {
      console.error('Failed to load skill detail:', err);
    }
  };

  const saveSkill = async () => {
    if (!selectedSkill) return;
    try {
      setSaving(true);
      let schemaUpdates: Record<string, any> | undefined;
      try {
        schemaUpdates = JSON.parse(editedSchema);
      } catch {
        alert('Invalid JSON in schema editor');
        return;
      }
      await apiClient.put(`/api/v1/admin/skills-manager/skills/${selectedSkill.id}`, {
        skill_md: editedMd,
        schema_updates: schemaUpdates,
      });
      await fetchSkills();
      await selectSkill(selectedSkill.id);
    } catch (err) {
      console.error('Failed to save skill:', err);
    } finally {
      setSaving(false);
    }
  };

  const reloadAll = async () => {
    try {
      setReloading(true);
      await apiClient.post('/api/v1/admin/skills-manager/skills/reload');
      await fetchSkills();
    } catch (err) {
      console.error('Failed to reload skills:', err);
    } finally {
      setReloading(false);
    }
  };

  const testMatch = async () => {
    if (!testMessage.trim()) return;
    try {
      setTesting(true);
      const res = await apiClient.post('/api/v1/admin/skills-manager/skills/test', {
        message: testMessage,
        domain: 'finance_ops',
      });
      setTestResult(res.data);
    } catch (err) {
      console.error('Failed to test skill match:', err);
    } finally {
      setTesting(false);
    }
  };

  const hasChanges = selectedSkill && (editedMd !== selectedSkill.skill_md || editedSchema !== JSON.stringify(selectedSkill.schema_raw, null, 2));

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-foreground">Skills Manager</h2>
          <p className="text-sm text-muted-foreground">
            Manage AI skills — each skill teaches the model how to handle specific request types
          </p>
        </div>
        <button
          onClick={reloadAll}
          disabled={reloading}
          className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-sm font-medium text-foreground hover:bg-secondary/50 disabled:opacity-50"
        >
          {reloading ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          Reload All
        </button>
      </div>

      {/* Test matcher */}
      <div className="rounded-xl border border-border bg-card p-4">
        <div className="mb-2 text-sm font-medium text-foreground">Test Skill Matching</div>
        <div className="flex gap-2">
          <input
            type="text"
            value={testMessage}
            onChange={(e) => setTestMessage(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && testMatch()}
            placeholder="Type a user message to test which skill matches..."
            className="flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary/50 focus:ring-1 focus:ring-primary/20"
          />
          <button
            onClick={testMatch}
            disabled={testing || !testMessage.trim()}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {testing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            Test
          </button>
        </div>
        {testResult && (
          <div className={cn("mt-2 rounded-lg px-3 py-2 text-sm", testResult.matched ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700")}>
            {testResult.matched
              ? `Matched: ${testResult.skill_name} (${testResult.skill_id}) — score: ${testResult.score.toFixed(2)} via ${testResult.match_method}`
              : 'No skill matched for this message'}
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Skill list */}
        <div className="space-y-3">
          {loading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          ) : skills.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
              No skills found in backend/skills/
            </div>
          ) : (
            skills.map((skill) => {
              const FormatIcon = FORMAT_ICONS[skill.output_format] || Cpu;
              const isSelected = expandedSkill === skill.id;
              return (
                <button
                  key={skill.id}
                  onClick={() => isSelected ? setExpandedSkill(null) : selectSkill(skill.id)}
                  className={cn(
                    "w-full rounded-xl border p-4 text-left transition-colors",
                    isSelected ? "border-primary/40 bg-primary/5" : "border-border bg-card hover:border-primary/20"
                  )}
                >
                  <div className="flex items-start justify-between">
                    <div className="flex items-start gap-3">
                      <div className="mt-0.5 flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
                        <FormatIcon className="h-4 w-4" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-foreground">{skill.name}</span>
                          <span className={cn("rounded-full px-2 py-0.5 text-[10px] font-medium", DOMAIN_COLORS[skill.domain] || "bg-gray-100 text-gray-600")}>
                            {skill.domain.replace('_ops', '').toUpperCase()}
                          </span>
                          {skill.inline && (
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-700">INLINE</span>
                          )}
                        </div>
                        <div className="mt-1 text-xs text-muted-foreground">
                          {FORMAT_LABELS[skill.output_format] || skill.output_format}
                          {' · '}
                          {skill.trigger_patterns.slice(0, 3).join(', ')}
                          {skill.trigger_patterns.length > 3 && ` +${skill.trigger_patterns.length - 3} more`}
                        </div>
                      </div>
                    </div>
                    {isSelected ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
                  </div>
                </button>
              );
            })
          )}
        </div>

        {/* Skill editor */}
        <div>
          {selectedSkill ? (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold text-foreground">{selectedSkill.name}</h3>
                <button
                  onClick={saveSkill}
                  disabled={saving || !hasChanges}
                  className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                >
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                  Save Changes
                </button>
              </div>

              {/* SKILL.md editor */}
              <div>
                <label className="mb-1 block text-xs font-medium text-muted-foreground">SKILL.md</label>
                <textarea
                  value={editedMd}
                  onChange={(e) => setEditedMd(e.target.value)}
                  className="h-80 w-full rounded-xl border border-border bg-background p-3 font-mono text-xs leading-relaxed outline-none focus:border-primary/50 focus:ring-1 focus:ring-primary/20"
                  spellCheck={false}
                />
              </div>

              {/* Schema editor */}
              <div>
                <label className="mb-1 block text-xs font-medium text-muted-foreground">schema.json</label>
                <textarea
                  value={editedSchema}
                  onChange={(e) => setEditedSchema(e.target.value)}
                  className="h-40 w-full rounded-xl border border-border bg-background p-3 font-mono text-xs leading-relaxed outline-none focus:border-primary/50 focus:ring-1 focus:ring-primary/20"
                  spellCheck={false}
                />
              </div>

              {/* Metadata */}
              <div className="rounded-xl border border-border bg-secondary/20 p-3">
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div><span className="text-muted-foreground">Version:</span> {selectedSkill.version}</div>
                  <div><span className="text-muted-foreground">Format:</span> {selectedSkill.output_format}</div>
                  <div><span className="text-muted-foreground">Widget:</span> {selectedSkill.widget_type || 'none'}</div>
                  <div><span className="text-muted-foreground">Inline:</span> {selectedSkill.inline ? 'Yes' : 'No'}</div>
                  <div className="col-span-2"><span className="text-muted-foreground">Requires:</span> {selectedSkill.requires_data.join(', ') || 'none'}</div>
                </div>
              </div>
            </div>
          ) : (
            <div className="flex h-64 items-center justify-center rounded-xl border border-dashed border-border text-sm text-muted-foreground">
              Select a skill to view and edit
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
