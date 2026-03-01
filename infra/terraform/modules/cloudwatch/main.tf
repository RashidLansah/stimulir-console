resource "aws_cloudwatch_log_group" "service" {
  for_each = toset(var.service_names)

  name              = "/stimulir/${var.name_prefix}/${each.value}"
  retention_in_days = var.log_retention_days

  tags = var.tags
}
