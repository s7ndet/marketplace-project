terraform {
  required_providers {
    yandex = { source = "yandex-cloud/yandex" }
    tls    = { source = "hashicorp/tls" }
  }
}

variable "name" { type = string }
variable "network_id" { type = string }
variable "sg_id" { type = string }
variable "zones" { type = map(string) }
variable "node_group_instance_group_id" { type = string }

variable "domain" {
  type    = string
  default = "shop.example.test"
}

locals {
  ports = { catalog = 30081, order = 30082, review = 30083 }
  paths = { catalog = "/products", order = "/orders", review = "/reviews" }
}

data "yandex_compute_instance_group" "nodes" {
  instance_group_id = var.node_group_instance_group_id
}

resource "yandex_alb_target_group" "nodes" {
  name = "${var.name}-nodes"
  dynamic "target" {
    for_each = data.yandex_compute_instance_group.nodes.instances
    content {
      subnet_id  = target.value.network_interface[0].subnet_id
      ip_address = target.value.network_interface[0].ip_address
    }
  }
}

resource "yandex_alb_backend_group" "svc" {
  for_each = local.ports
  name     = "${var.name}-${each.key}"
  http_backend {
    name             = each.key
    port             = each.value
    target_group_ids = [yandex_alb_target_group.nodes.id]
    healthcheck {
      timeout             = "3s"
      interval            = "5s"
      healthy_threshold   = 2
      unhealthy_threshold = 3
      http_healthcheck {
        path = "/healthz"
      }
    }
  }
}

resource "yandex_alb_http_router" "this" {
  name = "${var.name}-router"
}

resource "yandex_alb_virtual_host" "this" {
  name           = "${var.name}-host"
  http_router_id = yandex_alb_http_router.this.id
  dynamic "route" {
    for_each = local.paths
    content {
      name = route.key
      http_route {
        http_match {
          path {
            prefix = route.value
          }
        }
        http_route_action {
          backend_group_id = yandex_alb_backend_group.svc[route.key].id
          timeout          = "10s"
        }
      }
    }
  }
}

resource "tls_private_key" "this" {
  algorithm = "RSA"
  rsa_bits  = 2048
}

resource "tls_self_signed_cert" "this" {
  private_key_pem       = tls_private_key.this.private_key_pem
  validity_period_hours = 8760
  dns_names             = [var.domain]
  allowed_uses          = ["key_encipherment", "digital_signature", "server_auth"]
  subject {
    common_name = var.domain
  }
}

resource "yandex_cm_certificate" "this" {
  name = "${var.name}-self-signed"
  self_managed {
    certificate = tls_self_signed_cert.this.cert_pem
    private_key = tls_private_key.this.private_key_pem
  }
}

resource "yandex_vpc_address" "alb" {
  name = "${var.name}-alb-ip"
  external_ipv4_address {
    zone_id = "ru-central1-a"
  }
}

resource "yandex_alb_load_balancer" "this" {
  name               = "${var.name}-alb"
  network_id         = var.network_id
  security_group_ids = [var.sg_id]

  allocation_policy {
    dynamic "location" {
      for_each = var.zones
      content {
        zone_id   = "ru-central1-${location.key}"
        subnet_id = location.value
      }
    }
  }

  listener {
    name = "http"
    endpoint {
      address {
        external_ipv4_address {
          address = yandex_vpc_address.alb.external_ipv4_address[0].address
        }
      }
      ports = [80]
    }
    http {
      redirects {
        http_to_https = true
      }
    }
  }

  listener {
    name = "https"
    endpoint {
      address {
        external_ipv4_address {
          address = yandex_vpc_address.alb.external_ipv4_address[0].address
        }
      }
      ports = [443]
    }
    tls {
      default_handler {
        certificate_ids = [yandex_cm_certificate.this.id]
        http_handler {
          http_router_id = yandex_alb_http_router.this.id
        }
      }
    }
  }
}

output "ip" { value = yandex_vpc_address.alb.external_ipv4_address[0].address }
