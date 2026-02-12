resource "aws_secretsmanager_secret" "secret" {
  for_each = toset(var.secret_names)

  name = "${var.name_prefix}/${each.value}"

  tags = merge(var.tags, {
    Name = "${var.name_prefix}-${each.value}"
  })
}
