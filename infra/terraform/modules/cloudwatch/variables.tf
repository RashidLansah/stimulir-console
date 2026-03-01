variable "name_prefix" {
  type = string
}

variable "service_names" {
  type = list(string)
}

variable "tags" {
  type    = map(string)
  default = {}
}

variable "log_retention_days" {
  type    = number
  default = 30
}
