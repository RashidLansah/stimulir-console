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
  service_discovery_services = {
    for service_name, service in var.service_definitions :
    service_name => service
    if local.enable_service_discovery && lookup(service, "port", null) != null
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

  container_definitions = jsonencode([
    {
      name      = each.key
      image     = each.value.image
      essential = true
      command   = lookup(each.value, "command", null)
      environment = [for k, v in lookup(each.value, "environment", {}) : {
        name  = k
        value = v
      }]
      # Drop empty secrets to support incremental imports/migrations where not all
      # Secrets Manager resources have been imported into state yet.
      secrets = [
        for k, v in lookup(each.value, "secrets", {}) : {
          name      = k
          valueFrom = v
        }
        if v != null && trimspace(tostring(v)) != ""
      ]
      # Allow single-port services (port) and multi-port services (port_mappings/ports).
      portMappings = (
        lookup(each.value, "port_mappings", null) != null ? each.value.port_mappings : (
          lookup(each.value, "ports", null) != null ? [
            for p in each.value.ports : {
              containerPort = p
              protocol      = "tcp"
            }
            ] : (
            lookup(each.value, "port", null) == null ? [] : [
              {
                containerPort = each.value.port
                protocol      = "tcp"
              }
            ]
          )
        )
      )
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = "/ecs/${var.cluster_name}/${each.key}"
          awslogs-region        = data.aws_region.current.region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])

  tags = merge(var.tags, {
    Name = each.key
  })
}

resource "aws_cloudwatch_log_group" "service" {
  for_each = var.service_definitions

  name              = "/ecs/${var.cluster_name}/${each.key}"
  retention_in_days = 30

  tags = var.tags
}

resource "aws_ecs_service" "service" {
  for_each = var.service_definitions

  name                              = each.key
  cluster                           = aws_ecs_cluster.this.id
  task_definition                   = aws_ecs_task_definition.service[each.key].arn
  desired_count                     = lookup(each.value, "desired_count", 1)
  launch_type                       = "FARGATE"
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
      container_name   = each.key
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

data "aws_region" "current" {}
