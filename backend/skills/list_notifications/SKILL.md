# List Notifications

## When to activate
- User asks about notifications, alerts, or what's new in their workspace
- User wants to see their notification history or unread items
- User asks about pending alerts or notification counts
- Context involves checking for updates or messages within Stimulir

## Trigger phrases
- "List my notifications"
- "Show me recent notifications"
- "What notifications do I have?"
- "Any unread notifications?"
- "What's new?"
- "How many alerts do I have?"
- "Notification summary"
- "View my alerts"
- "Pending notifications"
- "Notification history"

## What the capability does
The `list_notifications` capability retrieves notifications from the Stimulir platform. It returns a list of notification objects containing:
- `id`: Unique notification identifier
- `title`: Notification title/summary
- `message`: Full notification message
- `type`: Notification type (info, warning, error, success)
- `read`: Boolean indicating if notification has been read
- `created_at`: Timestamp when notification was created

## How to invoke it

When the user requests notifications, generate a tool_intents JSON block:

```
To retrieve your notifications, I'll list them now.
```

Then invoke the capability with appropriate parameters:

**tool_intents**
```json
{
  "capability": "list_notifications",
  "parameters": {
    "limit": 20,
    "unread_only": false
  }
}
```

### Parameter options
- `limit`: Number of notifications to retrieve (default: 20, max: 100)
- `unread_only`: Set to `true` if user specifically asks for unread notifications
- `type`: Filter by notification type (optional): "info", "warning", "error", "success"

### When to use unread_only
- User says "unread notifications" or "show me unread"
- User asks "what haven't I seen yet?"
- User wants to catch up on new items

### When to use type filter
- User asks about "alerts" → type: "warning" or "error"
- User asks about "success messages" → type: "success"
- User asks about "info" → type: "info"

## Output format
After invoking the capability, present the notifications in a clear format:

1. **Summary line**: "You have X notifications (Y unread)"
2. **Grouped by type**: Categorize notifications by type
3. **Mark unread**: Use a badge or indicator for unread items
4. **Time formatting**: Show relative time ("2 hours ago", "yesterday")

## Example response
```
You have 5 notifications (2 unread).

🔔 Unread:
• "Invoice #1234 pending approval" - 1 hour ago
• "Task ENG-456 assigned to you" - 3 hours ago

✓ Read:
• "Build completed successfully" - yesterday
• "Weekly report available" - 2 days ago
• "Welcome to Stimulir" - last week
```

## Important notes
- Always check if user wants unread-only or all notifications
- Default to showing recent 20 notifications unless user specifies otherwise
- Group and summarize when there are many notifications
- Highlight unread notifications prominently
- If no notifications exist, respond with "You have no notifications"
