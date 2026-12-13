variable "prefix" { type = string }
variable "access_key" { type = string }
variable "secret_key" {
  type      = string
  sensitive = true
}

resource "yandex_storage_bucket" "raw" {
  bucket     = "${var.prefix}-raw-uploads"
  access_key = var.access_key
  secret_key = var.secret_key
  acl        = "private"
  lifecycle_rule {
    id      = "delete-temp"
    enabled = true
    expiration { days = 7 }
  }
}

resource "yandex_storage_bucket" "processed" {
  bucket     = "${var.prefix}-processed-data"
  access_key = var.access_key
  secret_key = var.secret_key
  acl        = "private"
  lifecycle_rule {
    id      = "to-cold"
    enabled = true
    transition {
      days          = 30
      storage_class = "COLD"
    }
  }
}

output "raw" { value = yandex_storage_bucket.raw.bucket }
output "processed" { value = yandex_storage_bucket.processed.bucket }
