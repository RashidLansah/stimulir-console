variable "zone_name" {
  type = string
}

variable "alias_records" {
  type = map(object({
    name    = string
    target  = string
    zone_id = string
  }))
}
