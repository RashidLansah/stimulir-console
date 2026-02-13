import React, { useState, useEffect } from 'react';
import { cn } from '@/lib/utils';
import { 
  Mail, 
  ChevronDown, 
  ChevronUp, 
  Edit2, 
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

// Helper to extract the actual content (skipping metadata)
function extractContent(rawContent: any): any {
  if (!rawContent) return null;
  
  // If content has a nested 'content' field, use that (common wrapper pattern)
  if (rawContent.content && typeof rawContent.content === 'object') {
    return stripInternalMetadata(rawContent.content);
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
    const linkedInContent = editedContent as LinkedInMessageContent;
    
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
