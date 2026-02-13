data "aws_route53_zone" "primary" {
  count = var.manage_dns_in_route53 && var.zone_id == "" ? 1 : 0

  name         = var.zone_name
  private_zone = false
}

locals {
  effective_zone_id = var.zone_id != "" ? var.zone_id : (
    var.manage_dns_in_route53 ? data.aws_route53_zone.primary[0].zone_id : ""
  )
}

resource "aws_ses_domain_identity" "this" {
  domain = var.domain
}

resource "aws_route53_record" "verification" {
  count = var.manage_dns_in_route53 ? 1 : 0

  zone_id = local.effective_zone_id
  name    = "_amazonses.${var.domain}"
  type    = "TXT"
  ttl     = 300
  records = [aws_ses_domain_identity.this.verification_token]
}

resource "aws_ses_domain_dkim" "this" {
  domain = aws_ses_domain_identity.this.domain
}

resource "aws_route53_record" "dkim" {
  count = var.manage_dns_in_route53 ? 3 : 0

  zone_id = local.effective_zone_id
  name    = "${aws_ses_domain_dkim.this.dkim_tokens[count.index]}._domainkey.${var.domain}"
  type    = "CNAME"
  ttl     = 300
  records = ["${aws_ses_domain_dkim.this.dkim_tokens[count.index]}.dkim.amazonses.com"]
}
