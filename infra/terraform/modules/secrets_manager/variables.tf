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

variable "tags" {
  type    = map(string)
  default = {}
}
