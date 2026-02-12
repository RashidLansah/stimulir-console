output "ses_domain_identity_arn" {
  value = aws_ses_domain_identity.this.arn
}

output "domain_verification_record" {
  value = {
    name  = "_amazonses.${var.domain}"
    type  = "TXT"
    value = aws_ses_domain_identity.this.verification_token
  }
}

output "dkim_records" {
  value = [
    for token in aws_ses_domain_dkim.this.dkim_tokens : {
      name  = "${token}._domainkey.${var.domain}"
      type  = "CNAME"
      value = "${token}.dkim.amazonses.com"
    }
  ]
}
