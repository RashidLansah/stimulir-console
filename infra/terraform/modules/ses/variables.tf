variable "domain" {
  type = string
}

variable "zone_id" {
  type    = string
  default = ""
}

variable "zone_name" {
  type    = string
  default = ""
}

variable "manage_dns_in_route53" {
  type    = bool
  default = false
}
