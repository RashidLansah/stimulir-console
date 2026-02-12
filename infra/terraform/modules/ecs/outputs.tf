output "cluster_name" {
  value = aws_ecs_cluster.this.name
}

output "cluster_arn" {
  value = aws_ecs_cluster.this.arn
}

output "service_security_group_id" {
  value = aws_security_group.ecs_services.id
}

output "service_names" {
  value = keys(aws_ecs_service.service)
}

output "service_discovery_namespace_name" {
  value = length(aws_service_discovery_private_dns_namespace.this) > 0 ? aws_service_discovery_private_dns_namespace.this[0].name : null
}
