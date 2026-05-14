resource "aws_ecs_cluster" "this" {
  name = var.cluster_name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = merge(var.tags, {
    Name = var.cluster_name
  })
}

resource "aws_security_group" "ecs_services" {
  name        = "${var.cluster_name}-services"
  description = "ECS service security group"
  vpc_id      = var.vpc_id

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(var.tags, {
    Name = "${var.cluster_name}-services"
  })
}

locals {
  enable_service_discovery = var.service_discovery_namespace_name != null && trimspace(var.service_discovery_namespace_name) != ""
  service_container_defs = {
    for service_name, service in var.service_definitions :
    service_name => jsondecode(
      lookup(service, "containers", null) != null ? jsonencode(service.containers) : jsonencode([
        {
          name        = service_name
          image       = service.image
          command     = lookup(service, "command", null)
          environment = lookup(service, "environment", {})
          secrets     = lookup(service, "secrets", {})
          port_mappings = (
            lookup(service, "port_mappings", null) != null ? service.port_mappings : (
              lookup(service, "ports", null) != null ? [
                for p in service.ports : {
                  containerPort = p
                  protocol      = "tcp"
                }
                ] : (
                lookup(service, "port", null) == null ? [] : [
                  {
                    containerPort = service.port
                    protocol      = "tcp"
                  }
                ]
              )
            )
          )
        }
      ])
    )
  }
  service_discovery_services = {
    for service_name, service in var.service_definitions :
    service_name => service
    if local.enable_service_discovery && lookup(service, "port", null) != null
  }
  autoscaling_services = {
    for service_name, service in var.service_definitions :
    service_name => lookup(service, "autoscaling", null)
    if lookup(service, "autoscaling", null) != null
  }
  autoscaling_cpu_services = {
    for service_name, cfg in local.autoscaling_services :
    service_name => cfg
    if lookup(cfg, "cpu_target", null) != null
  }
  autoscaling_memory_services = {
    for service_name, cfg in local.autoscaling_services :
    service_name => cfg
    if lookup(cfg, "memory_target", null) != null
  }
}

resource "aws_service_discovery_private_dns_namespace" "this" {
  count = local.enable_service_discovery ? 1 : 0

  name = var.service_discovery_namespace_name
  vpc  = var.vpc_id

  tags = merge(var.tags, {
    Name = "${var.cluster_name}-namespace"
  })
}

resource "aws_service_discovery_service" "service" {
  for_each = local.service_discovery_services

  name = each.key

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.this[0].id

    dns_records {
      ttl  = 10
      type = "A"
    }

    routing_policy = "MULTIVALUE"
  }

  tags = merge(var.tags, {
    Name = each.key
  })
}

resource "aws_ecs_task_definition" "service" {
  for_each = var.service_definitions

  family                   = each.key
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = tostring(lookup(each.value, "cpu", 512))
  memory                   = tostring(lookup(each.value, "memory", 1024))
  execution_role_arn       = var.execution_role_arn
  task_role_arn            = var.task_role_arn

  dynamic "ephemeral_storage" {
    for_each = lookup(each.value, "ephemeral_storage_gib", null) == null ? [] : [lookup(each.value, "ephemeral_storage_gib", 21)]

    content {
      size_in_gib = ephemeral_storage.value
    }
  }

  container_definitions = jsonencode([
    for container in local.service_container_defs[each.key] : merge(
      {
        name      = lookup(container, "name", each.key)
        image     = container.image
        essential = lookup(container, "essential", true)
        command   = lookup(container, "command", null)
        environment = [for k, v in lookup(container, "environment", {}) : {
          name  = k
          value = v
        }]
        # Drop empty secrets to support incremental imports/migrations where not all
        # Secrets Manager resources have been imported into state yet.
        secrets = [
          for k, v in lookup(container, "secrets", {}) : {
            name      = k
            valueFrom = v
          }
          if v != null && trimspace(tostring(v)) != ""
        ]
        portMappings = lookup(container, "port_mappings", [])
        stopTimeout  = lookup(container, "stop_timeout", 60)
        logConfiguration = {
          logDriver = "awslogs"
          options = {
            awslogs-group         = "/ecs/${var.cluster_name}/${each.key}"
            awslogs-region        = data.aws_region.current.region
            awslogs-stream-prefix = "ecs"
          }
        }
      },
      lookup(container, "health_check", null) == null ? {} : {
        healthCheck = lookup(container, "health_check", null)
      }
    )
  ])

  tags = merge(var.tags, {
    Name = each.key
  })
}

resource "aws_cloudwatch_log_group" "service" {
  for_each = var.service_definitions

  name              = "/ecs/${var.cluster_name}/${each.key}"
  retention_in_days = var.log_retention_days

  tags = var.tags
}

resource "aws_ecs_service" "service" {
  for_each = var.service_definitions

  name                              = each.key
  cluster                           = aws_ecs_cluster.this.id
  task_definition                   = aws_ecs_task_definition.service[each.key].arn
  desired_count                     = lookup(each.value, "desired_count", 1)
  launch_type                       = "FARGATE"
  enable_execute_command            = lookup(each.value, "enable_execute_command", false)
  health_check_grace_period_seconds = lookup(each.value, "health_check_grace_period_seconds", null)

  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.ecs_services.id]
    assign_public_ip = false
  }

  # Ensure API (load-balanced) deployments are zero-downtime even at desired_count=1.
  deployment_minimum_healthy_percent = lookup(
    each.value,
    "deployment_minimum_healthy_percent",
    lookup(each.value, "target_group_arn", null) == null && lookup(each.value, "load_balancers", null) == null ? 50 : 100
  )
  deployment_maximum_percent = lookup(each.value, "deployment_maximum_percent", 200)

  dynamic "deployment_circuit_breaker" {
    for_each = lookup(each.value, "deployment_circuit_breaker", null) == null ? [] : [lookup(each.value, "deployment_circuit_breaker", null)]
    content {
      enable   = lookup(deployment_circuit_breaker.value, "enable", true)
      rollback = lookup(deployment_circuit_breaker.value, "rollback", true)
    }
  }

  dynamic "load_balancer" {
    for_each = lookup(each.value, "load_balancers", null) != null ? each.value.load_balancers : (
      lookup(each.value, "target_group_arn", null) == null ? [] : [
        {
          target_group_arn = each.value.target_group_arn
          container_port   = lookup(each.value, "container_port", each.value.port)
        }
      ]
    )
    content {
      target_group_arn = load_balancer.value.target_group_arn
      container_name   = lookup(load_balancer.value, "container_name", each.key)
      container_port   = load_balancer.value.container_port
    }
  }

  dynamic "service_registries" {
    for_each = contains(keys(local.service_discovery_services), each.key) ? [1] : []
    content {
      registry_arn = aws_service_discovery_service.service[each.key].arn
    }
  }

  tags = merge(var.tags, {
    Name = each.key
  })
}

resource "aws_appautoscaling_target" "ecs_service" {
  for_each = local.autoscaling_services

  max_capacity       = lookup(each.value, "max_capacity", 2)
  min_capacity       = lookup(each.value, "min_capacity", 1)
  resource_id        = "service/${aws_ecs_cluster.this.name}/${aws_ecs_service.service[each.key].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"
}

resource "aws_appautoscaling_policy" "cpu_target" {
  for_each = local.autoscaling_cpu_services

  name               = "${each.key}-cpu-target"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.ecs_service[each.key].resource_id
  scalable_dimension = aws_appautoscaling_target.ecs_service[each.key].scalable_dimension
  service_namespace  = aws_appautoscaling_target.ecs_service[each.key].service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
    target_value       = lookup(each.value, "cpu_target", 60)
    scale_in_cooldown  = lookup(each.value, "scale_in_cooldown", 120)
    scale_out_cooldown = lookup(each.value, "scale_out_cooldown", 60)
  }
}

resource "aws_appautoscaling_policy" "memory_target" {
  for_each = local.autoscaling_memory_services

  name               = "${each.key}-memory-target"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.ecs_service[each.key].resource_id
  scalable_dimension = aws_appautoscaling_target.ecs_service[each.key].scalable_dimension
  service_namespace  = aws_appautoscaling_target.ecs_service[each.key].service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageMemoryUtilization"
    }
    target_value       = lookup(each.value, "memory_target", 70)
    scale_in_cooldown  = lookup(each.value, "scale_in_cooldown", 120)
    scale_out_cooldown = lookup(each.value, "scale_out_cooldown", 60)
  }
}

data "aws_region" "current" {}
