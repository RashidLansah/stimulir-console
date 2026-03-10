output "region" {
  value = var.aws_region
}

output "api_domain" {
  value = "api.${var.root_domain}"
}

output "app_domain" {
  value = local.app_domain
}

output "console_domain" {
  value = local.app_domain
}

output "downloads_domain" {
  value = "downloads.${var.root_domain}"
}

output "cloudfront_distribution_domain_name" {
  value = module.cloudfront.distribution_domain_name
}

output "api_alb_dns_name" {
  value = module.alb.alb_dns_name
}

output "api_certificate_arn_effective" {
  value = local.api_certificate_arn_effective
}

output "cloudfront_certificate_arn_effective" {
  value = local.cloudfront_certificate_arn_effective
}

output "api_certificate_dns_validation_records" {
  value = length(module.acm_api) > 0 ? module.acm_api[0].dns_validation_records : []
}

output "cloudfront_certificate_dns_validation_records" {
  value = length(module.acm_cloudfront) > 0 ? module.acm_cloudfront[0].dns_validation_records : []
}

output "external_dns_records" {
  value = {
    console = {
      name   = local.app_domain
      type   = "CNAME"
      target = module.cloudfront.distribution_domain_name
    }
    downloads = {
      name   = "downloads.${var.root_domain}"
      type   = "CNAME"
      target = module.cloudfront_downloads.distribution_domain_name
    }
    api = {
      name   = "api.${var.root_domain}"
      type   = "CNAME"
      target = module.alb.alb_dns_name
    }
  }
}

output "ses_dns_records" {
  value = var.enable_ses ? {
    verification = module.ses[0].domain_verification_record
    dkim         = module.ses[0].dkim_records
  } : null
}

output "ecs_cluster" {
  value = module.ecs.cluster_name
}

output "service_discovery_namespace" {
  value = module.ecs.service_discovery_namespace_name
}

output "internal_service_urls" {
  value = {
    sandbox_agent     = local.sandbox_agent_internal_url
    choreo            = local.choreo_internal_url
    execution_engine  = local.execution_engine_internal_url
    execution_browser = local.execution_engine_browser_url
    agent_ping        = local.execution_engine_agent_ping_url
    mailcli           = local.execution_engine_mailcli_url
    accountingcli     = local.execution_engine_accounting_url
    doccli            = local.execution_engine_doccli_url
  }
}

output "vpc_endpoint_ids" {
  value = {
    interface = { for svc, ep in aws_vpc_endpoint.interface : svc => ep.id }
    s3        = try(one(aws_vpc_endpoint.s3_gateway[*].id), null)
  }
}

output "ecr_repository_urls" {
  value = module.ecr.repository_urls
}

output "sns_apns_platform_application_arn" {
  value = module.sns.platform_application_arn
}

output "secrets_manager_secret_arns" {
  value = module.secrets_manager.secret_arns
}

output "finance_secret_name" {
  value = "${local.name_prefix}/backend/finance"
}

output "finance_secret_arn" {
  value = try(module.secrets_manager.secret_arns["backend/finance"], null)
}

output "business_integration_secret_prefix" {
  value = "${local.name_prefix}/${var.business_integration_secret_prefix}"
}

output "mail_secret_arn" {
  value = try(module.secrets_manager.secret_arns["backend/mail"], null)
}
