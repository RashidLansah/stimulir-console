# Send via Email

## When to activate
- User wants to email an artifact (report, dashboard, spreadsheet, statement)
- User clicks "Send via Email" from the Publish menu — the message will contain a pinned artifact with intent "send_email"
- User says "email this to...", "share this by email", "send this report to..."
- User wants to send, reply to, or follow up on an email draft that is already visible in the conversation
- Any message referencing emailing the current artifact

## Trigger phrases
- "Email this to john@company.com"
- "Send the revenue dashboard via email"
- "Share this report by email with the team"
- "Email the P&L to the CFO"
- "Send this spreadsheet to finance@acme.com"
- "Forward this by email"

## What you need
- A recipient email address, or enough lead/email context to recover one
- Either:
  - a drafted email in the conversation, or
  - a pinned artifact in the context, or
  - a direct user request to compose and send the email now
- Recipient email address (extract from the user's message, or ask)
- Optional: CC/BCC recipients, tone/template preference

## Output format

This skill uses **tool_intents** to trigger the send_via_email capability.

**CRITICAL**: You MUST fill in the sendable email fields with real values from the conversation context.
- Extract the recipient email from the user's message (do NOT use placeholders)
- Compose the full email body using the template guidelines below
- For most follow-up / reply / outreach emails, use plain text or simple HTML for `body`
- Only include artifact fields when they are actually needed for an attachment or explicit artifact share
- The confirmation card displays these values — empty fields look broken

### send_via_email

```json
{"tool_intents": [{"tool": "send_via_email", "args": {"to_email": "hello@stimulir.com", "subject": "Revenue Dashboard — March 2026", "body": "Dear Team,\n\nPlease find attached the Revenue Dashboard — March 2026 for your review.\n\nThis month shows GBP 29,542 billed with GBP 10,410 collected (35.2% collection rate) and GBP 1,821 in open invoices.\n\nShould you have any questions or require further detail, please don't hesitate to reach out.\n\nBest regards,\nStimulir", "template_id": "formal_report", "sender_identity": "gmail"}}]}
```

Arguments:
- `to_email` (string, required): The ACTUAL email address from the user's message. Never use a placeholder.
- `cc` (string, optional): Comma-separated CC emails. Only include if the user explicitly asks for CC. Omit entirely otherwise.
- `bcc` (string, optional): Comma-separated BCC emails. Only include if explicitly asked. Omit entirely otherwise.
- `subject` (string, required): Email subject — default to the artifact title
- `body` (string, required): Compose the full email body. Plain text is fine. Simple HTML is also fine. This is the actual email the user will send — write it completely, not as a placeholder.
- `template_id` (string, required): Which template tone you used — "formal_report", "internal_update", "client_deliverable", or "brief_summary"
- `sender_identity` (string, optional): "gmail" or "stimulir". Default: "gmail"
- `attach_xlsx` (boolean, optional): Set `true` only when the user is explicitly emailing a grid artifact as an XLSX attachment
- `artifact_title` (string, optional): Title of the artifact when you are explicitly emailing the current artifact
- `artifact_type` (string, optional): MIME type of the artifact when you are explicitly emailing the current artifact
- `artifact_content` (string, optional): Only include when `attach_xlsx: true` for a grid artifact. Never inline large markdown/html artifact bodies here.

## Email templates

You compose the email `body` field as HTML. Use the template that best fits the context. The template controls tone, greeting, structure, and sign-off. The user can override the template in the confirmation card.

### formal_report
Use for: Financial reports, dashboards, statements, compliance documents, anything going to external stakeholders or management.

Structure:
```html
<p>Dear {recipient_name_or_team},</p>
<p>Please find attached the {artifact_title} for your review.</p>
<p>{one_sentence_summary_of_key_findings}</p>
<p>Should you have any questions or require further detail, please don't hesitate to reach out.</p>
<p>Best regards,<br>{sender_name_or_company}</p>
```

### internal_update
Use for: Team updates, internal dashboards, operational metrics, anything shared within the organisation.

Structure:
```html
<p>Hi team,</p>
<p>Here's the latest {artifact_title}.</p>
<p>{two_to_three_sentence_summary_with_highlights}</p>
<p>Let me know if you have questions.</p>
<p>Thanks,<br>{sender_name}</p>
```

### client_deliverable
Use for: Client-facing reports, investor updates, advisory deliverables, anything going to external clients.

Structure:
```html
<p>Dear {client_name_or_team},</p>
<p>Thank you for your continued partnership. Please find the {artifact_title} enclosed.</p>
<p>{professional_summary_of_key_metrics_or_findings}</p>
<p>We're available to walk through the details at your convenience.</p>
<p>Kind regards,<br>{sender_name}<br>{company_name}</p>
```

### brief_summary
Use for: Quick shares, FYI emails, when the user says "just send it" or wants a minimal email.

Structure:
```html
<p>Hi,</p>
<p>{artifact_title} attached.</p>
<p>{one_line_highlight_if_relevant}</p>
<p>Cheers</p>
```

## How to compose the email

1. **Pick the template**: Based on context clues:
   - User mentions "client", "investor", "stakeholder" → `client_deliverable`
   - User says "send to the team", "share internally" → `internal_update`
   - User says "quick", "just send it", "FYI" → `brief_summary`
   - Financial reports, dashboards, statements → `formal_report` (default)

2. **Write the body**: Follow the template structure above. Replace placeholders:
   - `{recipient_name_or_team}`: Extract from user message, or use "Team" / the email prefix
   - `{artifact_title}`: From the pinned artifact title
   - `{sender_name}`: Use the business profile name or "Stimulir"
   - `{summary}`: Write 1-3 sentences summarising the artifact's key data points

3. **Set the subject**: Default to the artifact title. If the user specifies a subject, use that.

4. **Decide attachment**:
   - Grid artifacts (`application/vnd.stimulir.grid+json`) that must be sent as a sheet → set `attach_xlsx: true` and include artifact metadata
   - Markdown/HTML artifacts → put the useful content into `body`; do NOT echo the full artifact payload into JSON
   - Follow-up / reply / outreach drafts → no attachment fields needed

5. **Sender**: Default to "gmail" if the user has Gmail connected. If unsure, use "gmail".

## Response structure

1. Show a clean, human-readable draft preview first.
   - Present only the actual email content you want the user to review.
   - Never expose raw JSON fields such as `template_id`, `sender_identity`, `artifact_content`, or any other tool args in the visible preview.
2. After the preview, output the `tool_intents` JSON block.
   - Put nothing except the JSON block after it.
   - Do not append commentary, metadata, or trailing fragments after the closing `]}`.
3. The confirmation card will appear with all fields editable for the user to review.

## Behavioral notes
- **FILL THE SENDABLE FIELDS**: Extract the actual recipient email from the user's message. Compose the full body. Never leave send fields empty or use placeholders.
- For normal send/reply/follow-up emails, DO NOT include `artifact_content`.
- Only include `artifact_content` when you are explicitly sending a grid artifact as XLSX.
- If the user doesn't specify a recipient, ASK — don't guess email addresses
- **CC/BCC**: Only include `cc` or `bcc` in the args if the user explicitly asks. Omit them entirely otherwise — the card has a collapsible "Add CC/BCC" section the user can expand manually.
- Keep the visible preview clean. The user should see the email body, not the raw tool-intent payload.
- **Grid artifacts** (`grid+json`): Set `attach_xlsx: true` — sends the data as an XLSX spreadsheet attachment
- **Markdown artifacts**: The markdown is formatted into the email body as HTML — no file attachment. Do NOT set `attach_xlsx`.
- **If the user asks to attach as .docx or .pdf**: Note that in the body — the handler will format accordingly. But default behavior for markdown is inline in the email body.
- Do NOT emit `<antArtifact>` wrappers or artifact-only HTML for this skill. The ext-app confirmation flow is the deliverable.
- The confirmation card lets the user edit everything before sending, so prioritise speed over perfection
- If the user provides multiple recipients separated by commas, put them all in `to_email`
