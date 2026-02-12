output "distribution_id" {
  value = aws_cloudfront_distribution.web.id
}

output "distribution_arn" {
  value = aws_cloudfront_distribution.web.arn
}

output "distribution_domain_name" {
  value = aws_cloudfront_distribution.web.domain_name
}

output "distribution_hosted_zone_id" {
  value = aws_cloudfront_distribution.web.hosted_zone_id
}
