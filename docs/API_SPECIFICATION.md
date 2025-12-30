# Stimulir Console: API Specification

## Base URL

```
Development: http://localhost:8000
Production: https://api.stimulir.com
```

## Authentication

All endpoints require authentication via JWT Bearer token.

```http
Authorization: Bearer <token>
```

## Response Format

### Success Response
```json
{
  "success": true,
  "data": { ... },
  "meta": {
    "timestamp": "2024-01-15T10:30:00Z",
    "request_id": "uuid"
  }
}
```

### Error Response
```json
{
  "success": false,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error message",
    "details": { ... }
  },
  "meta": {
    "timestamp": "2024-01-15T10:30:00Z",
    "request_id": "uuid"
  }
}
```

## Endpoints

### Tasks

#### List Tasks
```http
GET /api/v1/tasks
```

**Query Parameters:**
- `status` (string, optional): Filter by status (`pending`, `approved`, `rejected`, `needs_context`)
- `type` (string, optional): Filter by task type (`invoice`, `expense`, `reconciliation`)
- `confidence_min` (number, optional): Minimum confidence score (0-100)
- `page` (number, optional): Page number (default: 1)
- `per_page` (number, optional): Items per page (default: 20)
- `sort` (string, optional): Sort field (`created_at`, `confidence`, `priority`)
- `order` (string, optional): Sort order (`asc`, `desc`)

**Response:**
```json
{
  "success": true,
  "data": {
    "tasks": [
      {
        "id": "uuid",
        "type": "invoice",
        "summary": "Invoice: Booking.com - £250.00",
        "status": "pending",
        "confidence": 92,
        "amount": 250.00,
        "currency": "GBP",
        "created_at": "2024-01-15T10:00:00Z",
        "related_context": [
          {
            "type": "email",
            "title": "Purchase confirmation",
            "snippet": "Your booking confirmation..."
          }
        ]
      }
    ],
    "pagination": {
      "page": 1,
      "per_page": 20,
      "total": 150,
      "total_pages": 8
    }
  }
}
```

#### Get Task Details
```http
GET /api/v1/tasks/{task_id}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "task": {
      "id": "uuid",
      "type": "invoice",
      "summary": "Invoice: Booking.com - £250.00",
      "status": "pending",
      "confidence": 92,
      "extracted_data": {
        "vendor": "Booking.com",
        "amount": 250.00,
        "currency": "GBP",
        "date": "2024-01-15",
        "invoice_number": "BK-12345",
        "category": "Travel"
      },
      "browser_session_id": "uuid",
      "created_at": "2024-01-15T10:00:00Z",
      "related_context": [ ... ],
      "verification_history": [ ... ]
    }
  }
}
```

#### Verify Task
```http
POST /api/v1/tasks/{task_id}/verify
```

**Request Body:**
```json
{
  "decision": "approve",  // or "reject", "needs_context"
  "corrections": {
    "amount": 250.00,
    "category": "Travel"
  },
  "notes": "Verified against email confirmation"
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "task": {
      "id": "uuid",
      "status": "approved",
      "verified_at": "2024-01-15T10:30:00Z",
      "verified_by": "user_uuid"
    }
  }
}
```

#### Request Context
```http
POST /api/v1/tasks/{task_id}/request-context
```

**Request Body:**
```json
{
  "context_type": "email",  // or "calendar", "slack", "manual"
  "question": "What was the purpose of this purchase?",
  "suggested_context": {
    "emails": ["email_id_1", "email_id_2"]
  }
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "context_request": {
      "id": "uuid",
      "task_id": "uuid",
      "status": "pending",
      "created_at": "2024-01-15T10:30:00Z"
    }
  }
}
```

### Browser Sessions

#### List Sessions
```http
GET /api/v1/sessions
```

**Query Parameters:**
- `task_id` (string, optional): Filter by task ID
- `user_id` (string, optional): Filter by user ID
- `page` (number, optional): Page number
- `per_page` (number, optional): Items per page

**Response:**
```json
{
  "success": true,
  "data": {
    "sessions": [
      {
        "id": "uuid",
        "task_id": "uuid",
        "user_id": "uuid",
        "started_at": "2024-01-15T10:00:00Z",
        "completed_at": "2024-01-15T10:05:00Z",
        "duration_seconds": 300,
        "action_count": 15,
        "screenshot_count": 8
      }
    ],
    "pagination": { ... }
  }
}
```

#### Get Session Details
```http
GET /api/v1/sessions/{session_id}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "session": {
      "id": "uuid",
      "task_id": "uuid",
      "started_at": "2024-01-15T10:00:00Z",
      "completed_at": "2024-01-15T10:05:00Z",
      "actions": [
        {
          "id": "uuid",
          "type": "navigate",
          "timestamp": "2024-01-15T10:00:12Z",
          "url": "https://booking.com",
          "screenshot_id": "uuid"
        },
        {
          "id": "uuid",
          "type": "click",
          "timestamp": "2024-01-15T10:00:45Z",
          "element_selector": "#my-bookings",
          "screenshot_id": "uuid"
        }
      ],
      "screenshots": [ ... ],
      "network_requests": [ ... ]
    }
  }
}
```

#### Get Replay Data
```http
GET /api/v1/sessions/{session_id}/replay
```

**Response:**
```json
{
  "success": true,
  "data": {
    "replay": {
      "session_id": "uuid",
      "timeline": {
        "start": "2024-01-15T10:00:00Z",
        "end": "2024-01-15T10:05:00Z",
        "keyframes": [
          {
            "timestamp": "2024-01-15T10:00:12Z",
            "action_id": "uuid",
            "screenshot_id": "uuid"
          }
        ]
      },
      "screenshots": [
        {
          "id": "uuid",
          "timestamp": "2024-01-15T10:00:12Z",
          "url": "https://cdn.stimulir.com/screenshots/uuid.png",
          "annotations": [
            {
              "type": "click",
              "x": 100,
              "y": 200,
              "element": "button#submit"
            }
          ]
        }
      ],
      "dom_snapshots": [ ... ]
    }
  }
}
```

### Context

#### Query Context
```http
GET /api/v1/context/query
```

**Query Parameters:**
- `tenant_id` (string, required): Tenant ID
- `query` (string, required): Natural language query
- `limit` (number, optional): Max results (default: 10)

**Response:**
```json
{
  "success": true,
  "data": {
    "results": [
      {
        "id": "uuid",
        "type": "email",
        "title": "Purchase confirmation",
        "snippet": "Your booking confirmation...",
        "relevance_score": 0.92,
        "timestamp": "2024-01-15T09:00:00Z"
      }
    ]
  }
}
```

#### Store Context
```http
POST /api/v1/context
```

**Request Body:**
```json
{
  "tenant_id": "uuid",
  "context": {
    "type": "manual",
    "content": "This purchase was for client meeting travel",
    "entities": [
      {
        "type": "vendor",
        "value": "Booking.com"
      },
      {
        "type": "purpose",
        "value": "client_meeting"
      }
    ],
    "related_task_id": "uuid"
  }
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "context_id": "uuid",
    "stored_at": "2024-01-15T10:30:00Z"
  }
}
```

#### List Context Requests
```http
GET /api/v1/context/requests
```

**Query Parameters:**
- `status` (string, optional): Filter by status
- `task_id` (string, optional): Filter by task ID

**Response:**
```json
{
  "success": true,
  "data": {
    "requests": [
      {
        "id": "uuid",
        "task_id": "uuid",
        "context_type": "email",
        "question": "What was the purpose of this purchase?",
        "status": "pending",
        "created_at": "2024-01-15T10:30:00Z"
      }
    ]
  }
}
```

#### Provide Context
```http
POST /api/v1/context/requests/{request_id}/provide
```

**Request Body:**
```json
{
  "context": {
    "type": "manual",
    "content": "This was for client meeting travel",
    "source": "user_input"
  }
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "request": {
      "id": "uuid",
      "status": "provided",
      "provided_at": "2024-01-15T10:35:00Z"
    }
  }
}
```

### HybrIE Integration

#### Infer Context
```http
POST /api/v1/hybrie/infer
```

**Request Body:**
```json
{
  "task_type": "invoice",
  "extracted_data": {
    "vendor": "Booking.com",
    "amount": 250.00,
    "date": "2024-01-15"
  },
  "tenant_id": "uuid"
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "inferred_context": {
      "confidence": 0.92,
      "suggestions": [
        {
          "type": "category",
          "value": "Travel",
          "confidence": 0.95
        },
        {
          "type": "purpose",
          "value": "client_meeting",
          "confidence": 0.78
        }
      ],
      "related_entities": [
        {
          "type": "vendor",
          "value": "Booking.com",
          "relationship": "frequent_vendor"
        }
      ]
    }
  }
}
```

#### Check HybrIE Status
```http
GET /api/v1/hybrie/status
```

**Response:**
```json
{
  "success": true,
  "data": {
    "status": "online",
    "endpoint": "localhost:9090",
    "models_loaded": ["qwen3", "qwen3-coder"],
    "uptime_seconds": 3600
  }
}
```

### HybrIE-Memory Integration

#### Query Knowledge Graph
```http
GET /api/v1/memory/query
```

**Query Parameters:**
- `tenant_id` (string, required): Tenant ID
- `query` (string, required): Graph query
- `format` (string, optional): Response format (`json`, `graph`)

**Response:**
```json
{
  "success": true,
  "data": {
    "nodes": [
      {
        "id": "vendor_booking",
        "label": "Booking.com",
        "type": "Vendor",
        "properties": {
          "frequency": 15,
          "total_amount": 3750.00
        }
      }
    ],
    "relationships": [
      {
        "from": "vendor_booking",
        "to": "category_travel",
        "type": "HAS_CATEGORY",
        "properties": {
          "count": 12
        }
      }
    ]
  }
}
```

#### Store in Knowledge Graph
```http
POST /api/v1/memory/store
```

**Request Body:**
```json
{
  "tenant_id": "uuid",
  "nodes": [
    {
      "label": "Booking.com",
      "type": "Vendor",
      "properties": {
        "name": "Booking.com",
        "category": "Travel"
      }
    }
  ],
  "relationships": [
    {
      "from": "vendor_booking",
      "to": "category_travel",
      "type": "HAS_CATEGORY"
    }
  ]
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "stored_nodes": 1,
    "stored_relationships": 1
  }
}
```

## WebSocket API

### Connection
```javascript
const ws = new WebSocket('ws://localhost:8000/ws');
```

### Client → Server Messages

#### Subscribe to Tasks
```json
{
  "type": "subscribe_tasks",
  "filters": {
    "status": "pending",
    "type": "invoice"
  }
}
```

#### Verify Task
```json
{
  "type": "verify_task",
  "task_id": "uuid",
  "decision": "approve",
  "corrections": {}
}
```

#### Unsubscribe
```json
{
  "type": "unsubscribe",
  "subscription_id": "uuid"
}
```

### Server → Client Messages

#### Task Created
```json
{
  "type": "task_created",
  "task": {
    "id": "uuid",
    "type": "invoice",
    "summary": "Invoice: Booking.com - £250.00",
    "status": "pending",
    "confidence": 92
  }
}
```

#### Task Updated
```json
{
  "type": "task_updated",
  "task_id": "uuid",
  "updates": {
    "status": "approved",
    "verified_at": "2024-01-15T10:30:00Z"
  }
}
```

#### Context Requested
```json
{
  "type": "context_requested",
  "request": {
    "id": "uuid",
    "task_id": "uuid",
    "question": "What was the purpose of this purchase?",
    "context_type": "email"
  }
}
```

## Rate Limiting

- **Standard endpoints:** 100 requests/minute
- **WebSocket:** 10 messages/second
- **HybrIE endpoints:** 20 requests/minute

Rate limit headers:
```http
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1642248000
```

## Error Codes

- `AUTH_REQUIRED` (401): Authentication required
- `AUTH_INVALID` (401): Invalid authentication token
- `NOT_FOUND` (404): Resource not found
- `VALIDATION_ERROR` (400): Request validation failed
- `RATE_LIMIT_EXCEEDED` (429): Rate limit exceeded
- `HYBRIE_UNAVAILABLE` (503): HybrIE service unavailable
- `MEMORY_UNAVAILABLE` (503): HybrIE-Memory unavailable
- `INTERNAL_ERROR` (500): Internal server error

## Pagination

All list endpoints support pagination:

```json
{
  "pagination": {
    "page": 1,
    "per_page": 20,
    "total": 150,
    "total_pages": 8,
    "has_next": true,
    "has_prev": false
  }
}
```

## Filtering & Sorting

Most list endpoints support filtering and sorting via query parameters:

- **Filtering:** `?status=pending&type=invoice`
- **Sorting:** `?sort=created_at&order=desc`
- **Combined:** `?status=pending&sort=confidence&order=desc`

## Webhooks (Future)

Webhooks will be supported for external integrations:

```http
POST /api/v1/webhooks
```

**Request Body:**
```json
{
  "url": "https://example.com/webhook",
  "events": ["task.approved", "task.rejected"],
  "secret": "webhook_secret"
}
```

