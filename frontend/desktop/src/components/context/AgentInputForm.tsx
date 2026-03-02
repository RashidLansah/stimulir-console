import React, { useState, useMemo } from 'react';
import { motion } from 'framer-motion';
import {
  Bot,
  Send,
  Loader2,
  AlertCircle,
  Eye,
  EyeOff,
  CheckSquare,
  Square
} from 'lucide-react';
import { cn } from '@/lib/utils';
import apiClient from '@/lib/api/client';

/**
 * JSON Schema format for Agent GUI Protocol
 *
 * Example schema:
 * {
 *   "type": "object",
 *   "title": "Login Required",
 *   "description": "Gmail session expired. Please provide credentials.",
 *   "properties": {
 *     "email": { "type": "string", "title": "Email", "format": "email" },
 *     "action": {
 *       "type": "string",
 *       "title": "What should we do?",
 *       "enum": ["retry", "skip", "manual"],
 *       "enumNames": ["Retry with new session", "Skip research", "Provide manually"]
 *     },
 *     "additional_context": { "type": "string", "title": "Additional Context" }
 *   },
 *   "required": ["action"]
 * }
 */

interface JSONSchemaProperty {
  type: 'string' | 'number' | 'boolean' | 'array';
  title?: string;
  description?: string;
  format?: 'email' | 'password' | 'uri' | 'date' | 'textarea';
  enum?: string[];
  enumNames?: string[]; // Human-readable labels for enum values
  default?: any;
  items?: { enum?: string[]; enumNames?: string[] }; // For array types (multi-select)
}

interface JSONSchema {
  type: 'object';
  title?: string;
  description?: string;
  properties: Record<string, JSONSchemaProperty>;
  required?: string[];
}

interface AgentContext {
  reason?: string;
  step?: string;
  attempts?: number;
  url?: string;
  [key: string]: any;
}

interface ContextRequest {
  id: string;
  task_id?: string | null;
  chat_session_id?: string | null;
  workspace_domain?: string | null;
  business_profile_id?: string | null;
  sandbox_session_id?: string | null;
  request_type: string;
  message: string;
  status: string;
  created_at: string;
  input_schema?: JSONSchema | Record<string, any>;
  requested_by_agent?: boolean;
  agent_context?: AgentContext | Record<string, any>;
}

interface AgentInputFormProps {
  request: ContextRequest;
  onResponseAdded: () => void;
  onCancel?: () => void;
}

// Render a single form field based on JSON Schema property
function SchemaField({
  name,
  property,
  value,
  onChange,
  required,
  error
}: {
  name: string;
  property: JSONSchemaProperty;
  value: any;
  onChange: (value: any) => void;
  required: boolean;
  error?: string;
}) {
  const [showPassword, setShowPassword] = useState(false);

  const label = property.title || name;
  const description = property.description;

  // String with enum = select/radio
  if (property.type === 'string' && property.enum) {
    return (
      <div className="space-y-2">
        <label className="block text-sm font-medium text-foreground">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
        {description && (
          <p className="text-xs text-muted-foreground">{description}</p>
        )}
        <div className="space-y-2">
          {property.enum.map((option, idx) => {
            const optionLabel = property.enumNames?.[idx] || option;
            return (
              <label
                key={option}
                className={cn(
                  "flex items-center gap-3 p-3 rounded-xl border-2 cursor-pointer transition-all",
                  value === option
                    ? "border-primary bg-primary/5"
                    : "border-transparent bg-secondary/50 hover:bg-secondary"
                )}
              >
                <input
                  type="radio"
                  name={name}
                  value={option}
                  checked={value === option}
                  onChange={() => onChange(option)}
                  className="sr-only"
                />
                <div className={cn(
                  "w-4 h-4 rounded-full border-2 flex items-center justify-center",
                  value === option ? "border-primary" : "border-muted-foreground"
                )}>
                  {value === option && (
                    <div className="w-2 h-2 rounded-full bg-primary" />
                  )}
                </div>
                <span className={cn(
                  "text-sm",
                  value === option ? "text-primary font-medium" : "text-foreground"
                )}>
                  {optionLabel}
                </span>
              </label>
            );
          })}
        </div>
        {error && <p className="text-sm text-red-500">{error}</p>}
      </div>
    );
  }

  // Array with enum items = multi-select checkboxes
  if (property.type === 'array' && property.items?.enum) {
    const selectedValues = Array.isArray(value) ? value : [];
    return (
      <div className="space-y-2">
        <label className="block text-sm font-medium text-foreground">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
        {description && (
          <p className="text-xs text-muted-foreground">{description}</p>
        )}
        <div className="space-y-2">
          {property.items.enum.map((option, idx) => {
            const optionLabel = property.items?.enumNames?.[idx] || option;
            const isSelected = selectedValues.includes(option);
            return (
              <label
                key={option}
                className={cn(
                  "flex items-center gap-3 p-3 rounded-xl border-2 cursor-pointer transition-all",
                  isSelected
                    ? "border-primary bg-primary/5"
                    : "border-transparent bg-secondary/50 hover:bg-secondary"
                )}
              >
                <button
                  type="button"
                  onClick={() => {
                    if (isSelected) {
                      onChange(selectedValues.filter(v => v !== option));
                    } else {
                      onChange([...selectedValues, option]);
                    }
                  }}
                  className="flex items-center"
                >
                  {isSelected ? (
                    <CheckSquare className="w-5 h-5 text-primary" />
                  ) : (
                    <Square className="w-5 h-5 text-muted-foreground" />
                  )}
                </button>
                <span className={cn(
                  "text-sm",
                  isSelected ? "text-primary font-medium" : "text-foreground"
                )}>
                  {optionLabel}
                </span>
              </label>
            );
          })}
        </div>
        {error && <p className="text-sm text-red-500">{error}</p>}
      </div>
    );
  }

  // Boolean = checkbox
  if (property.type === 'boolean') {
    return (
      <div className="space-y-2">
        <label
          className={cn(
            "flex items-center gap-3 p-3 rounded-xl border-2 cursor-pointer transition-all",
            value
              ? "border-primary bg-primary/5"
              : "border-transparent bg-secondary/50 hover:bg-secondary"
          )}
        >
          <button
            type="button"
            onClick={() => onChange(!value)}
            className="flex items-center"
          >
            {value ? (
              <CheckSquare className="w-5 h-5 text-primary" />
            ) : (
              <Square className="w-5 h-5 text-muted-foreground" />
            )}
          </button>
          <div>
            <span className={cn(
              "text-sm",
              value ? "text-primary font-medium" : "text-foreground"
            )}>
              {label}
            </span>
            {description && (
              <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
            )}
          </div>
        </label>
        {error && <p className="text-sm text-red-500">{error}</p>}
      </div>
    );
  }

  // Password field
  if (property.type === 'string' && property.format === 'password') {
    return (
      <div className="space-y-2">
        <label className="block text-sm font-medium text-foreground">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
        {description && (
          <p className="text-xs text-muted-foreground">{description}</p>
        )}
        <div className="relative">
          <input
            type={showPassword ? 'text' : 'password'}
            value={value || ''}
            onChange={(e) => onChange(e.target.value)}
            className={cn(
              "w-full px-4 py-3 pr-12 rounded-xl border bg-background text-foreground",
              "focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary",
              error ? "border-red-300" : "border-border"
            )}
          />
          <button
            type="button"
            onClick={() => setShowPassword(!showPassword)}
            className="absolute right-3 top-1/2 -translate-y-1/2 p-1 hover:bg-secondary rounded transition-colors"
          >
            {showPassword ? (
              <EyeOff className="w-5 h-5 text-muted-foreground" />
            ) : (
              <Eye className="w-5 h-5 text-muted-foreground" />
            )}
          </button>
        </div>
        {error && <p className="text-sm text-red-500">{error}</p>}
      </div>
    );
  }

  // Textarea
  if (property.type === 'string' && property.format === 'textarea') {
    return (
      <div className="space-y-2">
        <label className="block text-sm font-medium text-foreground">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
        {description && (
          <p className="text-xs text-muted-foreground">{description}</p>
        )}
        <textarea
          value={value || ''}
          onChange={(e) => onChange(e.target.value)}
          rows={4}
          className={cn(
            "w-full px-4 py-3 rounded-xl border bg-background text-foreground resize-none",
            "focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary",
            error ? "border-red-300" : "border-border"
          )}
        />
        {error && <p className="text-sm text-red-500">{error}</p>}
      </div>
    );
  }

  // Number field
  if (property.type === 'number') {
    return (
      <div className="space-y-2">
        <label className="block text-sm font-medium text-foreground">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
        {description && (
          <p className="text-xs text-muted-foreground">{description}</p>
        )}
        <input
          type="number"
          value={value ?? ''}
          onChange={(e) => onChange(e.target.value ? Number(e.target.value) : undefined)}
          className={cn(
            "w-full px-4 py-3 rounded-xl border bg-background text-foreground",
            "focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary",
            error ? "border-red-300" : "border-border"
          )}
        />
        {error && <p className="text-sm text-red-500">{error}</p>}
      </div>
    );
  }

  // Default: text input (string with optional format)
  const inputType = property.format === 'email' ? 'email' : property.format === 'uri' ? 'url' : property.format === 'date' ? 'date' : 'text';

  return (
    <div className="space-y-2">
      <label className="block text-sm font-medium text-foreground">
        {label}
        {required && <span className="text-red-500 ml-1">*</span>}
      </label>
      {description && (
        <p className="text-xs text-muted-foreground">{description}</p>
      )}
      <input
        type={inputType}
        value={value || ''}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          "w-full px-4 py-3 rounded-xl border bg-background text-foreground",
          "focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary",
          error ? "border-red-300" : "border-border"
        )}
      />
      {error && <p className="text-sm text-red-500">{error}</p>}
    </div>
  );
}

export function AgentInputForm({ request, onResponseAdded, onCancel }: AgentInputFormProps) {
  // Cast to proper types for type safety
  const schema = request.input_schema as JSONSchema | undefined;
  const agentContext = request.agent_context as AgentContext | undefined;

  // Initialize form values from schema defaults
  const initialValues = useMemo(() => {
    if (!schema?.properties) return {};
    const values: Record<string, any> = {};
    for (const [key, prop] of Object.entries(schema.properties)) {
      if (prop.default !== undefined) {
        values[key] = prop.default;
      } else if (prop.type === 'boolean') {
        values[key] = false;
      } else if (prop.type === 'array') {
        values[key] = [];
      }
    }
    return values;
  }, [schema]);

  const [formValues, setFormValues] = useState<Record<string, any>>(initialValues);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const updateValue = (key: string, value: any) => {
    setFormValues(prev => ({ ...prev, [key]: value }));
    // Clear error when user modifies field
    if (errors[key]) {
      setErrors(prev => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    }
  };

  const validate = (): boolean => {
    if (!schema?.properties) return true;
    const newErrors: Record<string, string> = {};
    const required = schema.required || [];

    for (const field of required) {
      const value = formValues[field];
      if (value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0)) {
        const label = schema.properties[field]?.title || field;
        newErrors[field] = `${label} is required`;
      }
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!validate()) return;

    setIsSubmitting(true);
    setSubmitError(null);

    try {
      // Submit as a context response with structured data
      await apiClient.post('/api/v1/context/responses/', {
        request_id: request.id,
        context_type: 'agent_input',
        title: schema?.title || 'Agent Input Response',
        content: JSON.stringify(formValues),
        metadata: {
          schema_title: schema?.title,
          form_values: formValues,
          agent_context: agentContext
        },
        source: 'agent_gui'
      });

      onResponseAdded();
    } catch (err: any) {
      console.error('Failed to submit agent input:', err);
      setSubmitError(err.response?.data?.detail || 'Failed to submit response');
    } finally {
      setIsSubmitting(false);
    }
  };

  // If no schema, show fallback message
  if (!schema?.properties) {
    return (
      <div className="p-4 bg-amber-50 border border-amber-200 rounded-xl">
        <div className="flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-medium text-amber-800">Agent needs input</p>
            <p className="text-sm text-amber-700 mt-1">{request.message}</p>
            <p className="text-xs text-amber-600 mt-2">
              No input schema provided. Please contact support.
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="bg-card rounded-2xl border border-border overflow-hidden"
    >
      {/* Header */}
      <div className="px-5 py-4 bg-gradient-to-r from-purple-500/10 to-blue-500/10 border-b border-border">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-xl bg-purple-100">
            <Bot className="w-5 h-5 text-purple-600" />
          </div>
          <div>
            <h3 className="font-semibold text-foreground">
              {schema.title || 'Agent Needs Input'}
            </h3>
            {schema.description && (
              <p className="text-sm text-muted-foreground mt-0.5">
                {schema.description}
              </p>
            )}
          </div>
        </div>

        {/* Agent context (why input is needed) */}
        {agentContext && (
          <div className="mt-3 p-3 bg-secondary/50 rounded-lg">
            <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-1">
              Why this is needed
            </p>
            <p className="text-sm text-foreground">
              {agentContext.reason || 'The research agent needs additional information to continue.'}
            </p>
            {agentContext.step && (
              <p className="text-xs text-muted-foreground mt-1">
                Step: {agentContext.step}
                {agentContext.attempts && ` (Attempt ${agentContext.attempts})`}
              </p>
            )}
          </div>
        )}
      </div>

      {/* Form */}
      <form onSubmit={handleSubmit} className="p-5 space-y-5">
        {Object.entries(schema.properties).map(([key, property]) => (
          <SchemaField
            key={key}
            name={key}
            property={property}
            value={formValues[key]}
            onChange={(value) => updateValue(key, value)}
            required={schema.required?.includes(key) || false}
            error={errors[key]}
          />
        ))}

        {submitError && (
          <div className="p-3 bg-red-50 border border-red-200 rounded-lg">
            <p className="text-sm text-red-600">{submitError}</p>
          </div>
        )}

        {/* Actions */}
        <div className="flex gap-3 pt-2">
          {onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="flex-1 px-4 py-3 bg-secondary hover:bg-secondary/80 text-foreground rounded-xl font-medium transition-colors"
            >
              Cancel
            </button>
          )}
          <button
            type="submit"
            disabled={isSubmitting}
            className={cn(
              "flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl font-medium transition-all",
              isSubmitting
                ? "bg-primary/50 text-primary-foreground/50 cursor-not-allowed"
                : "bg-primary hover:bg-primary/90 text-primary-foreground"
            )}
          >
            {isSubmitting ? (
              <>
                <Loader2 className="w-5 h-5 animate-spin" />
                Submitting...
              </>
            ) : (
              <>
                <Send className="w-5 h-5" />
                Submit Response
              </>
            )}
          </button>
        </div>
      </form>
    </motion.div>
  );
}

export default AgentInputForm;
