variable "name" {
  type = string
}

variable "create_platform_application" {
  type    = bool
  default = false
}

variable "platform" {
  type    = string
  default = "APNS"
}

variable "platform_principal" {
  type    = string
  default = ""
}

variable "platform_credential" {
  type      = string
  default   = ""
  sensitive = true
}

variable "apple_platform_team_id" {
  type    = string
  default = ""
}

variable "apple_platform_bundle_id" {
  type    = string
  default = ""
}
