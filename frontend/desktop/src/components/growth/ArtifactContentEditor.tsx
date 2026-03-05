import React, { useState, useEffect } from 'react';
import { 
  Mail, 
  ChevronDown, 
  ChevronUp, 
  Save, 
  X, 
  Copy,
  Check,
  Calendar,
  Lightbulb,
  Target,
  MessageSquare,
  AlertCircle,
} from 'lucide-react';

// Types for email sequence content
interface Email {
  day: number;
  subject: string;
  body: string;
  cta: string;
}

interface EmailSequenceContent {
  emails: Email[];
  sequence_name?: string;
  target_lead?: string;
  target_icp?: string;
  personalization_tips?: string[];
  best_practices?: string[];
}

interface LinkedInMessageContent {
  messages: Array<{
    day: number;
    message: string;
    cta?: string;
  }>;
  sequence_name?: string;
  target_lead?: string;
}

interface DemoScriptSection {
  name: string;
  duration_minutes?: number;
  objectives: string[];
  talking_points: string[];
  questions_to_ask: string[];
  features_to_demo: string[];
  transition?: string;
}

interface DemoScriptContent {
  title: string;
  total_duration_minutes?: number;
  sections: DemoScriptSection[];
  common_objections: Array<{ objection: string; response: string }>;
  closing_questions: string[];
  next_steps_options: string[];
}

interface ArtifactContentEditorProps {
  content: any;
  artifactType: string;
  isEditing: boolean;
  onSave: (content: any) => void;
  onCancel: () => void;
}

// Internal metadata fields that should NEVER be shown to users
const INTERNAL_METADATA_FIELDS = [
  'model',
  'generated_by', 
  'artifact_type',
  '_model',
  '_generated_by',
  'llm_model',
  'provider',
  'usage',
  'tokens',
  'completion_tokens',
  'prompt_tokens',
  'total_tokens',
];

// Helper to strip internal metadata from any object
function stripInternalMetadata(obj: any): any {
  if (!obj || typeof obj !== 'object') return obj;
  if (Array.isArray(obj)) return obj.map(stripInternalMetadata);
  
  const cleaned: Record<string, any> = {};
  for (const [key, value] of Object.entries(obj)) {
    // Skip internal metadata fields
    if (INTERNAL_METADATA_FIELDS.includes(key)) continue;
    // Skip any field that looks like model metadata
    if (key.toLowerCase().includes('model') && typeof value === 'string' && value.includes('/')) continue;
    if (key === 'generated_by' && (value === 'llm' || value === 'template')) continue;
    
    // Recursively clean nested objects
    cleaned[key] = typeof value === 'object' ? stripInternalMetadata(value) : value;
  }
  return cleaned;
}

function parseLooseJson(value: unknown): any {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'string') return value;

  const text = value.trim();
  if (!text) return null;

  try {
    return JSON.parse(text);
  } catch {
    // continue with loose parsing
  }

  // Handle fenced blocks: ```json ... ```
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)\s*```/i);
  if (fenced?.[1]) {
    try {
      return JSON.parse(fenced[1].trim());
    } catch {
      // continue
    }
  }

  // Handle wrapper: done({...})
  const doneWrapped = text.match(/done\(\s*(\{[\s\S]*\}|\[[\s\S]*\])\s*\)/i);
  if (doneWrapped?.[1]) {
    try {
      return JSON.parse(doneWrapped[1].trim());
    } catch {
      // continue
    }
  }

  // Last resort: first balanced object/array slice
  const firstBrace = text.indexOf('{');
  const firstBracket = text.indexOf('[');
  let start = -1;
  let openChar = '';
  let closeChar = '';

  if (firstBrace >= 0 && (firstBracket < 0 || firstBrace < firstBracket)) {
    start = firstBrace;
    openChar = '{';
    closeChar = '}';
  } else if (firstBracket >= 0) {
    start = firstBracket;
    openChar = '[';
    closeChar = ']';
  }

  if (start >= 0) {
    let depth = 0;
    for (let i = start; i < text.length; i++) {
      const ch = text[i];
      if (ch === openChar) depth += 1;
      if (ch === closeChar) {
        depth -= 1;
        if (depth === 0) {
          const candidate = text.slice(start, i + 1);
          try {
            return JSON.parse(candidate);
          } catch {
            break;
          }
        }
      }
    }
  }

  return value;
}

function toStringArray(value: unknown): string[] {
  if (value === null || value === undefined) return [];
  if (typeof value === 'string') return value.trim() ? [value.trim()] : [];
  if (!Array.isArray(value)) return [];

  return value
    .map((item) => {
      if (item === null || item === undefined) return '';
      if (typeof item === 'string') return item.trim();
      if (typeof item === 'number' || typeof item === 'boolean') return String(item);
      if (typeof item === 'object') {
        const candidate = item as Record<string, unknown>;
        const preferred = candidate.question ?? candidate.name ?? candidate.objective ?? candidate.point ?? candidate.response;
        if (typeof preferred === 'string' && preferred.trim()) return preferred.trim();
        try {
          return JSON.stringify(candidate);
        } catch {
          return '';
        }
      }
      return '';
    })
    .filter(Boolean);
}

function asObject(value: unknown): Record<string, any> | null {
  const parsed = parseLooseJson(value);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
  return parsed as Record<string, any>;
}

function normalizeDemoScriptContent(value: unknown): DemoScriptContent | null {
  const parsed = parseLooseJson(value);
  if (!parsed || typeof parsed !== 'object') return null;

  const obj = parsed as Record<string, any>;

  const sectionsFromPayload: DemoScriptSection[] = Array.isArray(obj.sections)
    ? obj.sections.map((section: any) => ({
        name: String(section?.name || section?.title || 'Section'),
        duration_minutes: typeof section?.duration_minutes === 'number' ? section.duration_minutes : undefined,
        objectives: toStringArray(section?.objectives),
        talking_points: toStringArray(section?.talking_points),
        questions_to_ask: toStringArray(section?.questions_to_ask),
        features_to_demo: toStringArray(section?.features_to_demo),
        transition: typeof section?.transition === 'string' ? section.transition : undefined,
      }))
    : [];

  const sections: DemoScriptSection[] = [...sectionsFromPayload];

  if (sections.length === 0) {
    const agenda = toStringArray(obj.agenda);
    const discovery = toStringArray(obj.discovery_questions ?? obj.discovery);
    const demoFlow = toStringArray(obj.demo_flow ?? obj.features_to_demo);
    const close = toStringArray(obj.close ?? obj.closing_questions);

    if (agenda.length > 0 || discovery.length > 0 || demoFlow.length > 0 || close.length > 0) {
      if (agenda.length > 0) {
        sections.push({
          name: 'Agenda',
          objectives: agenda,
          talking_points: [],
          questions_to_ask: [],
          features_to_demo: [],
        });
      }
      if (discovery.length > 0) {
        sections.push({
          name: 'Discovery',
          objectives: [],
          talking_points: [],
          questions_to_ask: discovery,
          features_to_demo: [],
        });
      }
      if (demoFlow.length > 0) {
        sections.push({
          name: 'Demo Flow',
          objectives: [],
          talking_points: demoFlow,
          questions_to_ask: [],
          features_to_demo: demoFlow,
        });
      }
      if (close.length > 0) {
        sections.push({
          name: 'Close',
          objectives: close,
          talking_points: [],
          questions_to_ask: [],
          features_to_demo: [],
        });
      }
    }
  }

  const objectionsRaw = obj.common_objections ?? obj.objection_handling ?? obj.objections;
  const common_objections = Array.isArray(objectionsRaw)
    ? objectionsRaw
        .map((item) => {
          if (!item || typeof item !== 'object') return null;
          return {
            objection: String(item.objection ?? item.problem ?? '').trim(),
            response: String(item.response ?? item.answer ?? '').trim(),
          };
        })
        .filter((item): item is { objection: string; response: string } => Boolean(item && (item.objection || item.response)))
    : [];

  const normalized: DemoScriptContent = {
    title: String(obj.title || obj.script_title || obj.name || 'Discovery Call Script'),
    total_duration_minutes: typeof obj.total_duration_minutes === 'number'
      ? obj.total_duration_minutes
      : typeof obj.duration_minutes === 'number'
        ? obj.duration_minutes
        : undefined,
    sections,
    common_objections,
    closing_questions: toStringArray(obj.closing_questions ?? obj.close_questions),
    next_steps_options: toStringArray(obj.next_steps_options ?? obj.next_steps),
  };

  const hasMeaningfulContent =
    normalized.sections.length > 0 ||
    normalized.common_objections.length > 0 ||
    normalized.closing_questions.length > 0 ||
    normalized.next_steps_options.length > 0;

  return hasMeaningfulContent ? normalized : null;
}

// Helper to extract the actual content (skipping metadata)
function extractContent(rawContent: any): any {
  if (!rawContent) return null;

  if (typeof rawContent === 'string') {
    return stripInternalMetadata(parseLooseJson(rawContent));
  }

  // If content has a nested 'content' field, use that (common wrapper pattern)
  if (rawContent.content !== undefined) {
    const parsedNestedContent = parseLooseJson(rawContent.content);
    if (parsedNestedContent !== null && parsedNestedContent !== undefined) {
      return stripInternalMetadata(parsedNestedContent);
    }
  }

  if (typeof rawContent.raw_output === 'string') {
    const parsedRawOutput = parseLooseJson(rawContent.raw_output);
    if (parsedRawOutput !== null && parsedRawOutput !== undefined) {
      return stripInternalMetadata(parsedRawOutput);
    }
  }

  // Otherwise strip metadata from the raw content itself
  return stripInternalMetadata(rawContent);
}

// Check if content is an error/missing info response from LLM
interface MissingInfoContent {
  error?: string;
  message?: string;
  missing_details?: Array<{ field: string; description: string }>;
  suggested_next_step?: string;
}

function isMissingInfoResponse(content: any): content is MissingInfoContent {
  return content && (
    content.error === "Missing Required Information" ||
    content.missing_details ||
    (content.message && content.message.includes("cannot create"))
  );
}

// Email card component for display/edit
function EmailCard({ 
  email, 
  index, 
  isEditing, 
  onChange 
}: { 
  email: Email; 
  index: number; 
  isEditing: boolean;
  onChange: (updated: Email) => void;
}) {
  const [expanded, setExpanded] = useState(index === 0);
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    const text = `Subject: ${email.subject}\n\n${email.body}\n\nCTA: ${email.cta}`;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="border border-border rounded-lg overflow-hidden bg-card">
      {/* Header */}
      <div 
        className="flex items-center justify-between px-4 py-3 bg-secondary/30 cursor-pointer"
        onClick={() => !isEditing && setExpanded(!expanded)}
      >
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Calendar className="w-4 h-4" />
            <span>Day {email.day}</span>
          </div>
          <div className="w-px h-4 bg-border" />
          <Mail className="w-4 h-4 text-primary" />
          {isEditing ? (
            <input
              type="text"
              value={email.subject}
              onChange={(e) => onChange({ ...email, subject: e.target.value })}
              className="flex-1 px-2 py-1 text-sm font-medium bg-background border border-border rounded"
              placeholder="Subject line..."
              onClick={(e) => e.stopPropagation()}
            />
          ) : (
            <span className="font-medium text-sm">{email.subject}</span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {!isEditing && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                handleCopy();
              }}
              className="p-1.5 hover:bg-secondary rounded transition-colors"
              title="Copy email"
            >
              {copied ? (
                <Check className="w-4 h-4 text-green-500" />
              ) : (
                <Copy className="w-4 h-4 text-muted-foreground" />
              )}
            </button>
          )}
          {!isEditing && (
            expanded ? (
              <ChevronUp className="w-4 h-4 text-muted-foreground" />
            ) : (
              <ChevronDown className="w-4 h-4 text-muted-foreground" />
            )
          )}
        </div>
      </div>

      {/* Body */}
      {(expanded || isEditing) && (
        <div className="p-4 space-y-4">
          {/* Email Body */}
          <div>
            <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
              Message
            </label>
            {isEditing ? (
              <textarea
                value={email.body}
                onChange={(e) => onChange({ ...email, body: e.target.value })}
                className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg resize-none min-h-[150px]"
                placeholder="Email body..."
              />
            ) : (
              <div className="text-sm whitespace-pre-wrap leading-relaxed">
                {email.body}
              </div>
            )}
          </div>

          {/* CTA */}
          <div className="pt-3 border-t border-border">
            <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
              Call to Action
            </label>
            {isEditing ? (
              <input
                type="text"
                value={email.cta}
                onChange={(e) => onChange({ ...email, cta: e.target.value })}
                className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg"
                placeholder="CTA..."
              />
            ) : (
              <div className="inline-flex items-center gap-2 px-3 py-1.5 bg-primary/10 text-primary rounded-lg text-sm font-medium">
                <Target className="w-4 h-4" />
                {email.cta}
              </div>
            )}
          </div>

          {/* Day selector when editing */}
          {isEditing && (
            <div className="pt-3 border-t border-border">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
                Send on Day
              </label>
              <input
                type="number"
                min="1"
                value={email.day}
                onChange={(e) => onChange({ ...email, day: parseInt(e.target.value) || 1 })}
                className="w-20 px-3 py-2 text-sm bg-background border border-border rounded-lg"
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// Missing information card component
function MissingInfoCard({ content }: { content: MissingInfoContent }) {
  return (
    <div className="space-y-4">
      {/* Error header */}
      <div className="flex items-start gap-3 p-4 bg-amber-500/10 border border-amber-500/30 rounded-lg">
        <AlertCircle className="w-5 h-5 text-amber-500 flex-shrink-0 mt-0.5" />
        <div>
          <h4 className="font-medium text-amber-700 dark:text-amber-400">
            {content.error || "Missing Information"}
          </h4>
          <p className="text-sm text-muted-foreground mt-1">
            {content.message}
          </p>
        </div>
      </div>

      {/* Missing details */}
      {content.missing_details && content.missing_details.length > 0 && (
        <div className="space-y-2">
          <h5 className="text-sm font-medium text-muted-foreground">Required Information:</h5>
          <div className="space-y-2">
            {content.missing_details.map((detail, idx) => (
              <div 
                key={idx}
                className="flex items-start gap-3 p-3 bg-secondary/50 rounded-lg"
              >
                <div className="w-6 h-6 flex items-center justify-center bg-primary/10 text-primary rounded-full text-xs font-medium flex-shrink-0">
                  {idx + 1}
                </div>
                <div>
                  <div className="font-medium text-sm">{detail.field}</div>
                  <p className="text-xs text-muted-foreground mt-0.5">{detail.description}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Suggested next step */}
      {content.suggested_next_step && (
        <div className="p-3 bg-blue-500/10 border border-blue-500/30 rounded-lg">
          <div className="flex items-start gap-2">
            <Lightbulb className="w-4 h-4 text-blue-500 flex-shrink-0 mt-0.5" />
            <div>
              <h5 className="text-sm font-medium text-blue-700 dark:text-blue-400">Next Step</h5>
              <p className="text-sm text-muted-foreground mt-1">{content.suggested_next_step}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// Tips section component
function TipsSection({ 
  title, 
  tips, 
  icon: Icon,
  isEditing,
  onChange 
}: { 
  title: string; 
  tips: string[]; 
  icon: React.ComponentType<{ className?: string }>;
  isEditing: boolean;
  onChange: (tips: string[]) => void;
}) {
  if (!tips || tips.length === 0) return null;

  return (
    <div className="border border-border rounded-lg p-4 bg-secondary/20">
      <div className="flex items-center gap-2 mb-3">
        <Icon className="w-4 h-4 text-primary" />
        <h4 className="font-medium text-sm">{title}</h4>
      </div>
      {isEditing ? (
        <div className="space-y-2">
          {tips.map((tip, i) => (
            <div key={i} className="flex items-start gap-2">
              <span className="text-muted-foreground text-sm mt-2">{i + 1}.</span>
              <textarea
                value={tip}
                onChange={(e) => {
                  const newTips = [...tips];
                  newTips[i] = e.target.value;
                  onChange(newTips);
                }}
                className="flex-1 px-2 py-1 text-sm bg-background border border-border rounded resize-none"
                rows={2}
              />
              <button
                onClick={() => onChange(tips.filter((_, idx) => idx !== i))}
                className="p-1 hover:bg-secondary rounded text-muted-foreground hover:text-destructive"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          ))}
          <button
            onClick={() => onChange([...tips, ''])}
            className="text-sm text-primary hover:underline"
          >
            + Add tip
          </button>
        </div>
      ) : (
        <ul className="space-y-2">
          {tips.map((tip, i) => (
            <li key={i} className="text-sm text-muted-foreground flex items-start gap-2">
              <span className="text-primary">•</span>
              <span>{tip}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// Main component
export function ArtifactContentEditor({
  content: rawContent,
  artifactType,
  isEditing,
  onSave,
  onCancel,
}: ArtifactContentEditorProps) {
  const content = extractContent(rawContent);
  const [editedContent, setEditedContent] = useState<any>(content);

  useEffect(() => {
    setEditedContent(extractContent(rawContent));
  }, [rawContent]);

  // Check for missing info/error response first (applies to any artifact type)
  if (isMissingInfoResponse(content)) {
    return <MissingInfoCard content={content} />;
  }

  // Handle email sequence
  if (artifactType === 'cold_email' || artifactType === 'email_sequence') {
    const emailContent = editedContent as EmailSequenceContent;
    
    if (!emailContent?.emails) {
      return (
        <div className="text-center py-8 text-muted-foreground">
          No email content available
        </div>
      );
    }

    const handleEmailChange = (index: number, updated: Email) => {
      const newEmails = [...emailContent.emails];
      newEmails[index] = updated;
      setEditedContent({ ...emailContent, emails: newEmails });
    };

    const handleSave = () => {
      // Rebuild the full content structure
      const fullContent = {
        ...rawContent,
        content: editedContent,
      };
      // Remove metadata fields we don't want to store
      delete fullContent.model;
      delete fullContent.generated_by;
      onSave(fullContent);
    };

    return (
      <div className="space-y-4">
        {/* Header with sequence name */}
        {emailContent.sequence_name && (
          <div className="flex items-center justify-between">
            <div>
              <h3 className="font-semibold">{emailContent.sequence_name}</h3>
              {emailContent.target_lead && (
                <p className="text-sm text-muted-foreground">
                  For: {emailContent.target_lead}
                </p>
              )}
            </div>
            <span className="text-sm text-muted-foreground">
              {emailContent.emails.length} email{emailContent.emails.length !== 1 ? 's' : ''}
            </span>
          </div>
        )}

        {/* Emails */}
        <div className="space-y-3">
          {emailContent.emails.map((email, index) => (
            <EmailCard
              key={index}
              email={email}
              index={index}
              isEditing={isEditing}
              onChange={(updated) => handleEmailChange(index, updated)}
            />
          ))}
        </div>

        {/* Tips sections */}
        {(emailContent.personalization_tips || emailContent.best_practices) && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-4">
            {emailContent.personalization_tips && (
              <TipsSection
                title="Personalization Tips"
                tips={emailContent.personalization_tips}
                icon={Lightbulb}
                isEditing={isEditing}
                onChange={(tips) => setEditedContent({ ...emailContent, personalization_tips: tips })}
              />
            )}
            {emailContent.best_practices && (
              <TipsSection
                title="Best Practices"
                tips={emailContent.best_practices}
                icon={Target}
                isEditing={isEditing}
                onChange={(tips) => setEditedContent({ ...emailContent, best_practices: tips })}
              />
            )}
          </div>
        )}

        {/* Save/Cancel buttons when editing */}
        {isEditing && (
          <div className="flex items-center justify-end gap-2 pt-4 border-t border-border">
            <button
              onClick={onCancel}
              className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2"
            >
              <Save className="w-4 h-4" />
              Save Changes
            </button>
          </div>
        )}
      </div>
    );
  }

  // Handle LinkedIn message sequence
  if (artifactType === 'linkedin_message' || artifactType === 'linkedin_sequence') {
    const parsedLinkedIn = asObject(editedContent) || {};
    const normalizedMessages = Array.isArray(parsedLinkedIn.messages)
      ? parsedLinkedIn.messages
      : [
          ...(parsedLinkedIn.connection_request?.message
            ? [{
                day: 1,
                message: String(parsedLinkedIn.connection_request.message),
                cta: typeof parsedLinkedIn.connection_request?.note === 'string'
                  ? parsedLinkedIn.connection_request.note
                  : undefined,
              }]
            : []),
          ...((Array.isArray(parsedLinkedIn.followups) ? parsedLinkedIn.followups : []).map((item: any, index: number) => ({
            day: typeof item?.day === 'number' ? item.day : index + 2,
            message: String(item?.message || ''),
            cta: typeof item?.purpose === 'string' ? item.purpose : undefined,
          }))),
        ];

    const linkedInContent = {
      ...(parsedLinkedIn as Record<string, any>),
      messages: normalizedMessages,
    } as LinkedInMessageContent;
    
    if (!linkedInContent?.messages) {
      return (
        <div className="text-center py-8 text-muted-foreground">
          No LinkedIn message content available
        </div>
      );
    }

    return (
      <div className="space-y-4">
        {linkedInContent.sequence_name && (
          <div className="flex items-center justify-between">
            <h3 className="font-semibold">{linkedInContent.sequence_name}</h3>
            <span className="text-sm text-muted-foreground">
              {linkedInContent.messages.length} message{linkedInContent.messages.length !== 1 ? 's' : ''}
            </span>
          </div>
        )}

        <div className="space-y-3">
          {linkedInContent.messages.map((msg, index) => (
            <div key={index} className="border border-border rounded-lg p-4 bg-card">
              <div className="flex items-center gap-2 mb-3">
                <MessageSquare className="w-4 h-4 text-blue-500" />
                <span className="text-sm text-muted-foreground">Day {msg.day}</span>
              </div>
              {isEditing ? (
                <textarea
                  value={msg.message}
                  onChange={(e) => {
                    const newMessages = [...linkedInContent.messages];
                    newMessages[index] = { ...msg, message: e.target.value };
                    setEditedContent({ ...linkedInContent, messages: newMessages });
                  }}
                  className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg resize-none min-h-[100px]"
                />
              ) : (
                <p className="text-sm whitespace-pre-wrap">{msg.message}</p>
              )}
              {msg.cta && (
                <div className="mt-3 pt-3 border-t border-border">
                  <span className="inline-flex items-center gap-2 px-3 py-1.5 bg-blue-500/10 text-blue-600 rounded-lg text-sm">
                    <Target className="w-4 h-4" />
                    {msg.cta}
                  </span>
                </div>
              )}
            </div>
          ))}
        </div>

        {isEditing && (
          <div className="flex items-center justify-end gap-2 pt-4 border-t border-border">
            <button
              onClick={onCancel}
              className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => onSave({ ...rawContent, content: editedContent })}
              className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2"
            >
              <Save className="w-4 h-4" />
              Save Changes
            </button>
          </div>
        )}
      </div>
    );
  }

  // Handle discovery/demo scripts
  if (artifactType === 'demo_script' || artifactType === 'discovery_call') {
    const demoContent = normalizeDemoScriptContent(editedContent);

    if (!demoContent) {
      return (
        <div className="text-center py-8 text-muted-foreground">
          No discovery call script available
        </div>
      );
    }

    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold">{demoContent.title}</h3>
          {demoContent.total_duration_minutes ? (
            <span className="text-sm text-muted-foreground">
              {demoContent.total_duration_minutes} min
            </span>
          ) : null}
        </div>

        {demoContent.sections.length > 0 ? (
          <div className="space-y-3">
            {demoContent.sections.map((section, index) => (
              <div key={`${section.name}-${index}`} className="border border-border rounded-lg p-4 bg-card">
                <div className="flex items-center justify-between">
                  <h4 className="font-medium">{section.name}</h4>
                  {section.duration_minutes ? (
                    <span className="text-xs text-muted-foreground">{section.duration_minutes} min</span>
                  ) : null}
                </div>

                {section.objectives.length > 0 ? (
                  <div className="mt-3">
                    <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">Objectives</div>
                    <ul className="list-disc pl-5 space-y-1 text-sm">
                      {section.objectives.map((item, i) => <li key={i}>{item}</li>)}
                    </ul>
                  </div>
                ) : null}

                {section.talking_points.length > 0 ? (
                  <div className="mt-3">
                    <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">Talking Points</div>
                    <ul className="list-disc pl-5 space-y-1 text-sm">
                      {section.talking_points.map((item, i) => <li key={i}>{item}</li>)}
                    </ul>
                  </div>
                ) : null}

                {section.questions_to_ask.length > 0 ? (
                  <div className="mt-3">
                    <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">Questions to Ask</div>
                    <ul className="list-disc pl-5 space-y-1 text-sm">
                      {section.questions_to_ask.map((item, i) => <li key={i}>{item}</li>)}
                    </ul>
                  </div>
                ) : null}

                {section.features_to_demo.length > 0 ? (
                  <div className="mt-3">
                    <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">Features to Demo</div>
                    <ul className="list-disc pl-5 space-y-1 text-sm">
                      {section.features_to_demo.map((item, i) => <li key={i}>{item}</li>)}
                    </ul>
                  </div>
                ) : null}

                {section.transition ? (
                  <div className="mt-3 pt-3 border-t border-border text-sm text-muted-foreground">
                    Transition: {section.transition}
                  </div>
                ) : null}
              </div>
            ))}
          </div>
        ) : null}

        {demoContent.common_objections.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Common Objections</h4>
            <div className="space-y-3">
              {demoContent.common_objections.map((item, i) => (
                <div key={i} className="text-sm">
                  <div className="font-medium">Objection: {item.objection}</div>
                  <div className="text-muted-foreground mt-1">Response: {item.response}</div>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {demoContent.closing_questions.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Closing Questions</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">
              {demoContent.closing_questions.map((item, i) => <li key={i}>{item}</li>)}
            </ul>
          </div>
        ) : null}

        {demoContent.next_steps_options.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Next Step Options</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">
              {demoContent.next_steps_options.map((item, i) => <li key={i}>{item}</li>)}
            </ul>
          </div>
        ) : null}

        {isEditing && (
          <div className="pt-4 border-t border-border">
            <p className="text-xs text-muted-foreground mb-2">
              Structured editor is read-only for Discovery Call currently. Use JSON mode below to edit raw payload.
            </p>
            <textarea
              value={JSON.stringify(stripInternalMetadata(editedContent), null, 2)}
              onChange={(e) => {
                try {
                  setEditedContent(JSON.parse(e.target.value));
                } catch {
                  // Ignore invalid JSON while typing
                }
              }}
              className="w-full px-4 py-3 text-sm font-mono bg-secondary/30 border border-border rounded-lg resize-none min-h-[220px]"
            />
            <div className="flex items-center justify-end gap-2 pt-4">
              <button
                onClick={onCancel}
                className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => onSave({ ...rawContent, content: editedContent })}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2"
              >
                <Save className="w-4 h-4" />
                Save Changes
              </button>
            </div>
          </div>
        )}
      </div>
    );
  }

  // Handle one-pager
  if (artifactType === 'one_pager') {
    const onePager = asObject(editedContent);
    if (!onePager) {
      return <div className="text-center py-8 text-muted-foreground">No one-pager content available</div>;
    }

    const benefits = Array.isArray(onePager.benefits) ? onePager.benefits : [];
    const howItWorks = toStringArray(onePager.how_it_works);
    const differentiators = toStringArray(onePager.differentiators);
    const logos = toStringArray(onePager.social_proof?.logos);

    return (
      <div className="space-y-4">
        <div className="border border-border rounded-lg p-4 bg-card">
          <h3 className="text-xl font-semibold">{String(onePager.headline || onePager.title || 'One Pager')}</h3>
          {onePager.subheadline ? <p className="text-muted-foreground mt-1">{String(onePager.subheadline)}</p> : null}
          {onePager.problem_statement ? (
            <p className="text-sm mt-3 whitespace-pre-wrap">{String(onePager.problem_statement)}</p>
          ) : null}
        </div>

        {benefits.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Key Benefits</h4>
            <div className="space-y-3">
              {benefits.map((benefit: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(benefit?.headline || benefit?.title || `Benefit ${idx + 1}`)}</div>
                  {benefit?.description ? <div className="text-muted-foreground mt-1">{String(benefit.description)}</div> : null}
                  {benefit?.metric ? <div className="text-xs mt-1 text-primary">{String(benefit.metric)}</div> : null}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {howItWorks.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">How It Works</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">
              {howItWorks.map((step, idx) => <li key={idx}>{step}</li>)}
            </ul>
          </div>
        ) : null}

        {(logos.length > 0 || onePager.social_proof?.stat || onePager.social_proof?.testimonial) ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Social Proof</h4>
            {logos.length > 0 ? <div className="text-sm">Logos: {logos.join(', ')}</div> : null}
            {onePager.social_proof?.stat ? <div className="text-sm mt-1">Stat: {String(onePager.social_proof.stat)}</div> : null}
            {onePager.social_proof?.testimonial ? (
              <blockquote className="mt-2 border-l-2 border-primary/40 pl-3 text-sm text-muted-foreground">
                {String(onePager.social_proof.testimonial)}
              </blockquote>
            ) : null}
          </div>
        ) : null}

        {differentiators.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Differentiators</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">
              {differentiators.map((item, idx) => <li key={idx}>{item}</li>)}
            </ul>
          </div>
        ) : null}

        {onePager.call_to_action ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium">{String(onePager.call_to_action.headline || 'Call to Action')}</h4>
            {onePager.call_to_action.cta_text ? <p className="text-sm mt-1">{String(onePager.call_to_action.cta_text)}</p> : null}
            {onePager.call_to_action.contact_info ? (
              <p className="text-xs mt-1 text-muted-foreground">{String(onePager.call_to_action.contact_info)}</p>
            ) : null}
          </div>
        ) : null}

        {isEditing && (
          <div className="flex items-center justify-end gap-2 pt-4 border-t border-border">
            <button onClick={onCancel} className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors">
              Cancel
            </button>
            <button
              onClick={() => onSave({ ...rawContent, content: editedContent })}
              className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2"
            >
              <Save className="w-4 h-4" />
              Save Changes
            </button>
          </div>
        )}
      </div>
    );
  }

  // Handle case study
  if (artifactType === 'case_study') {
    const caseStudy = asObject(editedContent);
    if (!caseStudy) {
      return <div className="text-center py-8 text-muted-foreground">No case study content available</div>;
    }

    const challengePoints = toStringArray(caseStudy.challenge?.pain_points);
    const implementation = toStringArray(caseStudy.solution?.implementation);
    const metrics = Array.isArray(caseStudy.results?.metrics) ? caseStudy.results.metrics : [];

    return (
      <div className="space-y-4">
        <div className="border border-border rounded-lg p-4 bg-card">
          <h3 className="text-xl font-semibold">{String(caseStudy.title || 'Case Study')}</h3>
          {caseStudy.subtitle ? <p className="text-muted-foreground mt-1">{String(caseStudy.subtitle)}</p> : null}
        </div>

        {caseStudy.customer ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Customer</h4>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-sm">
              {caseStudy.customer.company ? <div>Company: {String(caseStudy.customer.company)}</div> : null}
              {caseStudy.customer.industry ? <div>Industry: {String(caseStudy.customer.industry)}</div> : null}
              {caseStudy.customer.size ? <div>Size: {String(caseStudy.customer.size)}</div> : null}
              {caseStudy.customer.contact_name ? <div>Contact: {String(caseStudy.customer.contact_name)}</div> : null}
              {caseStudy.customer.contact_title ? <div>Role: {String(caseStudy.customer.contact_title)}</div> : null}
            </div>
          </div>
        ) : null}

        <div className="border border-border rounded-lg p-4 bg-card">
          <h4 className="font-medium">Challenge</h4>
          {caseStudy.challenge?.headline ? <p className="text-sm mt-2">{String(caseStudy.challenge.headline)}</p> : null}
          {challengePoints.length > 0 ? (
            <ul className="list-disc pl-5 space-y-1 text-sm mt-2">
              {challengePoints.map((item, idx) => <li key={idx}>{item}</li>)}
            </ul>
          ) : null}
          {caseStudy.challenge?.quote ? (
            <blockquote className="mt-2 border-l-2 border-primary/40 pl-3 text-sm text-muted-foreground">
              {String(caseStudy.challenge.quote)}
            </blockquote>
          ) : null}
        </div>

        <div className="border border-border rounded-lg p-4 bg-card">
          <h4 className="font-medium">Solution</h4>
          {caseStudy.solution?.headline ? <p className="text-sm mt-2">{String(caseStudy.solution.headline)}</p> : null}
          {implementation.length > 0 ? (
            <ul className="list-disc pl-5 space-y-1 text-sm mt-2">
              {implementation.map((item, idx) => <li key={idx}>{item}</li>)}
            </ul>
          ) : null}
          {caseStudy.solution?.timeline ? (
            <p className="text-xs mt-2 text-muted-foreground">Timeline: {String(caseStudy.solution.timeline)}</p>
          ) : null}
        </div>

        <div className="border border-border rounded-lg p-4 bg-card">
          <h4 className="font-medium">Results</h4>
          {caseStudy.results?.headline ? <p className="text-sm mt-2">{String(caseStudy.results.headline)}</p> : null}
          {metrics.length > 0 ? (
            <div className="space-y-2 mt-2">
              {metrics.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <span className="font-medium">{String(item?.metric || 'Metric')}</span>: {String(item?.value || '')}
                  {item?.context ? <span className="text-muted-foreground"> ({String(item.context)})</span> : null}
                </div>
              ))}
            </div>
          ) : null}
          {caseStudy.results?.quote ? (
            <blockquote className="mt-2 border-l-2 border-primary/40 pl-3 text-sm text-muted-foreground">
              {String(caseStudy.results.quote)}
            </blockquote>
          ) : null}
        </div>

        {caseStudy.call_to_action ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-1">Call to Action</h4>
            <p className="text-sm">{String(caseStudy.call_to_action)}</p>
          </div>
        ) : null}

        {isEditing && (
          <div className="flex items-center justify-end gap-2 pt-4 border-t border-border">
            <button onClick={onCancel} className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors">
              Cancel
            </button>
            <button
              onClick={() => onSave({ ...rawContent, content: editedContent })}
              className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2"
            >
              <Save className="w-4 h-4" />
              Save Changes
            </button>
          </div>
        )}
      </div>
    );
  }

  // Handle battlecard + objection handler
  if (artifactType === 'battlecard' || artifactType === 'objection_handler') {
    const battlecard = asObject(editedContent);
    if (!battlecard) {
      return <div className="text-center py-8 text-muted-foreground">No battlecard content available</div>;
    }

    const strengths = toStringArray(battlecard.our_strengths);
    const weaknesses = toStringArray(battlecard.competitor_weaknesses);
    const proofPoints = toStringArray(battlecard.proof_points_to_use);
    const winThemes = Array.isArray(battlecard.win_themes) ? battlecard.win_themes : [];
    const trapQuestions = Array.isArray(battlecard.trap_setting_questions) ? battlecard.trap_setting_questions : [];
    const objections = Array.isArray(battlecard.objection_handling)
      ? battlecard.objection_handling
      : Object.entries(battlecard)
          .filter(([, value]) => typeof value === 'string')
          .map(([objection, response]) => ({ objection, response }));
    const landMines = Array.isArray(battlecard.land_mines) ? battlecard.land_mines : [];

    return (
      <div className="space-y-4">
        <div className="border border-border rounded-lg p-4 bg-card">
          <h3 className="text-xl font-semibold">{String(battlecard.battlecard_title || battlecard.title || 'Battlecard')}</h3>
          {battlecard.quick_summary ? <p className="text-sm mt-2 text-muted-foreground">{String(battlecard.quick_summary)}</p> : null}
        </div>

        {strengths.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Our Strengths</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">{strengths.map((item, idx) => <li key={idx}>{item}</li>)}</ul>
          </div>
        ) : null}

        {weaknesses.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Competitor Weaknesses</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">{weaknesses.map((item, idx) => <li key={idx}>{item}</li>)}</ul>
          </div>
        ) : null}

        {winThemes.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Win Themes</h4>
            <div className="space-y-2">
              {winThemes.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(item?.theme || `Theme ${idx + 1}`)}</div>
                  {item?.talking_point ? <div className="text-muted-foreground">{String(item.talking_point)}</div> : null}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {trapQuestions.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Trap-setting Questions</h4>
            <div className="space-y-2">
              {trapQuestions.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div>{String(item?.question || '')}</div>
                  {item?.why_it_helps ? <div className="text-muted-foreground">{String(item.why_it_helps)}</div> : null}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {objections.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Objection Handling</h4>
            <div className="space-y-3">
              {objections.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">Objection: {String(item?.objection || '')}</div>
                  <div className="text-muted-foreground mt-1">Response: {String(item?.response || '')}</div>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {landMines.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Land Mines</h4>
            <div className="space-y-2">
              {landMines.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(item?.topic || `Topic ${idx + 1}`)}</div>
                  {item?.how_to_handle ? <div className="text-muted-foreground">{String(item.how_to_handle)}</div> : null}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {proofPoints.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Proof Points To Use</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">{proofPoints.map((item, idx) => <li key={idx}>{item}</li>)}</ul>
          </div>
        ) : null}
      </div>
    );
  }

  // Handle blog post
  if (artifactType === 'blog_post') {
    const blogPost = asObject(editedContent);
    if (!blogPost) {
      return <div className="text-center py-8 text-muted-foreground">No blog post content available</div>;
    }

    const keywords = toStringArray(blogPost.target_keywords);
    const sections = Array.isArray(blogPost.sections) ? blogPost.sections : [];
    const internalLinks = toStringArray(blogPost.internal_links_suggested);

    return (
      <div className="space-y-4">
        <div className="border border-border rounded-lg p-4 bg-card">
          <h3 className="text-xl font-semibold">{String(blogPost.title || 'Blog Post')}</h3>
          {blogPost.meta_description ? <p className="text-sm mt-1 text-muted-foreground">{String(blogPost.meta_description)}</p> : null}
          {keywords.length > 0 ? <p className="text-xs mt-2">Keywords: {keywords.join(', ')}</p> : null}
        </div>

        {blogPost.introduction ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Introduction</h4>
            <p className="text-sm whitespace-pre-wrap">{String(blogPost.introduction)}</p>
          </div>
        ) : null}

        {sections.length > 0 ? (
          <div className="space-y-3">
            {sections.map((section: any, idx: number) => (
              <div key={idx} className="border border-border rounded-lg p-4 bg-card">
                <h4 className="font-medium">{String(section?.heading || section?.title || `Section ${idx + 1}`)}</h4>
                {toStringArray(section?.key_points).length > 0 ? (
                  <ul className="list-disc pl-5 space-y-1 text-sm mt-2">
                    {toStringArray(section?.key_points).map((point, pIdx) => <li key={pIdx}>{point}</li>)}
                  </ul>
                ) : null}
                {section?.example_or_stat ? (
                  <p className="text-xs text-muted-foreground mt-2">{String(section.example_or_stat)}</p>
                ) : null}
              </div>
            ))}
          </div>
        ) : null}

        {(blogPost.product_mention?.placement || blogPost.product_mention?.copy) ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Product Mention</h4>
            {blogPost.product_mention?.placement ? <p className="text-sm">Placement: {String(blogPost.product_mention.placement)}</p> : null}
            {blogPost.product_mention?.copy ? <p className="text-sm mt-1">{String(blogPost.product_mention.copy)}</p> : null}
          </div>
        ) : null}

        {blogPost.conclusion ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Conclusion</h4>
            <p className="text-sm whitespace-pre-wrap">{String(blogPost.conclusion)}</p>
          </div>
        ) : null}

        {blogPost.call_to_action ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Call to Action</h4>
            <p className="text-sm">{String(blogPost.call_to_action)}</p>
          </div>
        ) : null}

        {internalLinks.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Internal Links Suggested</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">{internalLinks.map((item, idx) => <li key={idx}>{item}</li>)}</ul>
          </div>
        ) : null}
      </div>
    );
  }

  // Handle ROI calculator
  if (artifactType === 'roi_calculator') {
    const roi = asObject(editedContent);
    if (!roi) {
      return <div className="text-center py-8 text-muted-foreground">No ROI calculator content available</div>;
    }

    const inputVariables = Array.isArray(roi.input_variables) ? roi.input_variables : [];
    const assumptions = Array.isArray(roi.assumptions) ? roi.assumptions : [];
    const calculations = Array.isArray(roi.calculations) ? roi.calculations : [];
    const outputs = Array.isArray(roi.outputs) ? roi.outputs : [];
    const tips = toStringArray(roi.presenting_tips);
    const objectionResponses = Array.isArray(roi.objection_responses) ? roi.objection_responses : [];

    return (
      <div className="space-y-4">
        <div className="border border-border rounded-lg p-4 bg-card">
          <h3 className="text-xl font-semibold">{String(roi.calculator_name || roi.title || 'ROI Calculator')}</h3>
          {roi.introduction ? <p className="text-sm mt-1 text-muted-foreground">{String(roi.introduction)}</p> : null}
        </div>

        {inputVariables.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Input Variables</h4>
            <div className="space-y-2">
              {inputVariables.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(item?.name || `Variable ${idx + 1}`)}</div>
                  {item?.description ? <div className="text-muted-foreground">{String(item.description)}</div> : null}
                  <div className="text-xs text-muted-foreground mt-1">
                    {item?.unit ? `Unit: ${String(item.unit)}. ` : ''}{item?.default_value !== undefined ? `Default: ${String(item.default_value)}` : ''}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {assumptions.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Assumptions</h4>
            <div className="space-y-2">
              {assumptions.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <span className="font-medium">{String(item?.name || `Assumption ${idx + 1}`)}</span>: {String(item?.value || '')}
                  {item?.source ? <span className="text-muted-foreground"> ({String(item.source)})</span> : null}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {calculations.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Calculations</h4>
            <div className="space-y-2">
              {calculations.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(item?.name || `Calculation ${idx + 1}`)}</div>
                  {item?.formula ? <div className="font-mono text-xs mt-1">{String(item.formula)}</div> : null}
                  {item?.explanation ? <div className="text-muted-foreground mt-1">{String(item.explanation)}</div> : null}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {outputs.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Outputs</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">
              {outputs.map((item: any, idx: number) => (
                <li key={idx}>
                  <span className="font-medium">{String(item?.name || `Output ${idx + 1}`)}</span>
                  {item?.description ? ` - ${String(item.description)}` : ''}
                  {item?.format ? ` (${String(item.format)})` : ''}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {tips.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Presenting Tips</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">{tips.map((tip, idx) => <li key={idx}>{tip}</li>)}</ul>
          </div>
        ) : null}

        {objectionResponses.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Objection Responses</h4>
            <div className="space-y-2">
              {objectionResponses.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(item?.question || '')}</div>
                  <div className="text-muted-foreground mt-1">{String(item?.response || '')}</div>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  // Handle landing page
  if (artifactType === 'landing_page') {
    const landing = asObject(editedContent);
    if (!landing) {
      return <div className="text-center py-8 text-muted-foreground">No landing page content available</div>;
    }

    const sections = Array.isArray(landing.sections) ? landing.sections : [];
    const features = toStringArray(landing.features ?? landing.value_props ?? landing.benefits);
    const testimonials = Array.isArray(landing.testimonials) ? landing.testimonials : [];
    const faq = Array.isArray(landing.faq) ? landing.faq : [];

    return (
      <div className="space-y-4">
        <div className="border border-border rounded-lg p-4 bg-card">
          <h3 className="text-xl font-semibold">{String(landing.headline || landing.title || 'Landing Page')}</h3>
          {landing.subheadline ? <p className="text-muted-foreground mt-1">{String(landing.subheadline)}</p> : null}
          {landing.hero_copy ? <p className="text-sm mt-3 whitespace-pre-wrap">{String(landing.hero_copy)}</p> : null}
          {landing.cta || landing.hero_cta ? (
            <div className="mt-3 inline-flex items-center px-3 py-1.5 rounded-lg bg-primary/10 text-primary text-sm font-medium">
              {String(landing.cta || landing.hero_cta)}
            </div>
          ) : null}
        </div>

        {features.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Features / Benefits</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">{features.map((item, idx) => <li key={idx}>{item}</li>)}</ul>
          </div>
        ) : null}

        {sections.length > 0 ? (
          <div className="space-y-3">
            {sections.map((section: any, idx: number) => (
              <div key={idx} className="border border-border rounded-lg p-4 bg-card">
                <h4 className="font-medium">{String(section?.title || section?.heading || `Section ${idx + 1}`)}</h4>
                {section?.content ? <p className="text-sm mt-2 whitespace-pre-wrap">{String(section.content)}</p> : null}
                {toStringArray(section?.bullets).length > 0 ? (
                  <ul className="list-disc pl-5 space-y-1 text-sm mt-2">
                    {toStringArray(section?.bullets).map((item, bIdx) => <li key={bIdx}>{item}</li>)}
                  </ul>
                ) : null}
              </div>
            ))}
          </div>
        ) : null}

        {testimonials.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">Testimonials</h4>
            <div className="space-y-3">
              {testimonials.map((item: any, idx: number) => (
                <blockquote key={idx} className="border-l-2 border-primary/40 pl-3 text-sm text-muted-foreground">
                  {String(item?.quote || item?.text || '')}
                  {(item?.author || item?.name) ? (
                    <div className="text-xs mt-1">- {String(item.author || item.name)}</div>
                  ) : null}
                </blockquote>
              ))}
            </div>
          </div>
        ) : null}

        {faq.length > 0 ? (
          <div className="border border-border rounded-lg p-4 bg-card">
            <h4 className="font-medium mb-2">FAQ</h4>
            <div className="space-y-3">
              {faq.map((item: any, idx: number) => (
                <div key={idx} className="text-sm">
                  <div className="font-medium">{String(item?.question || `Question ${idx + 1}`)}</div>
                  <div className="text-muted-foreground mt-1">{String(item?.answer || '')}</div>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  // Fallback for other artifact types - show formatted JSON but ALWAYS hide metadata
  // Use stripInternalMetadata to ensure no internal fields leak through
  const displayContent = stripInternalMetadata(content);
  
  // If after stripping metadata, the content is empty or just has an empty object, show a message
  const hasContent = displayContent && Object.keys(displayContent).length > 0;

  return (
    <div className="space-y-4">
      {isEditing ? (
        <>
          <textarea
            value={JSON.stringify(stripInternalMetadata(editedContent), null, 2)}
            onChange={(e) => {
              try {
                setEditedContent(JSON.parse(e.target.value));
              } catch {
                // Invalid JSON, ignore
              }
            }}
            className="w-full px-4 py-3 text-sm font-mono bg-secondary/30 border border-border rounded-lg resize-none min-h-[300px]"
          />
          <div className="flex items-center justify-end gap-2 pt-4 border-t border-border">
            <button
              onClick={onCancel}
              className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => onSave({ ...rawContent, content: editedContent })}
              className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2"
            >
              <Save className="w-4 h-4" />
              Save Changes
            </button>
          </div>
        </>
      ) : hasContent ? (
        <pre className="whitespace-pre-wrap bg-secondary/30 rounded-lg p-4 text-sm overflow-auto max-h-[400px]">
          {JSON.stringify(displayContent, null, 2)}
        </pre>
      ) : (
        <div className="text-center py-8 text-muted-foreground">
          <p>No content available</p>
        </div>
      )}
    </div>
  );
}
