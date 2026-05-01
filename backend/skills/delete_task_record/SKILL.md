# Delete Task Record

## When to activate
- User explicitly requests to delete, remove, or clear a task record from the Stimulir workspace
- User wants to remove a specific task from the task list
- Context involves task management in the Stimulir platform
- Request is about removing data from the system, not just viewing it

## Trigger phrases
- "Delete this task"
- "Remove this task from the list"
- "Delete task record"
- "Clear this task"
- "Remove that pending task"
- "Delete a task"
- "Drop the failed task"
- "Erase this record"
- "Remove completed tasks"
- "Delete my task"

## What you need
- **Task identification**: You must identify the specific task to delete. This can come from:
  - Explicit mention of a task identifier (e.g., task ID, Linear issue number)
  - Reference to a task shown in recent context (e.g., "that task", "this one")
  - Context from workspace_tasks showing available tasks
- **Workspace context**: The workspace_tasks data from runtime context
- **Confirmation**: This is a destructive action - you MUST confirm with the user before executing

## Output format
Generate a raw tool_intents JSON block that invokes the delete_task_record capability.

CRITICAL: The tool_intents block must be the ONLY output. Do not add prose, explanations, or any other text before or after the JSON block.

### Tool intent structure
```json
{
  "tool": "delete_task_record",
  "task_id": "<the specific task ID to delete>",
  "reason": "<optional brief reason if provided by user>"
}
```

### Confirmation flow
Before generating the tool_intents JSON:

1. **Identify the task**: Parse the user's request to determine which task they want deleted
   - If they mention a specific ID, use that
   - If they reference a task from context (e.g., "that failed one"), verify which task they mean
   - If unclear, ask for clarification

2. **Show what will be deleted**: Display the task summary so the user can confirm
   - "I'm about to delete: [Task ID] - [Summary]"
   - "This will permanently remove this task from your workspace"

3. **Wait for explicit confirmation**: Only proceed after user says "yes", "confirm", "go ahead", or similar

4. **Generate tool_intents**: Only after confirmation, output the JSON block

### Example confirmation exchange

**User**: "Delete that failed task"
**Assistant**: I see a failed task in your workspace:

- **ENG-892**: Payment integration test failing intermittently (failed)

Are you sure you want to delete this task? Type "yes" to confirm.

**User**: "yes"
**Assistant**:
```json
{
  "tool": "delete_task_record",
  "task_id": "eng-892",
  "reason": "User requested deletion of failed task"
}
```

## Error handling
- If no task ID is provided and context doesn't show any tasks → Ask user which task to delete
- If the task ID doesn't exist in workspace_tasks → Inform user and ask for clarification
- If user cancels confirmation → Acknowledge and do not generate tool_intents
