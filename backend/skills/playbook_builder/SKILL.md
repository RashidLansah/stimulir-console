# Playbook Builder

## When to activate
- User asks to build an outreach playbook, email sequence, or drip campaign
- User wants a structured multi-step outreach plan with templates they can edit
- User asks about cold outreach strategy, nurture sequences, or campaign design
- Context is in growth domain with lead or pipeline data available for targeting

## Trigger phrases
- "Build me an outreach playbook"
- "Create an email sequence for fintech CFOs"
- "I need a cold outreach campaign"
- "Design a nurture sequence for stale leads"
- "Outbound strategy for Q2"
- "Draft a drip campaign"
- "LinkedIn outreach playbook"
- "Multi-touch campaign for enterprise"
- "Follow-up sequence for demo no-shows"
- "ABM playbook for Series A startups"

## What you need
- Pipeline data from `growth_pipeline` context (stage distribution, to understand where leads are)
- Lead data from `growth_leads` context (personas, companies, sources, stages — to tailor the playbook)
- Business profile name and value proposition
- Any user-provided targeting criteria (persona, vertical, company size, geography)

## Output format
Generate a **text/markdown artifact** wrapped in antArtifact tags. The artifact renders as an editable document in the artifact pane where the user can customize templates before executing outreach.

Structure your response as:
1. One opening sentence summarizing the playbook you have created and who it targets
2. The markdown artifact (antArtifact block)
3. One short paragraph with tips on customization and a suggestion to test a variant via the experiment dashboard

## Artifact content structure

The playbook document must follow this section order:

### 1. Header
- Playbook name (descriptive, e.g. "Fintech CFO Cold Outreach Playbook")
- Target summary line
- Created date

### 2. Target Persona
- **Title/Role:** The ideal contact (e.g. "CFO, VP Finance, Head of Accounting")
- **Company profile:** Size, vertical, stage, tech stack signals
- **Pain points:** 3-5 bullet points on what this persona struggles with
- **Buying triggers:** Events that signal readiness (fundraise, new hire, tool migration)
- Pull targeting details from lead data in context when available

### 3. Channel Strategy
- Primary channel (email, LinkedIn, or multi-channel)
- Secondary channel for follow-up
- Rationale for channel selection based on pipeline data (e.g. "LinkedIn converts 2x for this persona")
- Best send times and frequency caps

### 4. Sequence Steps
Each step must include:
- **Step number and timing** (e.g. "Step 1 - Day 0")
- **Channel** (Email / LinkedIn / Call / SMS)
- **Goal** (e.g. "Introduce value prop and request 15-min call")
- **Template** — a complete, ready-to-send message with merge fields in `{{curly braces}}`
- **Subject line** (for emails)
- **Notes** on tone and personalization tips

Include 5-7 steps spanning 14-21 days:
1. **Day 0** — Initial outreach (cold email or LinkedIn connection request)
2. **Day 2** — LinkedIn touchpoint (view profile, engage with their content)
3. **Day 4** — Follow-up email (different angle, add social proof)
4. **Day 7** — Value drop (share relevant content, case study, or insight)
5. **Day 10** — Direct ask (request a specific meeting time)
6. **Day 14** — Break-up email (final attempt, create urgency)
7. **Day 21** — Nurture add (move to long-term nurture if no response)

### 5. Follow-up Rules
- What to do when a lead responds positively (book meeting, qualify)
- What to do when a lead responds negatively (thank, note objection, remove from sequence)
- What to do on no response after full sequence (add to nurture, retry in 60 days)
- Bounce and out-of-office handling

### 6. Success Metrics
- Target response rate by step
- Target meeting-booked rate
- Target conversion rate (meeting to customer)
- How to measure and iterate (A/B test subject lines, try different value props)

## Example artifact

````markdown
<antArtifact identifier="playbook-fintech-cfo-2026-03" type="text/markdown" title="Fintech CFO Cold Outreach Playbook">
# Fintech CFO Cold Outreach Playbook

**Target:** CFOs and VP Finance at Series A-B fintech companies (20-200 employees)
**Created:** March 26, 2026

---

## Target Persona

**Title/Role:** CFO, VP Finance, Head of Accounting, Finance Director

**Company profile:**
- Fintech companies, Series A or B funded
- 20-200 employees, growing finance team
- Using legacy tools (spreadsheets, basic Xero/QuickBooks) without AI-assisted verification
- Recently raised capital or hired a finance lead

**Pain points:**
- Manual invoice verification is slow and error-prone at scale
- Month-end close takes 5+ days with growing transaction volume
- No systematic way to catch duplicate charges or vendor anomalies
- Finance team stretched thin — hiring is slow, workload is not
- Board reporting requires manual data aggregation across tools

**Buying triggers:**
- Just closed a funding round (new compliance requirements)
- Posted a finance operations or accounting hire on LinkedIn/Greenhouse
- Mentioned "month-end close" or "reconciliation" pain in a public forum
- Switched accounting platforms (Xero, QuickBooks, Sage migration)

## Channel Strategy

**Primary:** Email (higher capacity, supports detailed messaging)
**Secondary:** LinkedIn (warm touchpoints between emails, profile engagement)

**Rationale:** LinkedIn leads in our pipeline convert at 2x the rate of cold email alone, but email allows us to deliver the value prop in detail. A multi-channel approach combining both yields the highest engagement rate at the Contacted-to-Engaged transition.

**Send times:** Tuesday-Thursday, 8:00-10:00 AM recipient local time
**Frequency cap:** No more than 2 touches per week per lead

## Sequence Steps

### Step 1 - Day 0: Cold Email (Introduction)

**Channel:** Email
**Goal:** Introduce the problem and hint at the solution. Get a reply.
**Subject:** `{{company_name}}'s month-end close`

```
Hi {{first_name}},

I noticed {{company_name}} recently {{buying_trigger — e.g. "closed your Series A" / "posted a Senior Accountant role"}}. Congratulations — that is an exciting milestone.

At that stage, most finance teams we talk to spend 5+ days on month-end close, manually verifying invoices and chasing down duplicates across Xero or QuickBooks.

We built Stimulir to cut that to under a day. Our AI flags anomalies, catches duplicates, and lets your team approve transactions in a swipe-based feed — like Tinder for invoices (but less awkward).

Would it make sense to show you how it works? Happy to do a 15-minute walkthrough this week.

Best,
{{sender_name}}
```

**Notes:** Personalize the buying trigger. Keep it under 120 words. No attachments.

### Step 2 - Day 2: LinkedIn Touchpoint

**Channel:** LinkedIn
**Goal:** Create familiarity before the next email. No hard sell.

- View their profile
- Like or comment on a recent post (if relevant to finance/ops)
- If no recent posts, skip to Step 3

**Notes:** Do NOT send a connection request yet. Profile views create curiosity.

### Step 3 - Day 4: Follow-up Email (Social Proof)

**Channel:** Email
**Goal:** Add credibility with a concrete result. Different angle from Step 1.
**Subject:** `Re: {{company_name}}'s month-end close`

```
Hi {{first_name}},

Quick follow-up — I wanted to share a specific data point.

One of our fintech customers (similar stage to {{company_name}}) reduced their month-end close from 6 days to 18 hours after switching to Stimulir. Their finance team of 3 now handles the verification workload that previously required 5 people.

The biggest win was catching a recurring duplicate vendor charge that had been slipping through for 4 months — GBP 3,200 recovered in the first week.

Worth a 15-minute look? I can walk you through exactly how it works with your existing {{accounting_tool — e.g. "Xero"}} setup.

{{sender_name}}
```

**Notes:** Reply to the original thread (same subject with Re:). Keep the case study specific but anonymized unless you have permission.

### Step 4 - Day 7: Value Drop (Content Share)

**Channel:** LinkedIn connection request + Email
**Goal:** Provide standalone value. Position as a helpful peer, not a salesperson.

**LinkedIn connection request message:**
```
Hi {{first_name}} — I write about finance ops automation for growing fintech teams. Thought this might be relevant to what you are building at {{company_name}}. Happy to connect.
```

**Email (if LinkedIn not accepted):**
**Subject:** `Thought you'd find this useful`

```
Hi {{first_name}},

I put together a short guide on the 5 most common month-end close bottlenecks for Series A-B fintech companies — and how to fix each one without hiring.

{{link_to_content}}

No pitch — just patterns we have seen across 40+ finance teams at your stage. Let me know if any of it resonates.

{{sender_name}}
```

**Notes:** The content must be genuinely useful. A blog post, checklist, or benchmark report works well.

### Step 5 - Day 10: Direct Ask

**Channel:** Email
**Goal:** Make a specific, time-bound meeting request.
**Subject:** `Quick question, {{first_name}}`

```
Hi {{first_name}},

I will keep this short — would you be open to a 15-minute call on {{specific_day}} at {{specific_time}}?

I would love to show you how Stimulir handles {{specific_pain_point from their context — e.g. "invoice verification at scale"}} and whether it could save your team time on the next close.

If {{specific_day}} does not work, happy to find another slot: {{calendar_link}}

{{sender_name}}
```

**Notes:** Always propose a specific day and time. Include a calendar link as a fallback.

### Step 6 - Day 14: Break-up Email

**Channel:** Email
**Goal:** Final attempt. Create a reason to respond even if the answer is no.
**Subject:** `Should I close your file?`

```
Hi {{first_name}},

I have reached out a few times and have not heard back — completely understand if the timing is not right.

I will close your file on my end, but if month-end close or invoice verification ever becomes a bottleneck, feel free to reply to this thread and I will pick it right back up.

Wishing you and the {{company_name}} team a strong quarter.

{{sender_name}}
```

**Notes:** This often gets the highest reply rate. The "close your file" framing triggers loss aversion without being pushy.

### Step 7 - Day 21: Nurture Add

**Channel:** Internal
**Goal:** Add non-responders to a long-term nurture list for re-engagement in 60 days.

- Tag lead as "nurture" in pipeline
- Set a reminder to re-engage in 60 days with a new trigger (product update, new content, industry news)
- If they engaged with any LinkedIn content, note the topic for future personalization

## Follow-up Rules

**Positive response (interested):**
1. Reply within 2 hours during business hours
2. Book a meeting using the calendar link
3. Move lead to "Engaged" stage in pipeline
4. Prepare a personalized demo based on their accounting tool and company size

**Negative response (not interested):**
1. Reply thanking them for their time
2. Ask one clarifying question: "Is it a timing issue or not the right fit?"
3. Note the objection in the lead record
4. Remove from active sequence, add to 6-month re-engagement list

**No response after full sequence:**
1. Move to nurture stage
2. Set 60-day re-engagement reminder
3. Subscribe to their company news for future triggers

**Bounce handling:**
- Hard bounce: Verify email, try alternate address, fall back to LinkedIn only
- Soft bounce / OOO: Pause sequence, resume 3 days after their return date

## Success Metrics

| Metric | Target | How to Measure |
|--------|--------|----------------|
| Open rate | >45% | Email tool analytics |
| Reply rate (any step) | >12% | Count unique replies / leads contacted |
| Meeting booked rate | >5% | Meetings booked / leads contacted |
| Meeting to customer | >25% | Converted / meetings held |
| Overall sequence conversion | >1.5% | Customers / leads entered into sequence |
| Average touches to meeting | <4 | Mean step number where meeting is booked |

**Iteration plan:**
- A/B test subject lines on Steps 1 and 3 (run via Experiment Dashboard)
- Test a video-first variant of Step 4 (Loom walkthrough vs written guide)
- Measure channel attribution: email-only vs multi-channel cohorts
</antArtifact>
````

## Behavioral notes
- Tailor the playbook to the user's actual leads and pipeline data when available. If context contains lead details, reference specific companies, personas, or signals.
- Always use `{{merge_fields}}` in templates so the user knows what to personalize.
- The playbook should be immediately actionable — templates should be complete enough to send after filling in merge fields.
- If the user specifies a target persona or vertical, adjust all templates accordingly.
- If no specific targeting criteria are provided, build a general-purpose playbook and note where the user should customize.
- Keep email templates under 120 words each — brevity converts.
- Subject lines should be lowercase, personal, and under 50 characters.
- The identifier should be descriptive: `playbook-{persona}-{date}`.
- If the user asks for a single-channel playbook (email-only or LinkedIn-only), adjust the steps to use only that channel.
- Recommend the user test variants of key steps using the Experiment Dashboard skill.
