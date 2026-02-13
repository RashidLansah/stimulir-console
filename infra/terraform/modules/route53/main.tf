data "aws_route53_zone" "primary" {
  name         = var.zone_name
  private_zone = false
}

resource "aws_route53_record" "alias" {
  for_each = var.alias_records

  zone_id = data.aws_route53_zone.primary.zone_id
  name    = each.value.name
  type    = "A"

  alias {
    name                   = each.value.target
    zone_id                = each.value.zone_id
    evaluate_target_health = false
  }
}
