output "platform_application_arn" {
  value = length(aws_sns_platform_application.apns) > 0 ? aws_sns_platform_application.apns[0].arn : null
}
