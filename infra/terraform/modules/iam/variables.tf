variable "name_prefix" {
  type = string
}

variable "tags" {
  type    = map(string)
  default = {}
}

variable "agent_os_workspace_bucket_arn" {
  description = "Optional S3 bucket ARN for backend-embedded Agent OS workspace storage."
  type        = string
  default     = ""
}
