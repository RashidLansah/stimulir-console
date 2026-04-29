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

resource "aws_secretsmanager_secret_version" "managed_update" {
  for_each = var.secret_value_updates

  secret_id     = aws_secretsmanager_secret.secret[each.key].id
  secret_string = jsonencode(each.value)

  # Additive JSON-key migrations are built from AWSCURRENT plus missing
  # placeholders. Ignore later value/stage drift so operator-managed values in
  # AWS Secrets Manager remain the source of truth after the migration runs.
  lifecycle {
    ignore_changes  = [secret_string, version_stages]
    prevent_destroy = true
  }

  depends_on = [aws_secretsmanager_secret_version.placeholder]
}
