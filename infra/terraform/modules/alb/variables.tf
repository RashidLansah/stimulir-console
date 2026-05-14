variable "name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "public_subnet_ids" {
  type = list(string)
}

variable "certificate_arn" {
  type    = string
  default = ""
}

variable "api_health_check_path" {
  type    = string
  default = "/health"
}

variable "api_health_check_matcher" {
  type    = string
  default = "200"
}

variable "api_health_check_interval" {
  type    = number
  default = 30
}

variable "api_health_check_timeout" {
  type    = number
  default = 5
}

variable "api_health_check_healthy_threshold" {
  type    = number
  default = 2
}

variable "api_health_check_unhealthy_threshold" {
  type    = number
  default = 3
}

variable "api_target_group_deregistration_delay" {
  type    = number
  default = 300
}

variable "tags" {
  type    = map(string)
  default = {}
}
