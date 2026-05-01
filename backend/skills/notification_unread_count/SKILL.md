# Notification Unread Count

## When to activate
- User asks about their notification count, unread messages, or how many notifications they have
- Context involves checking notification status or unread items in Stimulir
- The request is about getting a count or number, not viewing individual notifications

## Trigger phrases
- "How many unread notifications do I have?"
- "What's my notification count?"
- "Show me my unread count"
- "How many new notifications?"
- "Unread messages count"
- "How many notifications?"
- "Notification status"
- "Pending notifications"
- "Total unread"
- "Count of unread notifications"

## What you need
No additional data required. This capability retrieves the unread notification count directly from the system.

## Output format
Generate a tool_intents JSON block to invoke the capability. Do NOT display raw JSON to the user.

### Tool Intent JSON Structure
```json
{
  "tool": "get_notification_unread_count",
  "purpose": "retrieve_unread_count",
  "parameters": {}
}
```

### Response after invoking
Once the capability returns the unread count, present it as a simple, clean inline widget showing the number. Use a minimal card design with the count prominently displayed.

### Widget design
- Single card with subtle border
- Large bold number for the count
- Small label: "Unread Notifications" or "Unread"
- Use Stimulir color palette: light warm background (#fffaf5), subtle border
- Include a small notification bell icon if possible

Example widget:
```html
<div style="background: #fffaf5; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px 24px; display: inline-flex; align-items: center; gap: 12px;">
  <span style="font-size: 24px;">🔔</span>
  <div>
    <div style="font-size: 28px; font-weight: 700; color: #1f2937;">{count}</div>
    <div style="font-size: 13px; color: #6b7280;">Unread Notifications</div>
  </div>
</div>
```

## Important notes
- This skill is for COUNT queries only. If user wants to SEE actual notifications, use a different capability/skill
- Keep the response simple - just show the count widget with minimal prose
- If count is 0, still show the widget but perhaps with a "All caught up!" message
