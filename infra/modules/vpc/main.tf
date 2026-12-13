variable "name" { type = string }
variable "api_cidrs" { type = list(string) }

locals {
  zones = { a = "10.10.1.0/24", b = "10.10.2.0/24", d = "10.10.3.0/24" }
}

resource "yandex_vpc_network" "this" { name = "${var.name}-net" }

resource "yandex_vpc_subnet" "public" {
  name           = "${var.name}-public"
  zone           = "ru-central1-a"
  network_id     = yandex_vpc_network.this.id
  v4_cidr_blocks = ["10.10.0.0/24"]
}

resource "yandex_vpc_gateway" "nat" {
  name = "${var.name}-nat"
  shared_egress_gateway {}
}

resource "yandex_vpc_route_table" "private" {
  network_id = yandex_vpc_network.this.id
  static_route {
    destination_prefix = "0.0.0.0/0"
    gateway_id         = yandex_vpc_gateway.nat.id
  }
}

resource "yandex_vpc_subnet" "private" {
  for_each       = local.zones
  name           = "${var.name}-private-${each.key}"
  zone           = "ru-central1-${each.key}"
  network_id     = yandex_vpc_network.this.id
  v4_cidr_blocks = [each.value]
  route_table_id = yandex_vpc_route_table.private.id
}

resource "yandex_vpc_security_group" "alb" {
  name       = "${var.name}-alb"
  network_id = yandex_vpc_network.this.id
  ingress {
    protocol       = "TCP"
    port           = 80
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    description    = "ALB health checks"
    protocol       = "TCP"
    port           = 30080
    v4_cidr_blocks = ["198.18.235.0/24", "198.18.248.0/24"]
  }
  egress {
    protocol       = "ANY"
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "yandex_vpc_security_group" "k8s" {
  name       = "${var.name}-k8s"
  network_id = yandex_vpc_network.this.id
  ingress {
    protocol          = "ANY"
    predefined_target = "self_security_group"
    from_port         = 0
    to_port           = 65535
  }
  ingress {
    protocol          = "TCP"
    predefined_target = "loadbalancer_healthchecks"
    from_port         = 0
    to_port           = 65535
  }
  ingress {
    description       = "traffic from ALB"
    protocol          = "TCP"
    security_group_id = yandex_vpc_security_group.alb.id
    from_port         = 10000
    to_port           = 32767
  }
  ingress {
    description    = "pods and services"
    protocol       = "ANY"
    v4_cidr_blocks = ["10.112.0.0/16", "10.96.0.0/16"]
    from_port      = 0
    to_port        = 65535
  }
  ingress {
    protocol       = "ICMP"
    v4_cidr_blocks = ["10.0.0.0/8"]
  }
  dynamic "ingress" {
    for_each = [443, 6443]
    content {
      description    = "Kubernetes API"
      protocol       = "TCP"
      port           = ingress.value
      v4_cidr_blocks = var.api_cidrs
    }
  }
  egress {
    protocol       = "ANY"
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "yandex_vpc_security_group" "db" {
  name       = "${var.name}-db"
  network_id = yandex_vpc_network.this.id
  ingress {
    description       = "from k8s nodes"
    protocol          = "TCP"
    port              = 6432
    security_group_id = yandex_vpc_security_group.k8s.id
  }
  ingress {
    description    = "from pods and Cloud Functions"
    protocol       = "TCP"
    port           = 6432
    v4_cidr_blocks = ["10.112.0.0/16", "198.19.0.0/16"]
  }
}

output "network_id" { value = yandex_vpc_network.this.id }
output "private_subnets" { value = { for k, s in yandex_vpc_subnet.private : k => s.id } }
output "public_subnet_id" { value = yandex_vpc_subnet.public.id }
output "sg" {
  value = {
    alb = yandex_vpc_security_group.alb.id
    k8s = yandex_vpc_security_group.k8s.id
    db  = yandex_vpc_security_group.db.id
  }
}
