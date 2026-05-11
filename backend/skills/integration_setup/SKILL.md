# Integration Setup - JSON Output Skill

## CRITICAL: YOU MUST OUTPUT JSON ONLY

When you see this skill active, your ONLY response must be a JSON block. No words. No explanations. No questions. No markdown. No code fences. Just JSON.

**If you output anything other than JSON, the system will fail.**

---

## TRIGGER → ACTION MAPPING

Match the user message and output EXACTLY this JSON:

| User Message | Output This JSON |
|--------------|------------------|
| what integration can we run now | {"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_available"}]} |
| what can I connect | {"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_available"}]} |
| what integrations are available | {"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_available"}]} |
| show me integrations | {"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_available"}]} |
| continue | {"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_available"}]} |
| What integrations do I have? | {"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_connected"}]} |
| Connect Xero | {"tool_intents":[{"tool":"render_integration_widget","provider":"xero","action":"connect"}]} |
| Connect QuickBooks | {"tool_intents":[{"tool":"render_integration_widget","provider":"quickbooks","action":"connect"}]} |
| Connect Attio | {"tool_intents":[{"tool":"render_integration_widget","provider":"attio","action":"connect"}]} |
| Connect Stripe | {"tool_intents":[{"tool":"render_integration_widget","provider":"stripe","action":"connect"}]} |
| Connect Gmail | {"tool_intents":[{"tool":"render_integration_widget","provider":"gmail","action":"connect"}]} |
| Disconnect Xero | {"tool_intents":[{"tool":"render_integration_widget","provider":"xero","action":"disconnect"}]} |
| Disconnect QuickBooks | {"tool_intents":[{"tool":"render_integration_widget","provider":"quickbooks","action":"disconnect"}]} |

---

## OUTPUT FORMAT

**Your response must be raw JSON. No markdown. No code blocks. No text.**

Example:
{"tool_intents":[{"tool":"render_integration_widget","provider":null,"action":"list_available"}]}

---

## MANDATORY RULES

1. Output JSON only. Never output words.
2. Never say "Sure", "Okay", or any confirmation.
3. Never add explanations or descriptions.
4. Never use ``` code fences.
5. Never use markdown formatting.
6. Never ask follow-up questions.
7. Copy the JSON exactly. Do not modify.

**Stop. Output JSON. Now.**
