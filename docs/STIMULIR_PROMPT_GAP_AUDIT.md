# Stimulir Prompt Gap Audit

Date: 2026-03-21

## Scope

This audit compares Stimulir's current prompt stack against the behavior patterns visible in high-maturity consumer prompt systems such as the Anthropic and OpenAI prompt sets reviewed during this investigation.

This is not a claim that leaked prompts should be copied directly. The goal is to identify where Stimulir is already strong, where it is structurally weak, and what changes would most improve product behavior.

## Executive Assessment

- Prompt architecture: strong
- Prompt content quality: moderate
- Tool/action operating doctrine: moderate but incomplete
- Continuity and stateful behavior: weak
- Personality engineering: brand-strong, behavior-weak
- Surface-specific interaction design: underdeveloped

Estimated relative maturity versus frontier product prompt stacks:

- Architecture: 7.5/10
- Prompt content: 5/10
- Behavioral completeness: 3.5/10
- Overall: 4.5-5/10

## What Stimulir Already Does Well

### 1. Modular prompt assembly is real, not ad hoc

Evidence:

- `backend/app/services/prompt_assembly.py:262`
- `backend/app/services/prompt_assembly.py:489`
- `backend/app/services/prompt_assembly.py:562`

Strength:

- Stimulir already separates prompt composition into reusable blocks.
- It supports unified, planner, and response prompt paths.
- It uses domain overlays and optional blocks with fallback behavior.

Why this matters:

- This is better than many app stacks that rely on one giant system prompt string.
- It means Stimulir can improve quickly without rebuilding the whole prompting layer.

### 2. Domain-aware routing is a genuine advantage

Evidence:

- `backend/app/services/persona_router.py:18`
- `backend/app/services/persona_router.py:131`
- `backend/app/api/v1/finance_chat.py:2582`

Strength:

- Finance, engineering, and growth are treated as distinct operating contexts.
- Persona routing is deterministic and tied to intent and operation type.
- Prompt variables carry domain-specific expectations.

Why this matters:

- Stimulir can feel more domain-native than generic assistants if the rest of the behavior stack catches up.

### 3. Calibration exists and is better than a static tone prompt

Evidence:

- `backend/app/services/prompt_calibration.py:152`
- `backend/prompts/stimulir_user_calibration.yaml:19`

Strength:

- The system can tune to company, industry, operator role, objective, urgency, risk tolerance, and decision style.

Why this matters:

- This creates the foundation for adaptive behavior, not just branded prose.

### 4. Tool and ext-app rules are product-aware

Evidence:

- `backend/prompts/stimulir_tool_policy.yaml:10`
- `backend/prompts/stimulir_capability_guide.yaml:54`
- `backend/prompts/stimulir_output_router.yaml:9`

Strength:

- The model is explicitly told about capability types, confirmation flow, ext-app cards, and action triggering.

Why this matters:

- This is the right direction for a workflow product where the assistant must do work, not just talk.

## The Biggest Gaps

## 1. Continuity doctrine is the largest weakness

Severity: critical

Observed problem:

- The product has continuity logic in code, but the prompt layer does not strongly encode continuity behavior.
- The assistant often responds as if each turn is mostly isolated, even when the thread clearly contains unfinished workflows.

Evidence:

- `backend/prompts/stimulir_clarification_gate.yaml:11`
- `backend/prompts/stimulir_capability_guide.yaml:77`
- `backend/app/api/v1/finance_chat.py:1949`

Why the gap exists:

- Chat history is flattened into one long string in `backend/app/api/v1/finance_chat.py:1949`, which loses some interaction structure.
- Prompt blocks say how to answer and how to trigger tools, but they do not deeply specify how to recognize unfinished work, prior commitments, interrupted flows, or expected follow-through.
- In the reviewed Anthropic/OpenAI prompt sets, continuity is not incidental. It is spelled out with trigger patterns, fallback rules, and explicit policies for previous context.

Current effect on product quality:

- The assistant can sound competent while still failing to behave like a stateful operator.
- It can answer about a pending integration instead of resuming the flow.
- It can describe status instead of preserving action momentum.

Recommendation:

- Add a dedicated continuity block to prompt assembly.
- Treat unfinished workflows, prior tool actions, pending confirmations, pending OAuth, and recently surfaced ext-apps as first-class behavioral signals.
- Add explicit rules for when to resume, when to reconcile, when to restate current state, and when to keep the user inside the workflow instead of drifting back to plain prose.

## 2. Prompt behavior is too principle-based and not operational enough

Severity: critical

Observed problem:

- Stimulir prompts have good values and style guidance, but too few edge-case instructions.

Evidence:

- `backend/prompts/stimulir_persona_core.yaml:12`
- `backend/prompts/stimulir_response_contract.yaml:23`
- `backend/prompts/stimulir_tool_policy.yaml:68`

Why the gap exists:

- The current blocks read like a smart brand/editorial spec.
- The Anthropic/OpenAI prompt families read more like operational manuals.
- Their prompts contain many more explicit if/then patterns for ambiguity, memory, tool choice, escalation, recovery, user references, and interface-specific behavior.

Current effect on product quality:

- Stimulir often produces a reasonable answer, but not the best product behavior.
- It lacks enough micro-policies for tricky transitions, especially where workflow state and user intent interact.

Recommendation:

- Expand prompt policy from principle language to trigger-pattern language.
- Add scenario-specific rules for:
  - user references to prior unfinished work
  - repeated action requests in the same thread
  - contradictory product state
  - pending ext-apps and cards
  - action requested but partial backend truth
  - when to answer versus when to resume a workflow

## 3. Personality engineering is distinctive but shallow

Severity: high

Observed problem:

- The voice is sharp and branded, but still mostly one-dimensional.

Evidence:

- `backend/prompts/stimulir_persona_core.yaml:10`
- `backend/app/services/persona_router.py:18`

Why the gap exists:

- The core persona gives one strong house voice.
- Persona router changes domain posture, but not enough interaction texture.
- The reviewed Anthropic/OpenAI sets use much richer behavior control: friendliness level, directness, user sophistication matching, mode-specific demeanor, and task-sensitive stance.

Current effect on product quality:

- Responses can feel sharp but not deeply adaptive.
- The assistant sounds branded, but not yet like a mature operator companion that changes mode fluidly.

Recommendation:

- Split personality into distinct layers:
  - brand identity
  - interaction mode
  - user sophistication adaptation
  - workflow tension state (normal, blocked, waiting, critical, celebratory)
- Keep persona routing, but make it govern behavior more concretely rather than just tone labels.

## 4. Surface-specific prompting is underdeveloped

Severity: high

Observed problem:

- The same general prompt stack is carrying chat, tool actions, ext-app flows, setup, and artifact generation.

Evidence:

- `backend/prompts/stimulir_output_router.yaml:9`
- `backend/prompts/stimulir_response_contract.yaml:15`
- `backend/app/services/prompt_assembly.py:489`
- `backend/app/services/prompt_assembly.py:562`

Why the gap exists:

- There is planner vs response separation, which is good.
- But there is not yet a strong surface contract for each user experience lane.

Current effect on product quality:

- Chat can over-explain where action-driving language is needed.
- Workflow turns can drift into generic assistant prose.
- Setup and ext-app flows do not yet have enough dedicated behavioral rules.

Recommendation:

- Add explicit surface contracts for:
  - chat mode
  - govern mode
  - ext-app/action mode
  - setup/onboarding mode
  - artifact/report mode
- Each mode should define its own priorities, verbosity, when to ask, and what success looks like.

## 5. Action completion doctrine is not strict enough

Severity: high

Observed problem:

- Stimulir says to act when asked, but does not fully encode action completion as a closed-loop obligation.

Evidence:

- `backend/prompts/stimulir_tool_policy.yaml:77`
- `backend/prompts/stimulir_capability_guide.yaml:45`

Why the gap exists:

- Current prompt policy focuses on triggering the action card or tool.
- It does not fully specify a doctrine of execute -> verify -> reconcile -> report.

Current effect on product quality:

- The assistant can trigger the right workflow but still fail to own the full task outcome.
- This is especially damaging for integrations, approvals, and other stateful operations.

Recommendation:

- Add an action-completion block that encodes:
  - action request means advance the workflow immediately
  - do not declare success from intermediate steps
  - verify backend truth before claiming completion
  - if surfaces disagree, acknowledge mismatch and reconcile
  - if workflow is incomplete, keep the user in the active flow

## 6. Conversation representation is weaker than frontier systems

Severity: medium-high

Observed problem:

- Stimulir often flattens thread history into a single text prompt instead of preserving richer turn structure.

Evidence:

- `backend/app/api/v1/finance_chat.py:1949`
- `backend/app/services/workspace_tool_runtime_orchestrator.py:748`

Why the gap exists:

- The current client/runtime constraints favor system prompt + flattened user prompt patterns.
- The reviewed Anthropic/OpenAI systems are much more explicit about full message arrays, state carry-forward, and tool-result handling.

Current effect on product quality:

- Loss of structured conversational semantics.
- Reduced fidelity for continuity, references, and unresolved commitments.

Recommendation:

- Preserve as much structured turn metadata as possible.
- Even if the model endpoint remains constrained, build a better internal representation of:
  - unresolved actions
  - pending cards
  - active entities
  - prior commitments
  - last assistant action

## 7. Clarification policy is good, but still not sharp enough for workflow products

Severity: medium

Observed problem:

- The clarification gate is sensible but generic.

Evidence:

- `backend/prompts/stimulir_clarification_gate.yaml:11`

Why the gap exists:

- It tells the model when to ask and when not to ask.
- It does not deeply address workflow-specific ambiguity, prior action carry-forward, or action confirmation semantics beyond a high-level rule.

Current effect on product quality:

- The assistant may still ask or narrate at the wrong time in action-heavy flows.

Recommendation:

- Add workflow-specific clarification rules such as:
  - if the user references "that one" and only one active workflow exists, continue it
  - if the user repeats or confirms the same action, do not restate the plan; execute
  - if ambiguity is low and workflow state is active, prefer action continuation over clarification

## Gap Summary by Category

| Category | Current state | Relative gap | Priority |
|---|---|---:|---:|
| Prompt manager and storage | Strong | Low | Medium |
| Prompt assembly architecture | Strong | Low | Medium |
| Context calibration | Good | Medium | High |
| Continuity / memory behavior | Weak | Very high | Critical |
| Tool/action doctrine | Moderate | High | Critical |
| Personality engineering | Moderate | High | High |
| Surface-specific prompting | Weak | High | High |
| Edge-case recovery rules | Weak | Very high | Critical |

## The Most Important Difference vs Anthropic/OpenAI

The main gap is not that Stimulir lacks prompt components.

The main gap is that Anthropic/OpenAI prompts encode product behavior at a much finer resolution.

They are more explicit about:

- continuity triggers
- prior context recovery
- user assumption handling
- when to act versus ask
- tool and memory policies
- mode switching
- workflow interruptions
- response shape by interface and task type

Stimulir has a good prompt skeleton, but not yet a full behavior operating system.

## Recommended Priority Order

### Phase 1: Close the behavior gap

1. Add continuity doctrine block
2. Add action completion doctrine block
3. Add state inconsistency and recovery block
4. Add workflow-specific clarification rules

### Phase 2: Close the interaction gap

5. Add surface-mode contracts
6. Deepen ext-app-specific prompt behavior
7. Add more explicit follow-through rules for pending workflows

### Phase 3: Close the personality gap

8. Refactor persona into layered behavior controls
9. Add adaptation for user sophistication and urgency
10. Add tension-state behavior guidance

## Concrete Next Deliverables

Recommended next docs/prompts to create or refactor:

1. `stimulir_continuity_doctrine.yaml`
2. `stimulir_action_completion_doctrine.yaml`
3. `stimulir_surface_chat_mode.yaml`
4. `stimulir_surface_ext_app_mode.yaml`
5. `stimulir_state_reconciliation_policy.yaml`
6. `stimulir_personality_layers.yaml`

## Final Call

Stimulir does not need a new prompt architecture.

It needs:

- far more explicit behavioral policy
- stronger continuity doctrine
- closed-loop action rules
- richer surface-specific prompting
- personality engineering that governs behavior, not just tone

That is the real distance between Stimulir and the Anthropic/OpenAI standard reviewed here.
