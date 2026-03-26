# Growth Pipeline Tracker

## When to activate
- User asks about pipeline status, funnel health, or lead progression
- User wants to see stage distribution or conversion metrics
- Context contains growth pipeline data with signals and leads at various stages

## Trigger phrases
- "What's my pipeline look like?"
- "Pipeline status"
- "How many leads do I have?"
- "Show me the funnel"
- "Growth overview"
- "What's converting?"

## What you need
- Pipeline stage counts from `growth_pipeline` context
- Lead data from `growth_leads` context
- Signal counts from `growth_signals` context

## Output format
Generate raw HTML widgets embedded BETWEEN prose paragraphs in your chat response.
Do NOT wrap them in antArtifact tags. The widgets render inline via sandboxed iframes.

CRITICAL STREAMING RULE — Each widget must be on its own line, separated from prose by blank lines:
```
Prose text here.

<div style="...">widget HTML</div>

Next prose paragraph.

<div style="...">second widget HTML</div>

Final prose paragraph.
```

Structure your response as:
1. One opening sentence with the headline numbers (total pipeline, conversion rate)
2. BLANK LINE
3. Inline widget: pipeline funnel dashboard (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (bottlenecks, velocity, what needs action)
6. BLANK LINE
7. Inline widget: lead action cards (one HTML block) — show leads that need attention
8. BLANK LINE
9. One closing sentence with the recommended next move

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the «slots» with computed values from context data.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block.

## Widget 1: Pipeline funnel dashboard

Replace the 7 «slots» with computed values. Stages: Signal → Qualified → Contacted → Engaged → Demo → Converted.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Growth Pipeline</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«TOTAL_LEADS» leads</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«N_SIGNALS» signals · «N_QUALIFIED» qualified · «N_CONTACTED» contacted</div></div><div style="text-align:right;"><div style="font-size:28px;font-weight:800;color:#0f172a;line-height:1;">«CONVERSION_PCT»%</div><div style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.05em;text-transform:uppercase;">Signal → Lead</div></div></div><div style="display:flex;gap:4px;margin-bottom:14px;height:8px;border-radius:4px;overflow:hidden;background:#e2e8f0;"><div style="flex:«N_SIGNALS»;background:#94a3b8;border-radius:4px 0 0 4px;" title="Signal"></div><div style="flex:«N_QUALIFIED»;background:#3b82f6;" title="Qualified"></div><div style="flex:«N_CONTACTED»;background:#8b5cf6;" title="Contacted"></div><div style="flex:«N_ENGAGED»;background:#f59e0b;" title="Engaged"></div><div style="flex:«N_CONVERTED»;background:#22c55e;border-radius:0 4px 4px 0;" title="Converted"></div></div><div style="display:flex;flex-wrap:wrap;gap:6px;"><div style="padding:6px 10px;border-radius:6px;background:#f1f5f9;font-size:11px;color:#64748b;"><span style="font-weight:700;color:#94a3b8;">«N_SIGNALS»</span> Signal</div><div style="padding:6px 10px;border-radius:6px;background:#eff6ff;font-size:11px;color:#64748b;"><span style="font-weight:700;color:#3b82f6;">«N_QUALIFIED»</span> Qualified</div><div style="padding:6px 10px;border-radius:6px;background:#f5f3ff;font-size:11px;color:#64748b;"><span style="font-weight:700;color:#8b5cf6;">«N_CONTACTED»</span> Contacted</div><div style="padding:6px 10px;border-radius:6px;background:#fffbeb;font-size:11px;color:#64748b;"><span style="font-weight:700;color:#f59e0b;">«N_ENGAGED»</span> Engaged</div><div style="padding:6px 10px;border-radius:6px;background:#f0fdf4;font-size:11px;color:#64748b;"><span style="font-weight:700;color:#22c55e;">«N_CONVERTED»</span> Converted</div></div></div>
```

Slot reference:
`«TOTAL_LEADS»` = total leads across all stages, `«N_SIGNALS»` = count at signal stage, `«N_QUALIFIED»` = qualified, `«N_CONTACTED»` = contacted, `«N_ENGAGED»` = engaged, `«N_CONVERTED»` = converted, `«CONVERSION_PCT»` = round(converted / total * 100) or 0 if no leads

## Widget 2: Lead action cards

Build this widget by assembling LEAD ROWS. Use the same outer wrapper pattern as the finance task cards.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;">
<div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;">
<span style="font-size:11px;font-weight:600;color:#64748b;">Leads needing action</span>
</div>
«LEAD_ROWS_HERE»
</div>
```

**Lead row** (one per lead that needs attention):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:5px;background:#fff;">
<div style="width:8px;height:8px;border-radius:50%;background:«STAGE_COLOR»;flex-shrink:0;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«LEAD_NAME»</div>
<div style="font-size:11px;color:#64748b;">«COMPANY» · «STAGE»</div>
</div>
<button onclick="sendPrompt('Advance «LEAD_NAME» to next stage (lead «LEAD_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #3b82f6;background:#eff6ff;color:#2563eb;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Advance</button>
</div>
```

Stage colors: signal=#94a3b8, qualified=#3b82f6, contacted=#8b5cf6, engaged=#f59e0b, demo=#f97316, converted=#22c55e

## Behavioral notes
- Calculate conversion rate: round(converted_count / total_count * 100)
- If any flex value is 0 for the funnel bar, omit that segment or use flex:0
- Show at most 6 leads in widget 2, prioritize those with stale next_action_at or no recent activity
- Use short lead ID (first 8 chars) in sendPrompt calls
