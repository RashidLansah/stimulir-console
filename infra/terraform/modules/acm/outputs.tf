output "certificate_arn" {
  value = aws_acm_certificate.this.arn
}

output "validated_certificate_arn" {
  value = var.wait_for_validation ? aws_acm_certificate_validation.this[0].certificate_arn : null
}

output "dns_validation_records" {
  value = [
    for dvo in aws_acm_certificate.this.domain_validation_options : {
      domain = dvo.domain_name
      name   = dvo.resource_record_name
      type   = dvo.resource_record_type
      value  = dvo.resource_record_value
    }
  ]
}
