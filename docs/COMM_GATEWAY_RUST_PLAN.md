# Communication Gateway: Rust-Based Design Plan

> **Repo Name:** TBD - See [Naming Options](#naming-options) below

## Executive Summary

Build a high-performance communication gateway (**name TBD**) in **Rust** for Stimulir, exposing a **Python SDK** for integration. The gateway handles multi-channel message routing, durable sessions, and scheduled tasks.

**Design Philosophy:** Learn from Openclaw's monolithic daemon, but:
- Use Rust for performance (10-100x throughput over Python)
- Keep scope focused on Stimulir's needs (notifications + sync)
- Build Python SDK for easy stimulir-console integration
- Use Choreo for orchestration (via HTTP, not embedded)

## Naming Options

Inspired by Choreo (dance/orchestration theme), here are names with a communication/messaging theme:

### Short & Punchy (2 syllables or less)

| Name | Pronunciation | Meaning |
|------|---------------|---------|
| **Yapper** | yap-per | Talkative, communicates |
| **Purl** | purl | Like a stream of messages |
| **Clack** | klak | Sharp, quick communication |
| **Ping** | ping | Network "I'm here" signal |
| **Hail** | hail | Call out to someone |
| **Shout** | shout | Broadcast a message |
| **Beacon** | bee-kon | Signal, communicate |
| **Chime** | chyme | Notification sound |
| **Knock** | nok | Get someone's attention |

### Flow & Movement

| Name | Meaning |
|------|---------|
| **Drift** | Messages flowing smoothly |
| **Glide** | Smooth message delivery |
| **Surge** | Bursts of communication |
| **Gush** | Flood of messages |
| **Torrent** | High-volume stream |
| **Stream** | Continuous flow |
| **Current** | Communication flow |
| **Wisp** | Light, quick message |

### Message & Communication

| Name | Meaning |
|------|---------|
| **Vox** | Latin for "voice" |
| **Echo** | Reflect messages back |
| **Signal** | Send a signal |
| **Herald** | Messenger, announcer |
| **Courier** | Delivers messages |
| **Dispatch** | Send out messages |
| **Transmit** | Send across |
| **Post** | Mail/postal theme |

### Connection & Linking

| Name | Meaning |
|------|---------|
| **Link** | Connection |
| **Bridge** | Connects two sides |
| **Tether** | Connection line |
| **Wired** | Connected |
| **Bond** | Link between |
| **Chain** | Thread of messages |

### Orchestration-adjacent (dance theme)

| Name | Meaning |
|------|---------|
| **Cadence** | Rhythm, tempo |
| **Tempo** | Timing of messages |
| **Motif** | Recurring theme |
| **Refrain** | Repeated message |
| **Chorus** | Multiple voices |
| **Ballad** | Story/message |
| **Sonnet** | Structured message |

### Abstract & Creative

| Name | Notes |
|------|-------|
| **Mesaage** | Play on "message" + mesa |
| **Relay** | Pass along messages |
| **Emissary** | Messenger sent on mission |
| **Summons** | Call to attention |
| **Nudge** | Gentle notification |
| **Buzz** | Notification vibe |
| **Pulse** | Heartbeat of comms |
| **Thread** | Conversation thread |
| **Reach** | Get in touch |

### Finalists

| Rank | Name | Rationale |
|------|------|-----------|
| 1 | **Yapper** | Short, fun, memorable, matches "Choreo" energy |
| 2 | **Purl** | Smooth, Rust connection (purl == continue), peaceful |
| 3 | **Echo** | Classic, clear meaning |
| 4 | **Beacon** | Professional, clear purpose |
| 5 | **Drift** | Smooth, modern feel |

> **Recommendation:** **Yapper** - it's short, fun, memorable, and like Choreo, it has personality.

## Architecture Overview

```
┌─────────────────────┐     ┌─────────────────────┐     ┌─────────────────────┐
│   stimulir-console  │────▶│     [NAME]-rs       │────▶│   External APIs     │
│   (FastAPI + UI)    │ SDK │    (Rust + Axum)    │     │   (SendGrid, Twilio,│
│                     │     │                     │     │    Slack, etc.)     │
└─────────────────────┘     └─────────────────────┘     └─────────────────────┘
                                    │
                                    ▼ HTTP/gRPC
                             ┌──────────────────┐
                             │     Choreo       │
                             │  (Orchestration) │
                             └──────────────────┘
```

## Why Rust?

| Metric | Python | Rust | Impact |
|--------|--------|------|--------|
| **Throughput** | ~1K msg/sec | ~50-100K msg/sec | Handles burst traffic |
| **Latency p99** | 50-100ms | <5ms | Better UX |
| **Memory** | 100-500MB | 10-50MB | Cheaper hosting |
| **Cold Start** | 100-500ms | <10ms | Faster scaling |

**Sources:**
- [TechEmpower Benchmarks - Rust frameworks](https://www.techempower.com/benchmarks/)
- [Actix-web vs Python async benchmarks](https://github.com/actix/actix-web)
- [PyO3 performance characteristics](https://pyo3.rs/v0.22/)

## Core Components

### Gateway Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    [NAME]-rs (Rust)                       │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────────────────────────────────────────────┐    │
│  │                    API Layer (Axum)                  │    │
│  │  POST /api/v1/messages/send                          │    │
│  │  POST /api/v1/messages/send-bulk                     │    │
│  │  GET  /api/v1/messages/{id}                          │    │
│  │  POST /api/v1/sessions                               │    │
│  │  POST /api/v1/scheduler                              │    │
│  └─────────────────────────────────────────────────────┘    │
│                            │                                 │
│  ┌─────────────────────────▼────────────────────────────┐  │
│  │              Gateway Core                              │  │
│  │  ┌────────────┐ ┌────────────┐ ┌──────────────────┐  │  │
│  │  │ Rate       │ │ Circuit    │ │ Message          │  │  │
│  │  │ Limiter    │ │ Breaker    │ │ Queue (Redis)    │  │  │
│  │  └────────────┘ └────────────┘ └──────────────────┘  │  │
│  └───────────────────────────────────────────────────────┘  │
│                            │                                 │
│  ┌─────────────────────────▼────────────────────────────┐  │
│  │              Channel Adapters                          │  │
│  │  ┌─────────┐ ┌──────────┐ ┌─────────┐ ┌───────────┐  │  │
│  │  │ Email   │ │ WhatsApp │ │  Slack  │ │  Webhook  │  │  │
│  │  │ (HTTP)  │ │  (HTTP)  │ │ (HTTP)  │ │  (Out)    │  │  │
│  │  └─────────┘ └──────────┘ └─────────┘ └───────────┘  │  │
│  └───────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

### Technology Stack

| Component | Technology | Rationale |
|-----------|------------|-----------|
| **Web Framework** | Axum | Modern, async, easy PyO3 integration |
| **Runtime** | Tokio | De facto standard for Rust async |
| **Database** | PostgreSQL + SQLx | Async SQL, type-safe queries |
| **Cache/Queue** | Redis + tokio-redis | Fast session storage, message queue |
| **ORM** | SeaORM or SQLx | Type-safe, async |
| **PyO3** | Python bindings | Expose Rust functions to Python SDK |
| **Serialization** | Serde (JSON) | Fast, standard Rust serialization |

## Data Models

### Message

```rust
// src/models/message.rs
use sqlx::prelude::*;
use chrono::DateTime;
use uuid::Uuid;

#[derive(Debug, Clone, sqlx::FromRow)]
pub struct Message {
    pub id: Uuid,
    pub channel: String,           // email, whatsapp, slack, sms
    pub template: String,
    pub recipient: String,
    pub subject: Option<String>,
    pub body: String,
    pub data: Option<serde_json::Value>,
    pub status: MessageStatus,
    pub error_message: Option<String>,
    pub sent_at: Option<DateTime<Utc>>,
    pub delivered_at: Option<DateTime<Utc>>,
    pub created_at: DateTime<Utc>,
    pub created_by: Option<String>,
    pub idempotency_key: Option<String>,
}

#[derive(Debug, Clone, sqlx::Type)]
#[sqlx(type_name = "message_status")]
pub enum MessageStatus {
    Pending,
    Sent,
    Delivered,
    Failed,
    Read,
}
```

### Communication Session

```rust
// src/models/session.rs
#[derive(Debug, Clone, sqlx::FromRow)]
pub struct CommunicationSession {
    pub id: Uuid,
    pub user_id: String,
    pub channel: String,
    pub status: SessionStatus,
    pub context: Option<serde_json::Value>,
    pub message_count: i32,
    pub created_at: DateTime<Utc>,
    pub closed_at: Option<DateTime<Utc>>,
}

pub enum SessionStatus {
    Active,
    Closed,
}
```

### Scheduled Task

```rust
// src/models/scheduled_task.rs
#[derive(Debug, Clone, sqlx::FromRow)]
pub struct ScheduledTask {
    pub id: Uuid,
    pub name: String,
    pub cron_expression: String,
    pub payload: Option<serde_json::Value>,
    pub channel: Option<String>,
    pub last_run_at: Option<DateTime<Utc>>,
    pub next_run_at: Option<DateTime<Utc>>,
    pub status: ScheduledTaskStatus,
    pub created_at: DateTime<Utc>,
}

pub enum ScheduledTaskStatus {
    Active,
    Paused,
    Failed,
}
```

## Channel Adapters

### Email Adapter

```rust
// src/channels/email.rs
use reqwest::{Client, header::HeaderMap};
use serde::Deserialize;

pub struct EmailAdapter {
    client: Client,
    api_key: String,
    base_url: String,
}

impl EmailAdapter {
    pub async fn send(
        &self,
        to: &str,
        subject: &str,
        body: &str,
        template_data: Option<&serde_json::Value>,
    ) -> Result<String, ChannelError> {
        let payload = EmailPayload {
            to: to.to_string(),
            subject: subject.to_string(),
            html_body: body.to_string(),
            custom_args: template_data.map(|d| d.to_string()),
        };

        let response = self.client
            .post(&format!("{}/v3/messages/send", self.base_url))
            .header("Authorization", format!("Bearer {}", self.api_key))
            .json(&payload)
            .send()
            .await?;

        let response_text = response.text().await?;
        // Parse response, extract message_id
        Ok(message_id)
    }
}
```

### WhatsApp Adapter

```rust
// src/channels/whatsapp.rs
pub struct WhatsAppAdapter {
    client: Client,
    account_sid: String,
    auth_token: String,
    from_number: String,
}

impl WhatsAppAdapter {
    pub async fn send_template_message(
        &self,
        to: &str,
        template_name: &str,
        language: &str,
        components: &[TemplateComponent],
    ) -> Result<String, ChannelError> {
        let url = format!(
            "https://api.twilio.com/2010-04-01/Accounts/{}/Messages.json",
            self.account_sid
        );

        let body = [
            ("To", format!("whatsapp:{}", to)),
            ("From", format!("whatsapp:{}", self.from_number)),
            ("MessagingServiceSid", self.messaging_service_sid.clone()),
        ];

        // Send via Twilio API
        Ok(message_id)
    }
}
```

## API Layer (Axum)

```rust
// src/api/mod.rs
use axum::{
    routing::{post, get},
    Router,
    extract::{Json, Path, State},
};
use crate::services::{MessageService, SessionService, SchedulerService};

pub fn routes() -> Router<AppState> {
    Router::new()
        // Messages
        .route("/api/v1/messages/send", post(send_message))
        .route("/api/v1/messages/send-bulk", post(send_bulk))
        .route("/api/v1/messages/:id", get(get_message))
        .route("/api/v1/messages", get(list_messages))
        // Sessions
        .route("/api/v1/sessions", post(create_session))
        .route("/api/v1/sessions/:id", get(get_session))
        .route("/api/v1/sessions/:id/history", get(get_session_history))
        .route("/api/v1/sessions/:id/close", post(close_session))
        // Scheduler
        .route("/api/v1/scheduler", post(schedule_task))
        .route("/api/v1/scheduler", get(list_scheduled_tasks))
        .route("/api/v1/scheduler/:id", delete(unschedule_task))
        // Templates
        .route("/api/v1/templates", get(list_templates))
        // Channels
        .route("/api/v1/channels", get(list_channels))
        .route("/api/v1/channels/:id/status", get(channel_status))
}

async fn send_message(
    State(state): State<AppState>,
    Json(req): Json<SendMessageRequest>,
) -> Result<Json<SendMessageResponse>, AppError> {
    let message = state.message_service.send(req).await?;
    Ok(Json(message))
}
```

## PyO3 SDK Integration

```rust
// src/py_interface.rs
use pyo3::prelude::*;
use crate::models::*;

#[pyfunction]
#[pyo3(name = "send_message")]
async fn py_send_message(
    ctx: &PyAny,
    channel: &str,
    to: &str,
    template: &str,
    data: Option<PyObject>,
) -> PyResult<String> {
    // Convert Python data to Rust serde_json::Value
    let data_value = if let Some(py_data) = data {
        let json_str = py_data.call_method0(ctx, "json")?.extract::<String>()?;
        serde_json::from_str(&json_str)?
    } else {
        serde_json::json!({})
    };

    // Call Rust service
    let message_id = MessageService::send(...).await;
    Ok(message_id.to_string())
}

#[pymodule]
fn [NAME]_rs(py: Python, m: &PyModule) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(py_send_message, m)?)?;
    m.add_function(wrap_pyfunction!(py_send_bulk, m)?)?;
    m.add_function(wrap_pyfunction!(py_schedule, m)?)?;
    m.add_function(wrap_pyfunction!(py_get_session, m)?)?;
    Ok(())
}
```

## Python SDK

```python
# commsdk-py/src/comm_sdk/__init__.py
import asyncio
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import httpx

@dataclass
class SendResult:
    message_id: str
    status: str
    channel: str
    sent_at: str

class CommunicationClient:
    """Python SDK for [NAME]-rs (Rust backend)."""

    def __init__(
        self,
        base_url: str = "http://localhost:8081",
        api_key: str = None,
        use_rust: bool = True,  # Use PyO3 bindings if available
    ):
        self.base_url = base_url
        self.api_key = api_key
        self.use_rust = use_rust and self._check_rust_available()
        self._client = httpx.AsyncClient(timeout=30.0)

        # Try to import Rust bindings
        if self.use_rust:
            try:
                from comm_gateway import send_message, send_bulk
                self._rust_send = send_message
                self._rust_send_bulk = send_bulk
            except ImportError:
                self.use_rust = False

    def _check_rust_available(self) -> bool:
        try:
            from [NAME]_rs import send_message
            return True
        except ImportError:
            return False

    async def send(
        self,
        channel: str,
        to: str,
        template: str,
        data: Dict[str, Any],
        priority: str = "normal"
    ) -> SendResult:
        """Send single message (uses Rust if available)."""
        if self.use_rust:
            # Runs in Rust, returns immediately
            loop = asyncio.get_event_loop()
            message_id = await loop.run_in_executor(
                None,
                lambda: self._rust_send(
                    channel=channel,
                    to=to,
                    template=template,
                    data=data
                )
            )
            return SendResult(
                message_id=message_id,
                status="sent",
                channel=channel,
                sent_at="now"
            )

        # Fallback to HTTP
        response = await self._client.post(
            f"{self.base_url}/api/v1/messages/send",
            headers={"X-API-Key": self.api_key} if self.api_key else {},
            json={
                "channel": channel,
                "to": to,
                "template": template,
                "data": data,
                "priority": priority
            }
        )
        response.raise_for_status()
        return SendResult(**response.json())

    async def send_bulk(
        self,
        channel: str,
        recipients: List[str],
        template: str,
        data: Dict[str, Any]
    ) -> List[SendResult]:
        """Send bulk messages."""
        if self.use_rust:
            loop = asyncio.get_event_loop()
            message_ids = await loop.run_in_executor(
                None,
                lambda: self._rust_send_bulk(
                    channel=channel,
                    recipients=recipients,
                    template=template,
                    data=data
                )
            )
            return [SendResult(id, "sent", channel, "now") for id in message_ids]

        # Fallback to HTTP
        response = await self._client.post(
            f"{self.base_url}/api/v1/messages/send-bulk",
            json={
                "channel": channel,
                "recipients": recipients,
                "template": template,
                "data": data
            }
        )
        response.raise_for_status()
        return [SendResult(**r) for r in response.json()]

    async def schedule(
        self,
        cron_expression: str,
        task_name: str,
        payload: Dict[str, Any]
    ) -> str:
        """Schedule recurring task."""
        response = await self._client.post(
            f"{self.base_url}/api/v1/scheduler",
            json={
                "cron": cron_expression,
                "task_name": task_name,
                "payload": payload
            }
        )
        response.raise_for_status()
        return response.json()["task_id"]

    async def close(self):
        await self._client.aclose()
```

## Template System (Rust + Jinja2)

```rust
// src/templates/engine.rs
use tera::{Tera, Context};
use serde::Serialize;

pub struct TemplateEngine {
    tera: Tera,
}

impl TemplateEngine {
    pub fn new() -> Self {
        let tera = Tera::new("templates/**/*").expect("Failed to load templates");
        Self { tera }
    }

    pub fn render<S: Serialize>(
        &self,
        template_path: &str,
        channel: &str,
        data: &S,
    ) -> Result<RenderedTemplate, TemplateError> {
        // Try channel-specific template first: email/task_verified.html
        // Fall back to base template: task_verified.html
        let template = format!("{}/{}", channel, template_path);
        let context = Context::from_serialize(data).unwrap();

        match self.tera.render(&template, &context) {
            Ok(body) => Ok(RenderedTemplate { body }),
            Err(_) => {
                // Fallback to base template
                self.tera.render(template_path, &context)
                    .map(|body| RenderedTemplate { body })
            }
        }
    }
}
```

## Gateway Features

### Rate Limiting

```rust
// src/middleware/rate_limit.rs
use std::sync::Arc;
use tokio::sync::RwLock;
use redis::AsyncCommands;
use crate::config::RateLimitConfig;

pub struct RateLimiter {
    redis: Arc<RedisConnection>,
    config: RateLimitConfig,
}

impl RateLimiter {
    pub async fn check_rate_limit(
        &self,
        user_id: &str,
        channel: &str,
    ) -> Result<(), RateLimitError> {
        let minute_key = format!("rate:{}:{}:minute", user_id, channel);
        let hour_key = format!("rate:{}:{}:hour", user_id, channel);

        let minute_count: i32 = self.redis.incr(&minute_key, 1).await?;
        let hour_count: i32 = self.redis.incr(&hour_key, 1).await?;

        // Set expiry
        self.redis.expire(&minute_key, 60).await?;
        self.redis.expire(&hour_key, 3600).await?;

        if minute_count > self.config.per_minute {
            return Err(RateLimitError::MinuteExceeded(minute_count));
        }
        if hour_count > self.config.per_hour {
            return Err(RateLimitError::HourExceeded(hour_count));
        }

        Ok(())
    }
}
```

### Circuit Breaker

```rust
// src/middleware/circuit_breaker.rs
use std::time::Duration;
use tokio::sync::Mutex;
use std::collections::HashMap;

pub struct CircuitBreaker {
    states: HashMap<String, CircuitState>,
    failure_threshold: u32,
    timeout: Duration,
}

enum CircuitState {
    Closed,
    Open(Duration),  // Open until this time
    HalfOpen,
}

impl CircuitBreaker {
    pub async fn call<F, T, E>(
        &self,
        channel: &str,
        operation: F,
    ) -> Result<T, E>
    where
        F: Future<Output = Result<T, E>>,
    {
        match self.states.get(channel) {
            Some(CircuitState::Open(open_until)) => {
                if Duration::now() < *open_until {
                    return Err(CircuitOpen.into());
                }
                // Transition to half-open
                self.states.insert(channel.to_string(), CircuitState::HalfOpen);
            }
            _ => {}
        }

        let result = operation().await;

        match result {
            Ok(_) => {
                self.states.insert(channel.to_string(), CircuitState::Closed);
                Ok(result?)
            }
            Err(_) => {
                self.record_failure(channel);
                Err(result?)
            }
        }
    }
}
```

## Directory Structure

```
[NAME]-rs/
├── Cargo.toml
├── src/
│   ├── main.rs                    # Entry point
│   ├── api/
│   │   ├── mod.rs
│   │   ├── messages.rs
│   │   ├── sessions.rs
│   │   ├── scheduler.rs
│   │   └── templates.rs
│   ├── channels/
│   │   ├── mod.rs
│   │   ├── base.rs
│   │   ├── email.rs
│   │   ├── whatsapp.rs
│   │   ├── slack.rs
│   │   └── webhook.rs
│   ├── middleware/
│   │   ├── mod.rs
│   │   ├── rate_limit.rs
│   │   ├── circuit_breaker.rs
│   │   └── auth.rs
│   ├── models/
│   │   ├── mod.rs
│   │   ├── message.rs
│   │   ├── session.rs
│   │   └── scheduled_task.rs
│   ├── services/
│   │   ├── mod.rs
│   │   ├── message_service.rs
│   │   ├── session_service.rs
│   │   └── scheduler_service.rs
│   ├── templates/
│   │   ├── engine.rs
│   │   └── templates/
│   │       ├── email/
│   │       │   └── task_verified.html.j2
│   │       └── whatsapp/
│   │           └── task_verified.txt.j2
│   ├── py_interface.rs           # PyO3 bindings
│   ├── config.rs
│   └── lib.rs                    # Library exports
├── templates/
├── tests/
├── Dockerfile
└── docker-compose.yml

comm-sdk-py/
├── pyproject.toml
├── src/
│   └── comm_sdk/
│       ├── __init__.py
│       └── client.py
└── tests/
```

## Choreo Integration

The gateway communicates with Choreo via HTTP events (not embedded):

```rust
// src/services/choreo.rs
pub struct ChoreoClient {
    client: reqwest::Client,
    server_url: String,
}

impl ChoreoClient {
    pub async fn emit_event(
        &self,
        event_type: &str,
        payload: serde_json::Value,
    ) -> Result<(), ChoreoError> {
        self.client
            .post(&format!("{}/api/v1/events", self.server_url))
            .json(&serde_json::json!({
                "type": event_type,
                "payload": payload,
            }))
            .send()
            .await?;
        Ok(())
    }
}

// Events the gateway emits:
// - message.sent
// - message.delivered
// - message.failed
// - session.created
// - session.closed

// Events the gateway handles:
// - task.verified → send notification
// - context.requested → send context request
```

## Environment Variables

```bash
# Gateway (replace [NAME] with chosen name)
GATEWAY_HOST=0.0.0.0
GATEWAY_PORT=8081
DATABASE_URL=postgresql://user:pass@localhost/[NAME]
REDIS_URL=redis://localhost:6379
CHOREO_SERVER_URL=http://localhost:8080

# Channels
SENDGRID_API_KEY=...
TWILIO_ACCOUNT_SID=...
TWILIO_AUTH_TOKEN=...
SLACK_BOT_TOKEN=...

# Security
RATE_LIMIT_PER_MINUTE=60
RATE_LIMIT_PER_HOUR=1000
CIRCUIT_BREAKER_THRESHOLD=5
CIRCUIT_BREAKER_TIMEOUT=60

# PyO3
PYO3_CONFIG_FILE=python3-config
```

## Learnings from Openclaw

### Keep

1. **Template system with Jinja2** - Works well for multi-channel
2. **Redis for sessions** - Fast, durable
3. **Audit logging** - Essential for compliance
4. **Rate limiting** - Prevents abuse
5. **Circuit breaker** - Prevents cascade failures

### Improve

1. **Rust, not Python** - 10-100x throughput
2. **SQLx over raw SQL** - Type-safe queries
3. **Built-in channels, no plugins** - Simpler security
4. **Choreo for orchestration** - Built-in durability
5. **PyO3 for SDK** - Native Python integration

## Implementation Phases

### Phase 1: Foundation (Week 1)

- [ ] Set up Rust project with Axum + SQLx + Tokio
- [ ] Implement database models and migrations
- [ ] Build basic API endpoints (messages CRUD)
- [ ] Set up PostgreSQL and Redis connections
- [ ] Docker setup

### Phase 2: Channel Adapters (Week 2)

- [ ] Implement email adapter (SendGrid)
- [ ] Implement WhatsApp adapter (Twilio)
- [ ] Implement Slack adapter
- [ ] Add webhook outbound adapter
- [ ] Message status tracking

### Phase 3: Gateway Features (Week 3)

- [ ] Rate limiting middleware
- [ ] Circuit breaker
- [ ] Session management
- [ ] Template engine
- [ ] Audit logging

### Phase 4: Scheduler & Choreo (Week 4)

- [ ] Cron scheduler
- [ ] Choreo HTTP client
- [ ] Event emission
- [ ] Health check endpoints

### Phase 5: Python SDK (Week 5)

- [ ] PyO3 bindings
- [ ] Python SDK wrapper
- [ ] HTTP fallback for non-Rust SDK
- [ ] Performance testing
- [ ] Documentation

## Success Metrics

| Metric | Target |
|--------|--------|
| Throughput | 50,000+ messages/second |
| Latency p99 | <10ms |
| Memory usage | <50MB |
| Delivery rate | 99.9% |
| Cold start | <50ms |

## References

- [Axum web framework](https://github.com/tokio-rs/axum)
- [Tokio async runtime](https://tokio.rs/)
- [SQLx async SQL](https://github.com/launchbadge/sqlx)
- [PyO3 Python bindings](https://pyo3.rs/)
- [Tera template engine](https://keats.github.io/tera/)
- [TechEmpower Rust benchmarks](https://www.techempower.com/benchmarks/)