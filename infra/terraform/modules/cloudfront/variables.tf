variable "name" {
  type = string
}

variable "aliases" {
  type    = list(string)
  default = []
}

variable "certificate_arn" {
  type    = string
  default = ""
}

variable "default_root_object" {
  type    = string
  default = "index.html"
}

variable "spa_fallback" {
  type    = bool
  default = true
}

variable "web_bucket_regional_domain_name" {
  type = string
}

variable "tags" {
  type    = map(string)
  default = {}
}
