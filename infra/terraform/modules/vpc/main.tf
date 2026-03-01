locals {
  public_subnet_map  = { for idx, cidr in var.public_subnet_cidrs : tostring(idx) => cidr }
  private_subnet_map = { for idx, cidr in var.private_subnet_cidrs : tostring(idx) => cidr }

  nat_gateway_keys = (
    var.enable_nat_gateway ? (
      var.nat_gateway_mode == "per_az" ? sort(keys(local.public_subnet_map)) : ["shared"]
    ) : []
  )

  private_route_table_keys = (
    var.nat_gateway_mode == "per_az" ? sort(keys(local.private_subnet_map)) : ["shared"]
  )
}

moved {
  from = aws_eip.nat[0]
  to   = aws_eip.nat["shared"]
}

moved {
  from = aws_nat_gateway.this[0]
  to   = aws_nat_gateway.this["shared"]
}

moved {
  from = aws_route_table.private[0]
  to   = aws_route_table.private["shared"]
}

resource "aws_vpc" "this" {
  cidr_block           = var.cidr_block
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = merge(var.tags, {
    Name = "${var.name}-vpc"
  })
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id

  tags = merge(var.tags, {
    Name = "${var.name}-igw"
  })
}

resource "aws_subnet" "public" {
  for_each = local.public_subnet_map

  vpc_id                  = aws_vpc.this.id
  cidr_block              = each.value
  availability_zone       = var.azs[tonumber(each.key)]
  map_public_ip_on_launch = true

  tags = merge(var.tags, {
    Name = "${var.name}-public-${each.key}"
    Tier = "public"
  })
}

resource "aws_subnet" "private" {
  for_each = local.private_subnet_map

  vpc_id            = aws_vpc.this.id
  cidr_block        = each.value
  availability_zone = var.azs[tonumber(each.key)]

  tags = merge(var.tags, {
    Name = "${var.name}-private-${each.key}"
    Tier = "private"
  })
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this.id
  }

  tags = merge(var.tags, {
    Name = "${var.name}-public-rt"
  })
}

resource "aws_route_table_association" "public" {
  for_each = local.public_subnet_map

  subnet_id      = aws_subnet.public[each.key].id
  route_table_id = aws_route_table.public.id
}

resource "aws_eip" "nat" {
  for_each = toset(local.nat_gateway_keys)

  domain = "vpc"

  tags = merge(var.tags, {
    Name = each.key == "shared" ? "${var.name}-nat-eip" : "${var.name}-nat-eip-${each.key}"
  })
}

resource "aws_nat_gateway" "this" {
  for_each = toset(local.nat_gateway_keys)

  allocation_id = aws_eip.nat[each.key].id
  subnet_id = each.key == "shared" ? aws_subnet.public[sort(keys(local.public_subnet_map))[0]].id : aws_subnet.public[each.key].id

  tags = merge(var.tags, {
    Name = each.key == "shared" ? "${var.name}-nat" : "${var.name}-nat-${each.key}"
  })

  depends_on = [aws_internet_gateway.this]
}

resource "aws_route_table" "private" {
  for_each = toset(local.private_route_table_keys)

  vpc_id = aws_vpc.this.id

  dynamic "route" {
    for_each = var.enable_nat_gateway ? [1] : []

    content {
      cidr_block = "0.0.0.0/0"
      nat_gateway_id = (
        var.nat_gateway_mode == "per_az"
        ? aws_nat_gateway.this[each.key].id
        : aws_nat_gateway.this["shared"].id
      )
    }
  }

  tags = merge(var.tags, {
    Name = each.key == "shared" ? "${var.name}-private-rt" : "${var.name}-private-rt-${each.key}"
  })
}

resource "aws_route_table_association" "private" {
  for_each = local.private_subnet_map

  subnet_id      = aws_subnet.private[each.key].id
  route_table_id = (
    var.nat_gateway_mode == "per_az"
    ? aws_route_table.private[each.key].id
    : aws_route_table.private["shared"].id
  )
}
