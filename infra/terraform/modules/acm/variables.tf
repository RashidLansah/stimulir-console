variable "domain_name" {
  type = string
}

variable "subject_alternative_names" {
  type    = list(string)
  default = []
}

variable "zone_name" {
  type    = string
  default = ""
}

variable "manage_dns_in_route53" {
  type    = bool
  default = false
}

variable "wait_for_validation" {
  type    = bool
  default = false
}

variable "tags" {
  type    = map(string)
  default = {}
}
