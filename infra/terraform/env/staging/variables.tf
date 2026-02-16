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

variable "choreo_image" {
  type    = string
  default = ""
}

variable "agent_ping_image" {
  type    = string
  default = ""
}

variable "hybrie_image" {
  type    = string
  default = ""
}

variable "environment" {
  type    = string
  default = "staging"
}

variable "vpc_cidr" {
  type    = string
  default = "10.31.0.0/16"
}

variable "public_subnet_cidrs" {
  type    = list(string)
  default = ["10.31.1.0/24", "10.31.2.0/24"]
}

variable "private_subnet_cidrs" {
  type    = list(string)
  default = ["10.31.11.0/24", "10.31.12.0/24"]
}

variable "service_discovery_namespace" {
  type    = string
  default = ""
}

variable "api_desired_count" {
  type    = number
  default = 2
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

variable "sandbox_agent_desired_count" {
  type    = number
  default = 1
}

variable "choreo_desired_count" {
  type    = number
  default = 1
}

variable "agent_ping_desired_count" {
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
