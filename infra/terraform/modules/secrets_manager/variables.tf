variable "name_prefix" {
  type = string
}

variable "secret_names" {
  type = list(string)
}

variable "tags" {
  type    = map(string)
  default = {}
}
