variable "name_prefix" {
  type = string
}

variable "secret_names" {
  type = list(string)
}

variable "secret_values" {
  type    = map(map(string))
  default = {}
}

variable "secret_value_updates" {
  description = "One-time managed secret payload updates. Use for additive JSON key migrations built from the current AWSCURRENT payload."
  type        = map(map(string))
  default     = {}
}

variable "tags" {
  type    = map(string)
  default = {}
}
