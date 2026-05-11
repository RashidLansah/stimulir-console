variable "aws_region" {
  type    = string
  default = "eu-west-2"
}

variable "root_domain" {
  type    = string
  default = "stimulir.com"
}

variable "route53_zone_name" {
  type    = string
  default = "stimulir.com"
}

variable "manage_dns_in_route53" {
  type    = bool
  default = false
}

variable "enable_custom_domains" {
  type    = bool
  default = false
}

variable "enable_downloads_alias" {
  type    = bool
  default = false
}

variable "manage_certificates_in_terraform" {
  type    = bool
  default = true
}

variable "wait_for_certificate_validation" {
  type    = bool
  default = false
}

variable "enable_ses" {
  type    = bool
  default = true
}

variable "api_certificate_arn" {
  type    = string
  default = ""
}

variable "cloudfront_certificate_arn" {
  type    = string
  default = ""
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "release_version" {
  type    = string
  default = ""
}

variable "release_commit" {
  type    = string
  default = ""
}

variable "business_integration_secret_prefix" {
  type    = string
  default = "business-integrations"
}

variable "choreo_image" {
  type    = string
  default = ""
}

variable "hybrie_image" {
  type    = string
  default = ""
}

variable "accountingcli_api_image" {
  type    = string
  default = "ghcr.io/tosi-n/accountingcli:v0.1.15"
}

variable "accountingcli_worker_image" {
  type    = string
  default = "ghcr.io/tosi-n/accountingcli:v0.1.15-worker"
}

variable "doccli_api_image" {
  type    = string
  default = "ghcr.io/tosi-n/doccli:v0.1.2"
}

variable "doccli_worker_image" {
  type    = string
  default = "ghcr.io/tosi-n/doccli:v0.1.2-worker"
}

variable "mailcli_api_image" {
  type    = string
  default = "ghcr.io/tosi-n/mailcli:v0.1.13"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "vpc_cidr" {
  type    = string
  default = "10.30.0.0/16"
}

variable "public_subnet_cidrs" {
  type    = list(string)
  default = ["10.30.1.0/24", "10.30.2.0/24"]
}

variable "private_subnet_cidrs" {
  type    = list(string)
  default = ["10.30.11.0/24", "10.30.12.0/24"]
}

variable "service_discovery_namespace" {
  type    = string
  default = ""
}

variable "api_desired_count" {
  type    = number
  default = 1
}

variable "worker_research_desired_count" {
  type    = number
  default = 1
}

variable "worker_bookkeeper_desired_count" {
  type    = number
  default = 1
}

variable "worker_growth_desired_count" {
  type    = number
  default = 1
}

variable "scheduler_desired_count" {
  type    = number
  default = 1
}

variable "code_runtime_desired_count" {
  description = "Deprecated. Code execution now runs in the backend-embedded Agent OS runtime."
  type        = number
  default     = 0
}

variable "choreo_desired_count" {
  type    = number
  default = 1
}

variable "hybrie_desired_count" {
  type    = number
  default = 1
}

variable "agent_auth_desired_count" {
  type    = number
  default = 1
}

variable "growth_browser_service_desired_count" {
  type    = number
  default = 1
}

variable "agent_browser_service_desired_count" {
  type    = number
  default = 1
}

variable "bookkeeper_browser_service_desired_count" {
  type    = number
  default = 1
}

variable "research_browser_service_desired_count" {
  type    = number
  default = 1
}

variable "execution_engine_desired_count" {
  type    = number
  default = 1
}

variable "accountingcli_api_desired_count" {
  type    = number
  default = 1
}

variable "accountingcli_worker_desired_count" {
  type    = number
  default = 1
}

variable "doccli_api_desired_count" {
  type    = number
  default = 1
}

variable "doccli_worker_desired_count" {
  type    = number
  default = 1
}

variable "mailcli_api_desired_count" {
  type    = number
  default = 1
}

variable "quickbooks_env" {
  type    = string
  default = "sandbox"
}

variable "quickbooks_base_url" {
  type    = string
  default = "https://sandbox-quickbooks.api.intuit.com"
}

variable "free_agent_authorization_url" {
  type    = string
  default = "https://api.sandbox.freeagent.com/v2/approve_app"
}

variable "free_agent_token_url" {
  type    = string
  default = "https://api.sandbox.freeagent.com/v2/token_endpoint"
}

variable "free_agent_base_url" {
  type    = string
  default = "https://api.sandbox.freeagent.com"
}

variable "enable_choreo" {
  type    = bool
  default = true
}

variable "enable_bookkeeper_worker" {
  type    = bool
  default = true
}

variable "enable_growth_worker" {
  type    = bool
  default = true
}

variable "enable_experiment_scheduler" {
  type    = bool
  default = false
}

variable "enable_truelayer_sync_scheduler" {
  type    = bool
  default = false
}

variable "enable_plaid_sync_scheduler" {
  type    = bool
  default = false
}

variable "enable_truelayer_consent_reminder" {
  type    = bool
  default = true
}

variable "enable_agent_ping" {
  type    = bool
  default = true
}

variable "agent_ping_token" {
  type    = string
  default = ""
}
