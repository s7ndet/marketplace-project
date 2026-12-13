variable "name" { type = string }
variable "network_id" { type = string }
variable "subnets" { type = map(string) }
variable "zones" { type = list(string) }
variable "preset" { type = string }
variable "sg_id" { type = string }
variable "password" {
  type      = string
  sensitive = true
}

resource "yandex_mdb_postgresql_cluster" "this" {
  name               = "${var.name}-pg"
  environment        = "PRODUCTION"
  network_id         = var.network_id
  security_group_ids = [var.sg_id]
  config {
    version = 16
    resources {
      resource_preset_id = var.preset
      disk_type_id       = "network-ssd"
      disk_size          = 10
    }
    backup_window_start {
      hours   = 2
      minutes = 0
    }
  }
  dynamic "host" {
    for_each = var.zones
    content {
      zone             = "ru-central1-${host.value}"
      subnet_id        = var.subnets[host.value]
      assign_public_ip = false
    }
  }
}

resource "yandex_mdb_postgresql_user" "app" {
  cluster_id = yandex_mdb_postgresql_cluster.this.id
  name       = "app"
  password   = var.password
}

resource "yandex_mdb_postgresql_database" "shop" {
  cluster_id = yandex_mdb_postgresql_cluster.this.id
  name       = "shop"
  owner      = yandex_mdb_postgresql_user.app.name
}

output "host" { value = "c-${yandex_mdb_postgresql_cluster.this.id}.rw.mdb.yandexcloud.net" }
