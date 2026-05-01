provider "aws" {
  region = var.aws_region
}

provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

data "aws_secretsmanager_secret" "backend_supabase" {
  name = "stimulir-${var.environment}/backend/supabase"
}

data "aws_secretsmanager_secret_version" "backend_supabase_current" {
  secret_id = data.aws_secretsmanager_secret.backend_supabase.id
}

data "aws_secretsmanager_secret" "execution_engine_chat_adapters" {
  name = "stimulir-${var.environment}/execution-engine/chat-adapters"
}

data "aws_secretsmanager_secret" "backend_plaid" {
  name = "stimulir-${var.environment}/backend/plaid"
}

data "aws_secretsmanager_secret_version" "backend_plaid_current" {
  secret_id = data.aws_secretsmanager_secret.backend_plaid.id
}

data "aws_secretsmanager_secret" "backend_growth" {
  name = "stimulir-${var.environment}/backend/growth"
}

data "aws_secretsmanager_secret_version" "backend_growth_current" {
  secret_id     = data.aws_secretsmanager_secret.backend_growth.id
  version_stage = "AWSCURRENT"
}

locals {
  name_prefix = "stimulir-${var.environment}"
  tags = {
    project     = "stimulir-console"
    environment = var.environment
    managed_by  = "terraform"
  }

  # Keep the bootstrap secret-version resource aligned to the currently active
  # production payload so Terraform state imports/refreshes do not accidentally
  # publish a REPLACE_ME-only object into prod.
  supabase_secret_bootstrap_value = try(
    jsondecode(nonsensitive(data.aws_secretsmanager_secret_version.backend_supabase_current.secret_string)),
    {
      DATABASE_URL              = "REPLACE_ME"
      SUPABASE_URL              = "REPLACE_ME"
      SUPABASE_ANON_KEY         = "REPLACE_ME"
      SUPABASE_SERVICE_ROLE_KEY = "REPLACE_ME"
      SECRET_KEY                = "REPLACE_ME"
      TOOL_DATABASE_URL         = "REPLACE_ME"
    }
  )

  plaid_secret_bootstrap_value = try(
    jsondecode(nonsensitive(data.aws_secretsmanager_secret_version.backend_plaid_current.secret_string)),
    {
      PLAID_ENV           = "production"
      PLAID_CLIENT_ID     = "REPLACE_ME"
      PLAID_CLIENT_SECRET = "REPLACE_ME"
      PLAID_PRODUCTS      = "auth transactions"
      PLAID_COUNTRY_CODES = "GB IE"
      PLAID_WEBHOOK_URL   = "https://api.stimulir.com/api/v1/webhooks/plaid"
    }
  )

  growth_secret_current_value = try(
    jsondecode(nonsensitive(data.aws_secretsmanager_secret_version.backend_growth_current.secret_string)),
    {}
  )
  growth_secret_bootstrap_value = merge(
    local.growth_secret_current_value,
    {
      EXA_API_KEY    = tostring(lookup(local.growth_secret_current_value, "EXA_API_KEY", "REPLACE_ME"))
      SERPER_API_KEY = tostring(lookup(local.growth_secret_current_value, "SERPER_API_KEY", "REPLACE_ME"))
    }
  )

  app_domain                      = "console.${var.root_domain}"
  api_domain                      = "api.${var.root_domain}"
  downloads_domain                = "downloads.${var.root_domain}"
  service_discovery_namespace     = trimspace(var.service_discovery_namespace) != "" ? trimspace(var.service_discovery_namespace) : "${var.environment}.stimulir.internal"
  api_internal_url                = "http://stimulir-api.${local.service_discovery_namespace}:8000"
  code_runtime_internal_url       = "http://stimulir-code-runtime.${local.service_discovery_namespace}:2468"
  choreo_internal_url             = "http://stimulir-choreo.${local.service_discovery_namespace}:8080"
  execution_engine_internal_host  = "stimulir-execution-engine.${local.service_discovery_namespace}"
  execution_engine_internal_url   = "http://${local.execution_engine_internal_host}"
  hybrie_internal_url             = "http://stimulir-hybrie.${local.service_discovery_namespace}:8080"
  execution_engine_browser_url    = "${local.execution_engine_internal_url}:8888"
  execution_engine_mailcli_url    = "${local.execution_engine_internal_url}:8001"
  execution_engine_accounting_url = "${local.execution_engine_internal_url}:8002"
  execution_engine_doccli_url     = "${local.execution_engine_internal_url}:8003"
  execution_engine_agent_ping_url = "${local.execution_engine_internal_url}:8091"
  agent_auth_internal_url         = "http://stimulir-agent-auth-service.${local.service_discovery_namespace}:8888"

  repositories = [
    "stimulir-api",
    "stimulir-worker-research",
    "stimulir-worker-bookkeeper",
    "stimulir-worker-growth",
    "stimulir-scheduler",
    "stimulir-code-runtime",
    # Keep repository while historical images remain; can delete after explicit purge.
    "stimulir-sandbox-agent",
    "stimulir-choreo",
    # Keep repository while historical images remain; can delete after explicit purge.
    "stimulir-agent-ping",
    "stimulir-growth-browser-service",
    "stimulir-agent-browser-service",
    "stimulir-bookkeeper-browser-service",
    "stimulir-research-browser-service",
    "stimulir-agent-auth-service",
  ]

  # Use try()+compact() so initial state imports can proceed even when the
  # Secrets Manager resources haven't all been imported yet.
  runtime_secret_arns = compact([
    try(module.secrets_manager.secret_arns["backend/supabase"], null),
    try(module.secrets_manager.secret_arns["backend/nango"], null),
    try(module.secrets_manager.secret_arns["backend/finance"], null),
    try(module.secrets_manager.secret_arns["backend/hybrie"], null),
    try(module.secrets_manager.secret_arns["backend/growth"], null),
    try(module.secrets_manager.secret_arns["backend/truelayer"], null),
    try(module.secrets_manager.secret_arns["backend/plaid"], null),
    try(module.secrets_manager.secret_arns["backend/posthog"], null),
    try(module.secrets_manager.secret_arns["backend/notification"], null),
    try(module.secrets_manager.secret_arns["backend/mail"], null),
    try(module.secrets_manager.secret_arns["backend/accounting"], null),
    try(module.secrets_manager.secret_arns["backend/doccli"], null),
    try(module.secrets_manager.secret_arns["backend/billing"], null),
    try(module.secrets_manager.secret_arns["backend/engineering"], null),
    try(module.secrets_manager.secret_arns["execution-engine/chat-adapters"], null),
  ])
  choreo_image_effective = trimspace(var.choreo_image) != "" ? trimspace(var.choreo_image) : "${try(module.ecr.repository_urls["stimulir-choreo"], "")}:${var.image_tag}"
  agent_auth_public_url  = var.enable_custom_domains ? "https://${local.api_domain}:8893" : "http://${module.alb.alb_dns_name}:8893"

  runtime_env_base = {
    ENVIRONMENT                                   = "production"
    AWS_REGION                                    = var.aws_region
    APP_VERSION                                   = trimspace(var.release_version) != "" ? trimspace(var.release_version) : var.image_tag
    APP_COMMIT                                    = trimspace(var.release_commit) != "" ? trimspace(var.release_commit) : var.image_tag
    AWS_SES_FROM_EMAIL                            = "hello@stimulir.com"
    AWS_SES_FROM_NAME                             = "Stimulir Team"
    CONSOLE_PUBLIC_ORIGIN                         = var.enable_custom_domains ? "https://${local.app_domain}" : "https://${module.cloudfront.distribution_domain_name}"
    BACKEND_PUBLIC_ORIGIN                         = var.enable_custom_domains ? "https://${local.api_domain}" : "http://${module.alb.alb_dns_name}"
    BUSINESS_INTEGRATION_SECRET_PREFIX            = "${local.name_prefix}/${var.business_integration_secret_prefix}"
    USE_AWS_SECRETS_MANAGER                       = "true"
    AWS_SECRETS_MANAGER_SECRET_IDS                = join(",", local.runtime_secret_arns)
    CHOREO_ENABLED                                = var.enable_choreo ? "true" : "false"
    CHOREO_SERVER_URL                             = local.choreo_internal_url
    AGENT_PING_ENABLED                            = var.enable_agent_ping ? "true" : "false"
    AGENT_PING_SERVER_URL                         = local.execution_engine_agent_ping_url
    AGENT_PING_TOKEN                              = var.agent_ping_token
    BOOKKEEPER_ENABLED                            = var.enable_bookkeeper_worker ? "true" : "false"
    GROWTH_WORKER_ENABLED                         = var.enable_growth_worker ? "true" : "false"
    EXPERIMENT_SCHEDULER_ENABLED                  = var.enable_experiment_scheduler ? "true" : "false"
    TRUELAYER_SYNC_SCHEDULER_ENABLED              = var.enable_truelayer_sync_scheduler ? "true" : "false"
    PLAID_SYNC_SCHEDULER_ENABLED                  = var.enable_plaid_sync_scheduler ? "true" : "false"
    TRUELAYER_CONSENT_REMINDER_ENABLED            = var.enable_truelayer_consent_reminder ? "true" : "false"
    ENGINEERING_OPS_ENABLED                       = "true"
    CODE_RUNTIME_DEFAULT_AGENT                    = "opencode"
    CODE_RUNTIME_DEFAULT_MODEL                    = "hybrie-token-factory/MiniMaxAI/MiniMax-M2.5"
    CODE_RUNTIME_DEFAULT_PERMISSION_MODE          = "bypass"
    CODE_RUNTIME_DEFAULT_AGENT_MODE               = "build"
    CODE_RUNTIME_TIMEOUT_SECONDS                  = "90"
    CODE_RUNTIME_BASE_URL                         = local.code_runtime_internal_url
    CODE_RUNTIME_USE_REST_API                     = "true"
    HYBRIE_API_URL                                = local.hybrie_internal_url
    HYBRIE_ENDPOINT                               = local.hybrie_internal_url
    GROWTH_BROWSER_SERVICE_URL                    = local.execution_engine_browser_url
    AGENT_BROWSER_SERVICE_URL                     = local.execution_engine_browser_url
    BOOKKEEPER_BROWSER_SERVICE_URL                = local.execution_engine_browser_url
    RESEARCH_BROWSER_SERVICE_URL                  = local.execution_engine_browser_url
    AGENT_AUTH_SERVICE_URL                        = local.agent_auth_internal_url
    AGENT_AUTH_SERVICE_URL_DESKTOP                = local.agent_auth_internal_url
    AGENT_AUTH_SERVICE_URL_MOBILE                 = local.agent_auth_internal_url
    AGENT_AUTH_PUBLIC_URL                         = local.agent_auth_public_url
    AGENT_AUTH_DESKTOP_PUBLIC_URL                 = local.agent_auth_public_url
    AGENT_AUTH_MOBILE_PUBLIC_URL                  = local.agent_auth_public_url
    MAILCLI_URL                                   = local.execution_engine_mailcli_url
    ACCOUNTINGCLI_URL                             = local.execution_engine_accounting_url
    DOCCLI_URL                                    = local.execution_engine_doccli_url
    NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK = "true"
  }

  api_certificate_arn_effective = trimspace(var.api_certificate_arn) != "" ? trimspace(var.api_certificate_arn) : (
    var.manage_certificates_in_terraform && length(module.acm_api) > 0 ? (
      var.wait_for_certificate_validation ? coalesce(module.acm_api[0].validated_certificate_arn, module.acm_api[0].certificate_arn) : module.acm_api[0].certificate_arn
    ) : ""
  )

  cloudfront_certificate_arn_effective = trimspace(var.cloudfront_certificate_arn) != "" ? trimspace(var.cloudfront_certificate_arn) : (
    var.manage_certificates_in_terraform && length(module.acm_cloudfront) > 0 ? (
      var.wait_for_certificate_validation ? coalesce(module.acm_cloudfront[0].validated_certificate_arn, module.acm_cloudfront[0].certificate_arn) : module.acm_cloudfront[0].certificate_arn
    ) : ""
  )

  api_listener_certificate_arn      = var.enable_custom_domains ? local.api_certificate_arn_effective : ""
  cloudfront_viewer_certificate_arn = var.enable_custom_domains ? local.cloudfront_certificate_arn_effective : ""
  cloudfront_aliases = var.enable_custom_domains && local.cloudfront_certificate_arn_effective != "" ? [
    local.app_domain,
  ] : []
  cloudfront_downloads_aliases = var.enable_custom_domains && local.cloudfront_certificate_arn_effective != "" && var.enable_downloads_alias ? [
    local.downloads_domain,
  ] : []
  interface_vpc_endpoint_services = toset([
    "ecr.api",
    "ecr.dkr",
    "logs",
    "secretsmanager",
    "sts",
  ])

  service_definitions = {
    "stimulir-api" = {
      image                             = "${try(module.ecr.repository_urls["stimulir-api"], "")}:${var.image_tag}"
      cpu                               = 1024
      memory                            = 2048
      port                              = 8000
      container_port                    = 8000
      desired_count                     = var.api_desired_count
      health_check_grace_period_seconds = 180
      target_group_arn                  = module.alb.api_target_group_arn
      # Redis sidecar shares localhost network with the API container.
      # REDIS_URL=redis://localhost:6379 in the backend connects to this sidecar.
      containers = [
        {
          name  = "stimulir-api"
          image = "${try(module.ecr.repository_urls["stimulir-api"], "")}:${var.image_tag}"
          environment = merge(local.runtime_env_base, {
            APP_ROLE        = "all"
            DB_POOL_SIZE    = "30"
            DB_MAX_OVERFLOW = "30"
            DB_POOL_TIMEOUT = "30"
            REDIS_URL       = "redis://localhost:6379"
          })
          secrets = {
            EXA_API_KEY       = "${try(module.secrets_manager.secret_arns["backend/growth"], "")}:EXA_API_KEY::"
            SERPER_API_KEY    = "${try(module.secrets_manager.secret_arns["backend/growth"], "")}:SERPER_API_KEY::"
            AUTUMN_SECRET_KEY = "${try(module.secrets_manager.secret_arns["backend/billing"], "")}:AUTUMN_SECRET_KEY::"
            # Compatibility bridge: notification secret still stores the old key name.
            CODE_RUNTIME_API_KEY = "${try(module.secrets_manager.secret_arns["backend/notification"], "")}:SANDBOX_AGENT_API_KEY::"
            # Engineering OAuth
            GITHUB_OAUTH_CLIENT_ID     = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:GITHUB_OAUTH_CLIENT_ID::"
            GITHUB_OAUTH_CLIENT_SECRET = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:GITHUB_OAUTH_CLIENT_SECRET::"
            GITHUB_OAUTH_SCOPES        = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:GITHUB_OAUTH_SCOPES::"
            LINEAR_OAUTH_CLIENT_ID     = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:LINEAR_OAUTH_CLIENT_ID::"
            LINEAR_OAUTH_CLIENT_SECRET = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:LINEAR_OAUTH_CLIENT_SECRET::"
            LINEAR_OAUTH_SCOPES        = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:LINEAR_OAUTH_SCOPES::"
            NOTION_OAUTH_CLIENT_ID     = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:NOTION_OAUTH_CLIENT_ID::"
            NOTION_OAUTH_CLIENT_SECRET = "${try(module.secrets_manager.secret_arns["backend/engineering"], "")}:NOTION_OAUTH_CLIENT_SECRET::"
            GOOGLE_OAUTH_CLIENT_ID     = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GOOGLE_OAUTH_CLIENT_ID::"
            GOOGLE_OAUTH_CLIENT_SECRET = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GOOGLE_OAUTH_CLIENT_SECRET::"
            GOOGLE_OAUTH_SCOPES        = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GOOGLE_OAUTH_SCOPES::"
            # Slack runtime lives in chat-adapters; webhook fallback is optional and not injected in prod.
            SLACK_CLIENT_ID      = "${try(module.secrets_manager.secret_arns["execution-engine/chat-adapters"], "")}:SLACK_CLIENT_ID::"
            SLACK_CLIENT_SECRET  = "${try(module.secrets_manager.secret_arns["execution-engine/chat-adapters"], "")}:SLACK_CLIENT_SECRET::"
            SLACK_SIGNING_SECRET = "${try(module.secrets_manager.secret_arns["execution-engine/chat-adapters"], "")}:SLACK_SIGNING_SECRET::"
            SLACK_BOT_TOKEN      = "${try(module.secrets_manager.secret_arns["execution-engine/chat-adapters"], "")}:SLACK_BOT_TOKEN::"
          }
          port_mappings = [{ containerPort = 8000, protocol = "tcp" }]
        },
        {
          name = "redis"
          # Use AWS Public ECR to avoid Docker Hub anonymous pull-rate limits during ECS rollouts.
          image         = "public.ecr.aws/docker/library/redis:7-alpine"
          essential     = false
          port_mappings = [{ containerPort = 6379, protocol = "tcp" }]
          environment   = {}
          secrets       = {}
          health_check = {
            command     = ["CMD", "redis-cli", "ping"]
            interval    = 15
            timeout     = 5
            retries     = 3
            startPeriod = 10
          }
        }
      ]
      autoscaling = {
        min_capacity = 1
        # Keep one API task when APP_ROLE=all to avoid duplicate background loops.
        max_capacity       = 1
        cpu_target         = 55
        memory_target      = 70
        scale_in_cooldown  = 120
        scale_out_cooldown = 60
      }
    }
    "stimulir-code-runtime" = {
      image         = "${try(module.ecr.repository_urls["stimulir-code-runtime"], "")}:${var.image_tag}"
      cpu           = 512
      memory        = 1024
      port          = 2468
      desired_count = var.code_runtime_desired_count
      environment = merge(local.runtime_env_base, {
        APP_ROLE                           = "api"
        CODING_RUNTIME_MODEL               = "MiniMaxAI/MiniMax-M2.5"
        OPENAI_BASE_URL                    = "${local.hybrie_internal_url}/v1"
        STIMULIR_BACKEND_INTERNAL_BASE_URL = local.api_internal_url
      })
      secrets = {
        # Compatibility bridge: notification secret still stores the old key name.
        CODE_RUNTIME_API_KEY              = "${try(module.secrets_manager.secret_arns["backend/notification"], "")}:SANDBOX_AGENT_API_KEY::"
        OPENAI_API_KEY                    = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:HYBRIE_API_KEY::"
        STIMULIR_BACKEND_INTERNAL_API_KEY = "${try(module.secrets_manager.secret_arns["backend/notification"], "")}:SANDBOX_AGENT_API_KEY::"
      }
      autoscaling = {
        min_capacity       = 1
        max_capacity       = 2
        cpu_target         = 60
        memory_target      = 70
        scale_in_cooldown  = 120
        scale_out_cooldown = 60
      }
    }
    "stimulir-execution-engine" = {
      cpu                   = 2048
      memory                = 4096
      ephemeral_storage_gib = 80
      port                  = 8888
      desired_count         = var.execution_engine_desired_count
      containers = [
        {
          name  = "browser-executor"
          image = "${try(module.ecr.repository_urls["stimulir-agent-browser-service"], "")}:${var.image_tag}"
          environment = merge(
            {
              SERVICE_NAME                           = "execution-engine"
              HEADLESS                               = "true"
              ENABLE_WORKER_POOL                     = "true"
              WORKER_POOL_MIN                        = "1"
              WORKER_POOL_MAX                        = "10"
              WORKER_IDLE_TIMEOUT                    = "300"
              VNC_ENABLED                            = "false"
              DEFAULT_AGENT_MODEL                    = "MiniMaxAI/MiniMax-M2.5"
              BOOKKEEPER_AGENT_1_MODEL               = "MiniMaxAI/MiniMax-M2.5"
              BOOKKEEPER_AGENT_2_MODEL               = "MiniMaxAI/MiniMax-M2.5"
              RUST_LOG                               = "info"
              AGENT_PING_ENABLED                     = var.enable_agent_ping ? "true" : "false"
              AGENT_PING_SQLITE_PATH                 = "/tmp/agent-ping.sqlite"
              AGENT_PING_DATABASE_URL                = "sqlite:///tmp/agent-ping.sqlite"
              AGENT_PING_TOKEN                       = var.agent_ping_token
              AGENT_PING_BACKEND_WEBHOOK_URL         = "${local.api_internal_url}/api/v1/agent-ping/inbound"
              AGENT_PING_BACKEND_MEDIA_UPLOAD_URL    = "${local.api_internal_url}/api/v1/agent-ping/media/upload"
              AGENT_PING_BACKEND_TOKEN               = var.agent_ping_token
              HYBRIE_API_URL                         = local.hybrie_internal_url
              AGENT_MODEL_BASE_URL                   = "${local.hybrie_internal_url}/v1"
              EXECUTION_ENGINE_ENABLE_EMBEDDED_TOOLS = var.execution_engine_enable_tool_sidecars ? "true" : "false"
              EXECUTION_ENGINE_ENABLE_MAILCLI        = var.execution_engine_enable_tool_sidecars ? "true" : "false"
              EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI  = var.execution_engine_enable_tool_sidecars ? "true" : "false"
              EXECUTION_ENGINE_ENABLE_DOCCLI         = var.execution_engine_enable_tool_sidecars ? "true" : "false"
              MAILCLI_PORT                           = "8001"
              ACCOUNTINGCLI_PORT                     = "8002"
              DOCCLI_PORT                            = "8003"
              DOCCLI_PROCESS_INLINE                  = var.execution_engine_enable_tool_sidecars ? "true" : "false"
              MAILCLI_USE_AWS_SECRETS_MANAGER        = "false"
              AWS_REGION                             = var.aws_region
              AWS_SECRETS_MANAGER_SECRET_IDS = join(",", compact([
                try(module.secrets_manager.secret_arns["backend/supabase"], null),
                try(module.secrets_manager.secret_arns["backend/mail"], null),
                try(module.secrets_manager.secret_arns["backend/accounting"], null),
              ]))
              BACKEND_INTERNAL_UPLOAD_URL  = "${local.api_internal_url}/api/v1/internal/media/upload"
              BACKEND_PUBLIC_ORIGIN        = var.enable_custom_domains ? "https://${local.api_domain}" : "http://${module.alb.alb_dns_name}"
              CHOREO_SERVER_URL            = local.choreo_internal_url
              QUICKBOOKS_ENV               = var.quickbooks_env
              QUICKBOOKS_BASE_URL          = var.quickbooks_base_url
              FREE_AGENT_AUTHORIZATION_URL = var.free_agent_authorization_url
              FREE_AGENT_TOKEN_URL         = var.free_agent_token_url
              FREE_AGENT_BASE_URL          = var.free_agent_base_url
            },
            var.execution_engine_enable_tool_sidecars ? {} : {
              EXECUTION_ENGINE_ENABLE_MAILCLI       = "false"
              EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI = "false"
            }
          )
          secrets = merge(
            {
              HYBRIE_API_KEY = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:HYBRIE_API_KEY::"
            },
            var.execution_engine_enable_tool_sidecars ? {
              MAILCLI_TOKEN_ENCRYPTION_KEY       = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MAILCLI_TOKEN_ENCRYPTION_KEY::"
              MAILCLI_INTERNAL_API_KEY           = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MAILCLI_INTERNAL_API_KEY::"
              MAILCLI_DATABASE_URL               = "${try(module.secrets_manager.secret_arns["backend/supabase"], "")}:TOOL_DATABASE_URL::"
              GMAIL_CLIENT_ID                    = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_CLIENT_ID::"
              GMAIL_CLIENT_SECRET                = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_CLIENT_SECRET::"
              GMAIL_SCOPE                        = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_SCOPE::"
              GMAIL_AUTHORIZATION_URL            = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_AUTHORIZATION_URL::"
              GMAIL_TOKEN_URL                    = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_TOKEN_URL::"
              GMAIL_BASE_URL                     = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_BASE_URL::"
              GMAIL_SUBSCRIPTION_TOPIC           = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:GMAIL_SUBSCRIPTION_TOPIC::"
              MICROSOFT_CLIENT_ID                = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_CLIENT_ID::"
              MICROSOFT_CLIENT_SECRET            = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_CLIENT_SECRET::"
              MICROSOFT_SCOPE                    = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_SCOPE::"
              MICROSOFT_AUTHORIZATION_URL        = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_AUTHORIZATION_URL::"
              MICROSOFT_TOKEN_URL                = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_TOKEN_URL::"
              MICROSOFT_BASE_URL                 = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_BASE_URL::"
              MICROSOFT_CLIENT_STATE             = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:MICROSOFT_CLIENT_STATE::"
              AWS_SES_REGION                     = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:AWS_SES_REGION::"
              AWS_SES_S3_BUCKET_NAME             = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:AWS_SES_S3_BUCKET_NAME::"
              AWS_SES_ACCESS_KEY_ID              = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:AWS_SES_ACCESS_KEY_ID::"
              AWS_SES_SECRET_ACCESS_KEY          = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:AWS_SES_SECRET_ACCESS_KEY::"
              EMAIL_FORWARD_PREFIX               = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:EMAIL_FORWARD_PREFIX::"
              EMAIL_FORWARD_DOMAIN               = "${try(module.secrets_manager.secret_arns["backend/mail"], "")}:EMAIL_FORWARD_DOMAIN::"
              ACCOUNTINGCLI_INTERNAL_API_KEY     = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:ACCOUNTINGCLI_INTERNAL_API_KEY::"
              ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY::"
              ACCOUNTINGCLI_DATABASE_URL         = "${try(module.secrets_manager.secret_arns["backend/supabase"], "")}:TOOL_DATABASE_URL::"
              DOCCLI_INTERNAL_API_KEY            = "${try(module.secrets_manager.secret_arns["backend/doccli"], "")}:DOCCLI_INTERNAL_API_KEY::"
              DOCCLI_DATABASE_URL                = "${try(module.secrets_manager.secret_arns["backend/supabase"], "")}:DATABASE_URL::"
              DOCCLI_VISION_MODEL                = "${try(module.secrets_manager.secret_arns["backend/doccli"], "")}:DOCCLI_VISION_MODEL::"
              XERO_CLIENT_ID                     = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_CLIENT_ID::"
              XERO_CLIENT_SECRET                 = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_CLIENT_SECRET::"
              XERO_SCOPE                         = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_SCOPE::"
              XERO_AUTHORIZATION_URL             = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_AUTHORIZATION_URL::"
              XERO_TOKEN_URL                     = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_TOKEN_URL::"
              XERO_REVOKE_TOKEN_URL              = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_REVOKE_TOKEN_URL::"
              XERO_BASE_URL                      = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:XERO_BASE_URL::"
              QUICKBOOKS_CLIENT_ID               = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_CLIENT_ID::"
              QUICKBOOKS_CLIENT_SECRET           = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_CLIENT_SECRET::"
              QUICKBOOKS_SCOPE                   = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_SCOPE::"
              QUICKBOOKS_AUTHORIZATION_URL       = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_AUTHORIZATION_URL::"
              QUICKBOOKS_TOKEN_URL               = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_TOKEN_URL::"
              QUICKBOOKS_REVOKE_TOKEN_URL        = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_REVOKE_TOKEN_URL::"
              QUICKBOOKS_WEBHOOK_VERIFIER_TOKEN  = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:QUICKBOOKS_WEBHOOK_VERIFIER_TOKEN::"
              FREE_AGENT_CLIENT_ID               = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:FREE_AGENT_CLIENT_ID::"
              FREE_AGENT_CLIENT_SECRET           = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:FREE_AGENT_CLIENT_SECRET::"
              FREE_AGENT_REVOKE_TOKEN_URL        = "${try(module.secrets_manager.secret_arns["backend/accounting"], "")}:FREE_AGENT_REVOKE_TOKEN_URL::"
            } : {}
          )
          port_mappings = concat(
            [
              { containerPort = 8888, protocol = "tcp" },
              { containerPort = 8091, protocol = "tcp" },
            ],
            var.execution_engine_enable_tool_sidecars ? [
              { containerPort = 8001, protocol = "tcp" },
              { containerPort = 8002, protocol = "tcp" },
              { containerPort = 8003, protocol = "tcp" },
            ] : []
          )
          health_check = {
            command     = ["CMD-SHELL", var.execution_engine_enable_tool_sidecars ? "curl -fsS http://localhost:8888/health >/dev/null && curl -fsS http://localhost:8091/v1/health >/dev/null && curl -fsS http://localhost:8001/health >/dev/null && curl -fsS http://localhost:8002/health >/dev/null && curl -fsS http://localhost:8003/health >/dev/null || exit 1" : "curl -fsS http://localhost:8888/health >/dev/null && curl -fsS http://localhost:8091/v1/health >/dev/null || exit 1"]
            interval    = 30
            timeout     = 10
            retries     = 3
            startPeriod = 90
          }
        },
      ]
      autoscaling = {
        min_capacity       = 1
        max_capacity       = 3
        cpu_target         = 60
        memory_target      = 70
        scale_in_cooldown  = 120
        scale_out_cooldown = 60
      }
    }
    "stimulir-choreo" = {
      image         = local.choreo_image_effective
      cpu           = 256
      memory        = 512
      port          = 8080
      desired_count = var.choreo_desired_count
      environment = {
        CHOREO__SERVER__HOST   = "0.0.0.0"
        CHOREO__SERVER__PORT   = "8080"
        CHOREO__DATABASE__TYPE = "sqlite"
        CHOREO__DATABASE__PATH = "/tmp/choreo.db"
      }
      autoscaling = {
        min_capacity       = 1
        max_capacity       = 2
        cpu_target         = 70
        memory_target      = 75
        scale_in_cooldown  = 120
        scale_out_cooldown = 60
      }
    }
    "stimulir-hybrie" = {
      image         = trimspace(var.hybrie_image) != "" ? trimspace(var.hybrie_image) : "ghcr.io/tosi-n/hybrie-server:0.1.26"
      cpu           = 1024
      memory        = 2048
      port          = 8080
      ports         = [8080, 9090]
      desired_count = var.hybrie_desired_count
      environment = {
        RUST_LOG                                 = "info"
        RUST_BACKTRACE                           = "1"
        HYBRIE_INFERENCE_API_ENABLED             = "true"
        HYBRIE_INFERENCE_API_BIND                = "0.0.0.0:8080"
        HYBRIE_GRPC_ENABLED                      = "false"
        HYBRIE_LLM_ENABLED                       = "false"
        HYBRIE_LLM_EMBEDDED_RUNTIME_ENABLED      = "false"
        HYBRIE_LLM_D2L_ENABLED                   = "false"
        HYBRIE_REQUIRE_BUCKET_MOUNT              = "false"
        INFERENCE_DEFAULT_PROVIDER               = "cloud"
        INFERENCE_ALLOWED_PROVIDERS              = "cloud"
        INFERENCE_STRICT_PROVIDER_MODE           = "true"
        HYBRIE_CLOUD_ALLOWED_PROVIDERS           = "hybrie,openai,anthropic,gemini,runware"
        HYBRIE_CLOUD_DEFAULT_PROVIDER            = "hybrie"
        HYBRIE_CLOUD_DEFAULT_LLM_PROVIDER        = "hybrie"
        HYBRIE_CLOUD_DEFAULT_VLM_PROVIDER        = "hybrie"
        HYBRIE_CLOUD_DEFAULT_EMBEDDINGS_PROVIDER = "hybrie"
        HYBRIE_CLOUD_DEFAULT_VOICE_PROVIDER      = "runware"
      }
      secrets = {
        HYBRIE_API_KEY    = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:HYBRIE_API_KEY::"
        OPENAI_API_KEY    = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:OPENAI_API_KEY::"
        ANTHROPIC_API_KEY = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:ANTHROPIC_API_KEY::"
        GEMINI_API_KEY    = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:GEMINI_API_KEY::"
        RUNWARE_API_KEY   = "${try(module.secrets_manager.secret_arns["backend/hybrie"], "")}:RUNWARE_API_KEY::"
      }
      autoscaling = {
        min_capacity       = 1
        max_capacity       = 2
        cpu_target         = 70
        memory_target      = 75
        scale_in_cooldown  = 120
        scale_out_cooldown = 60
      }
    }
    "stimulir-agent-auth-service" = {
      image                             = "${try(module.ecr.repository_urls["stimulir-agent-auth-service"], "")}:${var.image_tag}"
      cpu                               = 1024
      memory                            = 2048
      port                              = 8888
      desired_count                     = var.agent_auth_desired_count
      health_check_grace_period_seconds = 120
      environment = {
        DISPLAY                  = ":99"
        VNC_PASSWORD             = "none"
        NOVNC_PUBLIC_PORT        = "6083"
        PUBLIC_BASE_URL          = local.agent_auth_public_url
        AUTH_SESSION_TTL_SECONDS = "1800"
        NO_COLOR                 = "1"
      }
      port_mappings = [
        { containerPort = 8888, protocol = "tcp" },
        { containerPort = 6080, protocol = "tcp" },
        { containerPort = 5900, protocol = "tcp" },
      ]
      load_balancers = [
        { target_group_arn = aws_lb_target_group.agent_auth_ui.arn, container_port = 8888 },
        { target_group_arn = aws_lb_target_group.agent_auth_novnc.arn, container_port = 6080 },
      ]
      autoscaling = {
        min_capacity       = 1
        max_capacity       = 2
        cpu_target         = 60
        memory_target      = 70
        scale_in_cooldown  = 120
        scale_out_cooldown = 60
      }
    }
  }
}

module "vpc" {
  source = "../../modules/vpc"

  name                 = local.name_prefix
  cidr_block           = var.vpc_cidr
  azs                  = slice(data.aws_availability_zones.available.names, 0, 2)
  public_subnet_cidrs  = var.public_subnet_cidrs
  private_subnet_cidrs = var.private_subnet_cidrs
  enable_nat_gateway   = var.enable_nat_gateway
  nat_gateway_mode     = var.nat_gateway_mode
  tags                 = local.tags
}

module "iam" {
  source = "../../modules/iam"

  name_prefix = local.name_prefix
  tags        = local.tags
}

module "ecr" {
  source = "../../modules/ecr"

  name_prefix  = local.name_prefix
  repositories = local.repositories
  tags         = local.tags
}

module "acm_api" {
  count  = var.manage_certificates_in_terraform && trimspace(var.api_certificate_arn) == "" ? 1 : 0
  source = "../../modules/acm"

  domain_name               = local.api_domain
  subject_alternative_names = []
  zone_name                 = var.route53_zone_name
  manage_dns_in_route53     = var.manage_dns_in_route53
  wait_for_validation       = var.wait_for_certificate_validation
  tags                      = local.tags
}

module "acm_cloudfront" {
  count  = var.manage_certificates_in_terraform && trimspace(var.cloudfront_certificate_arn) == "" ? 1 : 0
  source = "../../modules/acm"

  providers = {
    aws = aws.us_east_1
  }

  domain_name               = local.app_domain
  subject_alternative_names = [local.downloads_domain]
  zone_name                 = var.route53_zone_name
  manage_dns_in_route53     = var.manage_dns_in_route53
  wait_for_validation       = var.wait_for_certificate_validation
  tags                      = local.tags
}

module "alb" {
  source = "../../modules/alb"

  name              = local.name_prefix
  vpc_id            = module.vpc.vpc_id
  public_subnet_ids = module.vpc.public_subnet_ids
  certificate_arn   = local.api_listener_certificate_arn
  tags              = local.tags
}

resource "aws_lb_target_group" "agent_auth_ui" {
  name        = "${local.name_prefix}-agent-auth-ui"
  port        = 8888
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = module.vpc.vpc_id

  health_check {
    enabled             = true
    path                = "/health"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = merge(local.tags, { Name = "${local.name_prefix}-agent-auth-ui-tg" })
}

resource "aws_lb_target_group" "agent_auth_novnc" {
  name        = "${local.name_prefix}-agent-auth-novnc"
  port        = 6080
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = module.vpc.vpc_id

  health_check {
    enabled             = true
    path                = "/vnc.html"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = merge(local.tags, { Name = "${local.name_prefix}-agent-auth-novnc-tg" })
}

resource "aws_lb_listener" "agent_auth_ui_https" {
  count             = local.api_listener_certificate_arn == "" ? 0 : 1
  load_balancer_arn = module.alb.alb_arn
  port              = 8893
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = local.api_listener_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.agent_auth_ui.arn
  }
}

resource "aws_lb_listener" "agent_auth_ui_http" {
  count             = local.api_listener_certificate_arn == "" ? 1 : 0
  load_balancer_arn = module.alb.alb_arn
  port              = 8893
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.agent_auth_ui.arn
  }
}

resource "aws_lb_listener" "agent_auth_novnc_https" {
  count             = local.api_listener_certificate_arn == "" ? 0 : 1
  load_balancer_arn = module.alb.alb_arn
  port              = 6083
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = local.api_listener_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.agent_auth_novnc.arn
  }
}

resource "aws_lb_listener" "agent_auth_novnc_http" {
  count             = local.api_listener_certificate_arn == "" ? 1 : 0
  load_balancer_arn = module.alb.alb_arn
  port              = 6083
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.agent_auth_novnc.arn
  }
}

resource "aws_s3_bucket" "web" {
  bucket        = "${local.name_prefix}-${data.aws_caller_identity.current.account_id}-web"
  force_destroy = false
  tags          = local.tags
}

resource "aws_s3_bucket_versioning" "web" {
  bucket = aws_s3_bucket.web.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket = aws_s3_bucket.web.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket" "downloads" {
  bucket        = "${local.name_prefix}-${data.aws_caller_identity.current.account_id}-downloads"
  force_destroy = false
  tags          = local.tags
}

resource "aws_s3_bucket_versioning" "downloads" {
  bucket = aws_s3_bucket.downloads.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "downloads" {
  bucket = aws_s3_bucket.downloads.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

module "cloudfront" {
  source = "../../modules/cloudfront"

  name                            = local.name_prefix
  aliases                         = local.cloudfront_aliases
  certificate_arn                 = local.cloudfront_viewer_certificate_arn
  web_bucket_regional_domain_name = aws_s3_bucket.web.bucket_regional_domain_name
  tags                            = local.tags
}

module "cloudfront_downloads" {
  source = "../../modules/cloudfront"

  name                            = "${local.name_prefix}-downloads"
  aliases                         = local.cloudfront_downloads_aliases
  certificate_arn                 = local.cloudfront_viewer_certificate_arn
  web_bucket_regional_domain_name = aws_s3_bucket.downloads.bucket_regional_domain_name
  default_root_object             = "index.html"
  spa_fallback                    = false
  tags                            = local.tags
}

resource "aws_s3_bucket_policy" "web_cloudfront" {
  bucket = aws_s3_bucket.web.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowCloudFrontServicePrincipalReadOnly"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = ["s3:GetObject"]
        Resource  = ["${aws_s3_bucket.web.arn}/*"]
        Condition = {
          StringEquals = {
            "AWS:SourceArn" = module.cloudfront.distribution_arn
          }
        }
      }
    ]
  })
}

resource "aws_s3_bucket_policy" "downloads_cloudfront" {
  bucket = aws_s3_bucket.downloads.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowCloudFrontServicePrincipalReadOnly"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = ["s3:GetObject"]
        Resource  = ["${aws_s3_bucket.downloads.arn}/*"]
        Condition = {
          StringEquals = {
            "AWS:SourceArn" = module.cloudfront_downloads.distribution_arn
          }
        }
      }
    ]
  })
}

module "ecs" {
  source = "../../modules/ecs"

  cluster_name                     = "${local.name_prefix}-cluster"
  vpc_id                           = module.vpc.vpc_id
  private_subnet_ids               = module.vpc.private_subnet_ids
  execution_role_arn               = module.iam.execution_role_arn
  task_role_arn                    = module.iam.task_role_arn
  service_definitions              = local.service_definitions
  service_discovery_namespace_name = local.service_discovery_namespace
  log_retention_days               = var.ecs_log_retention_days
  tags                             = local.tags
}

resource "aws_security_group" "vpc_endpoints" {
  count = var.enable_vpc_endpoints ? 1 : 0

  name        = "${local.name_prefix}-vpc-endpoints"
  description = "Allow ECS tasks to reach interface VPC endpoints"
  vpc_id      = module.vpc.vpc_id

  ingress {
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [module.ecs.service_security_group_id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(local.tags, {
    Name = "${local.name_prefix}-vpc-endpoints"
  })
}

resource "aws_vpc_endpoint" "interface" {
  for_each = var.enable_vpc_endpoints ? local.interface_vpc_endpoint_services : toset([])

  vpc_id              = module.vpc.vpc_id
  service_name        = "com.amazonaws.${var.aws_region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  private_dns_enabled = true
  subnet_ids          = module.vpc.private_subnet_ids
  security_group_ids  = [aws_security_group.vpc_endpoints[0].id]

  tags = merge(local.tags, {
    Name = "${local.name_prefix}-${replace(each.key, ".", "-")}-endpoint"
  })
}

resource "aws_vpc_endpoint" "s3_gateway" {
  count = var.enable_vpc_endpoints && length(module.vpc.private_route_table_ids) > 0 ? 1 : 0

  vpc_id            = module.vpc.vpc_id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = module.vpc.private_route_table_ids

  tags = merge(local.tags, {
    Name = "${local.name_prefix}-s3-gateway-endpoint"
  })
}

resource "aws_security_group_rule" "alb_to_api_ecs" {
  type                     = "ingress"
  description              = "Allow ALB to reach API tasks on port 8000"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.alb.alb_security_group_id
}

resource "aws_security_group_rule" "alb_to_agent_auth_ecs_ui" {
  type                     = "ingress"
  description              = "Allow ALB to reach agent-auth-service UI on port 8888"
  from_port                = 8888
  to_port                  = 8888
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.alb.alb_security_group_id
}

resource "aws_security_group_rule" "alb_to_agent_auth_ecs_novnc" {
  type                     = "ingress"
  description              = "Allow ALB to reach agent-auth-service noVNC on port 6080"
  from_port                = 6080
  to_port                  = 6080
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.alb.alb_security_group_id
}

# Allow ECS services to talk to each other via Cloud Map service discovery.
# Without this, the API can't reach internal dependencies like Choreo, browser-services,
# code-runtime, or agent-ping, and the UI may report workers as "down".
resource "aws_security_group_rule" "ecs_to_ecs_api" {
  type                     = "ingress"
  description              = "Allow ECS tasks to reach API tasks (8000)"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.ecs.service_security_group_id
}

resource "aws_security_group_rule" "ecs_to_ecs_execution_engine_tools" {
  type                     = "ingress"
  description              = "Allow ECS tasks to reach execution-engine tool APIs (8001-8003)"
  from_port                = 8001
  to_port                  = 8003
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.ecs.service_security_group_id
}

resource "aws_security_group_rule" "ecs_to_ecs_choreo" {
  type                     = "ingress"
  description              = "Allow ECS tasks to reach Choreo (8080)"
  from_port                = 8080
  to_port                  = 8080
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.ecs.service_security_group_id
}

resource "aws_security_group_rule" "ecs_to_ecs_browser_service" {
  type                     = "ingress"
  description              = "Allow ECS tasks to reach browser-services (8888)"
  from_port                = 8888
  to_port                  = 8888
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.ecs.service_security_group_id
}

resource "aws_security_group_rule" "ecs_to_ecs_code_runtime" {
  type                     = "ingress"
  description              = "Allow ECS tasks to reach code-runtime (2468)"
  from_port                = 2468
  to_port                  = 2468
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.ecs.service_security_group_id
}

resource "aws_security_group_rule" "ecs_to_ecs_agent_ping" {
  type                     = "ingress"
  description              = "Allow ECS tasks to reach agent-ping (8091)"
  from_port                = 8091
  to_port                  = 8091
  protocol                 = "tcp"
  security_group_id        = module.ecs.service_security_group_id
  source_security_group_id = module.ecs.service_security_group_id
}

resource "aws_security_group_rule" "internet_to_alb_agent_auth_ui" {
  type              = "ingress"
  description       = "Allow internet access to ALB managed-auth UI listener (8893)"
  from_port         = 8893
  to_port           = 8893
  protocol          = "tcp"
  security_group_id = module.alb.alb_security_group_id
  cidr_blocks       = ["0.0.0.0/0"]
}

resource "aws_security_group_rule" "internet_to_alb_agent_auth_novnc" {
  type              = "ingress"
  description       = "Allow internet access to ALB managed-auth noVNC listener (6083)"
  from_port         = 6083
  to_port           = 6083
  protocol          = "tcp"
  security_group_id = module.alb.alb_security_group_id
  cidr_blocks       = ["0.0.0.0/0"]
}

module "route53" {
  count  = var.manage_dns_in_route53 && var.enable_custom_domains ? 1 : 0
  source = "../../modules/route53"

  zone_name = var.route53_zone_name
  alias_records = {
    app = {
      name    = local.app_domain
      target  = module.cloudfront.distribution_domain_name
      zone_id = module.cloudfront.distribution_hosted_zone_id
    }
    downloads = {
      name    = local.downloads_domain
      target  = module.cloudfront_downloads.distribution_domain_name
      zone_id = module.cloudfront_downloads.distribution_hosted_zone_id
    }
    api = {
      name    = local.api_domain
      target  = module.alb.alb_dns_name
      zone_id = module.alb.alb_zone_id
    }
  }
}

module "secrets_manager" {
  source = "../../modules/secrets_manager"

  name_prefix = local.name_prefix
  secret_names = [
    "backend/supabase",
    "backend/nango",
    "backend/finance",
    # Do not manage legacy provider secrets.
    "backend/hybrie",
    "backend/growth",
    "backend/truelayer",
    "backend/plaid",
    "backend/posthog",
    "backend/notification",
    "backend/mail",
    "backend/accounting",
    "backend/billing",
    "backend/engineering",
    "backend/doccli",
    "execution-engine/chat-adapters",
    "frontend/public",
    "apple/signing",
  ]
  secret_values = {
    "backend/supabase" = local.supabase_secret_bootstrap_value
    "backend/engineering" = {
      GITHUB_OAUTH_CLIENT_ID     = "REPLACE_ME"
      GITHUB_OAUTH_CLIENT_SECRET = "REPLACE_ME"
      GITHUB_OAUTH_SCOPES        = "repo,read:org"
      LINEAR_OAUTH_CLIENT_ID     = "REPLACE_ME"
      LINEAR_OAUTH_CLIENT_SECRET = "REPLACE_ME"
      LINEAR_OAUTH_SCOPES        = "read,write"
      NOTION_OAUTH_CLIENT_ID     = "REPLACE_ME"
      NOTION_OAUTH_CLIENT_SECRET = "REPLACE_ME"
    }
    "backend/finance" = {
      ATTIO_OAUTH_CLIENT_ID        = "REPLACE_ME"
      ATTIO_OAUTH_CLIENT_SECRET    = "REPLACE_ME"
      ATTIO_OAUTH_SCOPES           = "offline_access"
      STRIPE_CONNECT_CLIENT_ID     = "REPLACE_ME"
      STRIPE_CONNECT_CLIENT_SECRET = "REPLACE_ME"
      STRIPE_CONNECT_SCOPES        = "read_write"
    }
    "backend/growth" = local.growth_secret_bootstrap_value
    "backend/truelayer" = {
      INTEGRATION_ENCRYPTION_KEY = "REPLACE_ME_BASE64_32_BYTE_FERNET_KEY"
      TRUELAYER_ENV              = "live"
      TRUELAYER_CLIENT_ID        = "REPLACE_ME"
      TRUELAYER_CLIENT_SECRET    = "REPLACE_ME"
      TRUELAYER_REDIRECT_URI     = "https://api.stimulir.com/api/v1/integrations/truelayer/callback"
      TRUELAYER_WEBHOOK_SECRET   = "REPLACE_ME"
    }
    "backend/plaid" = local.plaid_secret_bootstrap_value
    "backend/posthog" = {
      POSTHOG_API_KEY = "REPLACE_ME"
      POSTHOG_HOST    = "https://eu.i.posthog.com"
    }
    "backend/mail" = {
      MAILCLI_TOKEN_ENCRYPTION_KEY = "REPLACE_ME_BASE64_32_BYTE_FERNET_KEY"
      MAILCLI_INTERNAL_API_KEY     = "REPLACE_ME"
      GMAIL_CLIENT_ID              = "REPLACE_ME"
      GMAIL_CLIENT_SECRET          = "REPLACE_ME"
      GMAIL_SCOPE                  = "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send"
      GOOGLE_OAUTH_CLIENT_ID       = "REPLACE_ME"
      GOOGLE_OAUTH_CLIENT_SECRET   = "REPLACE_ME"
      GOOGLE_OAUTH_SCOPES          = "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.events.readonly https://www.googleapis.com/auth/spreadsheets https://www.googleapis.com/auth/spreadsheets.readonly https://www.googleapis.com/auth/documents https://www.googleapis.com/auth/documents.readonly https://www.googleapis.com/auth/drive.file"
      GMAIL_AUTHORIZATION_URL      = "https://accounts.google.com/o/oauth2/v2/auth"
      GMAIL_TOKEN_URL              = "https://oauth2.googleapis.com/token"
      GMAIL_BASE_URL               = "https://gmail.googleapis.com"
      GMAIL_SUBSCRIPTION_TOPIC     = ""
      MICROSOFT_CLIENT_ID          = "REPLACE_ME"
      MICROSOFT_CLIENT_SECRET      = "REPLACE_ME"
      MICROSOFT_SCOPE              = "User.Read Mail.Read Mail.Send offline_access"
      MICROSOFT_AUTHORIZATION_URL  = "https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize"
      MICROSOFT_TOKEN_URL          = "https://login.microsoftonline.com/organizations/oauth2/v2.0/token"
      MICROSOFT_BASE_URL           = "https://graph.microsoft.com"
      MICROSOFT_CLIENT_STATE       = ""
      AWS_SES_REGION               = "eu-west-2"
      AWS_SES_S3_BUCKET_NAME       = "REPLACE_ME"
      AWS_SES_ACCESS_KEY_ID        = "REPLACE_ME"
      AWS_SES_SECRET_ACCESS_KEY    = "REPLACE_ME"
      EMAIL_FORWARD_PREFIX         = "documents"
      EMAIL_FORWARD_DOMAIN         = "REPLACE_ME"
    }
    "backend/accounting" = {
      ACCOUNTINGCLI_INTERNAL_API_KEY     = "REPLACE_ME"
      ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY = "REPLACE_ME_BASE64_32_BYTE_FERNET_KEY"
      XERO_CLIENT_ID                     = "REPLACE_ME"
      XERO_CLIENT_SECRET                 = "REPLACE_ME"
      XERO_SCOPE                         = "openid profile email offline_access accounting.invoices accounting.invoices.read accounting.payments accounting.payments.read accounting.banktransactions accounting.banktransactions.read accounting.settings accounting.settings.read accounting.contacts accounting.contacts.read accounting.attachments accounting.attachments.read"
      XERO_AUTHORIZATION_URL             = "https://login.xero.com/identity/connect/authorize"
      XERO_TOKEN_URL                     = "https://identity.xero.com/connect/token"
      XERO_REVOKE_TOKEN_URL              = "https://identity.xero.com/connect/revocation"
      XERO_BASE_URL                      = "https://api.xero.com"
      QUICKBOOKS_CLIENT_ID               = "REPLACE_ME"
      QUICKBOOKS_CLIENT_SECRET           = "REPLACE_ME"
      QUICKBOOKS_SCOPE                   = "com.intuit.quickbooks.accounting"
      QUICKBOOKS_AUTHORIZATION_URL       = "https://appcenter.intuit.com/connect/oauth2"
      QUICKBOOKS_TOKEN_URL               = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
      QUICKBOOKS_REVOKE_TOKEN_URL        = "https://developer.api.intuit.com/v2/oauth2/tokens/revoke"
      QUICKBOOKS_WEBHOOK_VERIFIER_TOKEN  = "REPLACE_ME"
      FREE_AGENT_CLIENT_ID               = "REPLACE_ME"
      FREE_AGENT_CLIENT_SECRET           = "REPLACE_ME"
      FREE_AGENT_REVOKE_TOKEN_URL        = "https://api.sandbox.freeagent.com/v2/revoke_token"
    }
    "backend/billing" = {
      AUTUMN_SECRET_KEY = "REPLACE_ME"
    }
    "backend/doccli" = {
      DOCCLI_INTERNAL_API_KEY = "REPLACE_ME"
      DOCCLI_VISION_MODEL     = "Qwen/Qwen2.5-VL-72B-Instruct"
    }
  }
  secret_value_updates = {
    "backend/growth" = local.growth_secret_bootstrap_value
  }
  tags = local.tags
}

# This secret existed in AWS before prod Terraform started managing it.
# Import it declaratively so applies adopt the existing secret instead of
# failing with ResourceExistsException during backend rollouts.
import {
  to = module.secrets_manager.aws_secretsmanager_secret.secret["execution-engine/chat-adapters"]
  id = data.aws_secretsmanager_secret.execution_engine_chat_adapters.arn
}

import {
  to = module.secrets_manager.aws_secretsmanager_secret.secret["backend/plaid"]
  id = data.aws_secretsmanager_secret.backend_plaid.arn
}

module "sns" {
  source = "../../modules/sns"

  name                        = "${local.name_prefix}-apns"
  create_platform_application = false
}

module "cloudwatch" {
  source = "../../modules/cloudwatch"

  name_prefix        = local.name_prefix
  service_names      = keys(local.service_definitions)
  log_retention_days = var.ecs_log_retention_days
  tags               = local.tags
}

module "ses" {
  count  = var.enable_ses ? 1 : 0
  source = "../../modules/ses"

  domain                = var.root_domain
  zone_name             = var.route53_zone_name
  zone_id               = var.manage_dns_in_route53 && var.enable_custom_domains ? module.route53[0].zone_id : ""
  manage_dns_in_route53 = var.manage_dns_in_route53
}
