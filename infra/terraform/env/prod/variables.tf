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
  default = true
}

variable "enable_downloads_alias" {
  type    = bool
  default = true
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
  default = "ghcr.io/tosi-n/accountingcli:v0.1.2"
}

variable "accountingcli_worker_image" {
  type    = string
  default = "ghcr.io/tosi-n/accountingcli:v0.1.2-worker"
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
  default = "ghcr.io/tosi-n/mailcli:v0.1.3"
}

variable "environment" {
  type    = string
  default = "prod"
}

variable "vpc_cidr" {
  type    = string
  default = "10.32.0.0/16"
}

variable "public_subnet_cidrs" {
  type    = list(string)
  default = ["10.32.1.0/24", "10.32.2.0/24"]
}

variable "private_subnet_cidrs" {
  type    = list(string)
  default = ["10.32.11.0/24", "10.32.12.0/24"]
}

variable "enable_nat_gateway" {
  type    = bool
  default = true
}

variable "nat_gateway_mode" {
  type    = string
  default = "single"

  validation {
    condition     = contains(["single", "per_az"], var.nat_gateway_mode)
    error_message = "nat_gateway_mode must be one of: single, per_az."
  }
}

variable "enable_vpc_endpoints" {
  type    = bool
  default = true
}

variable "ecs_log_retention_days" {
  type    = number
  default = 14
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
  default = 0
}

variable "worker_bookkeeper_desired_count" {
  type    = number
  default = 0
}

variable "worker_growth_desired_count" {
  type    = number
  default = 0
}

variable "scheduler_desired_count" {
  type    = number
  default = 0
}

variable "sandbox_agent_desired_count" {
  type    = number
  default = 0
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

variable "execution_engine_enable_tool_sidecars" {
  type    = bool
  default = false
}

variable "accountingcli_api_desired_count" {
  type    = number
  default = 0
}

variable "accountingcli_worker_desired_count" {
  type    = number
  default = 0
}

variable "doccli_api_desired_count" {
  type    = number
  default = 0
}

variable "doccli_worker_desired_count" {
  type    = number
  default = 0
}

variable "mailcli_api_desired_count" {
  type    = number
  default = 0
}

variable "quickbooks_env" {
  type    = string
  default = "production"
}

variable "quickbooks_base_url" {
  type    = string
  default = "https://quickbooks.api.intuit.com"
}

variable "free_agent_authorization_url" {
  type    = string
  default = "https://api.freeagent.com/v2/approve_app"
}

variable "free_agent_token_url" {
  type    = string
  default = "https://api.freeagent.com/v2/token_endpoint"
}

variable "free_agent_base_url" {
  type    = string
  default = "https://api.freeagent.com"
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

variable "enable_agent_ping" {
  type    = bool
  default = true
}

variable "agent_ping_token" {
  type    = string
  default = ""
}
