resource "aws_sns_platform_application" "apns" {
  count = var.create_platform_application ? 1 : 0

  name                     = var.name
  platform                 = var.platform
  platform_principal       = var.platform_principal
  platform_credential      = var.platform_credential
  apple_platform_team_id   = var.apple_platform_team_id
  apple_platform_bundle_id = var.apple_platform_bundle_id
}
