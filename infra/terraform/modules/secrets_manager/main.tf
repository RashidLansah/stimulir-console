resource "aws_secretsmanager_secret" "secret" {
  for_each = toset(var.secret_names)

  name = "${var.name_prefix}/${each.value}"

  tags = merge(var.tags, {
    Name = "${var.name_prefix}-${each.value}"
  })
}

resource "aws_secretsmanager_secret_version" "placeholder" {
  for_each = var.secret_values

  secret_id     = aws_secretsmanager_secret.secret[each.key].id
  secret_string = jsonencode(each.value)

  # Placeholders are bootstrap-only. Operators can update values in AWS
  # without Terraform forcing rollbacks on subsequent applies.
  lifecycle {
    ignore_changes = [secret_string]
    # Guard against accidental recreation/replacement of managed versions.
    prevent_destroy = true
  }
}
