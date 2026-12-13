variable "name" { type = string }
variable "network_id" { type = string }
variable "subnets" { type = map(string) }
variable "sg_id" { type = string }
variable "cluster_sa" { type = string }
variable "node_sa" { type = string }
variable "nodes" { type = number }

resource "yandex_kubernetes_cluster" "this" {
  name                    = "${var.name}-k8s"
  network_id              = var.network_id
  service_account_id      = var.cluster_sa
  node_service_account_id = var.node_sa
  cluster_ipv4_range      = "10.112.0.0/16"
  service_ipv4_range      = "10.96.0.0/16"
  master {
    zonal {
      zone      = "ru-central1-a"
      subnet_id = var.subnets["a"]
    }
    public_ip          = true
    security_group_ids = [var.sg_id]
  }
}

resource "yandex_kubernetes_node_group" "this" {
  cluster_id = yandex_kubernetes_cluster.this.id
  name       = "${var.name}-nodes"
  instance_template {
    platform_id = "standard-v3"
    resources {
      cores  = 2
      memory = 4
    }
        boot_disk {
      type = "network-hdd"
      size = 30
    }
    network_interface {
      subnet_ids         = [var.subnets["a"]]
      security_group_ids = [var.sg_id]
      nat                = false
    }
    container_runtime { type = "containerd" }
  }
  scale_policy {
    fixed_scale { size = var.nodes }
  }
  allocation_policy {
    location {
      zone = "ru-central1-a"
    }
  }
}