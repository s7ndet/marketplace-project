variable "name" { type = string }
variable "folder_id" { type = string }

locals {
  accounts = {
    k8s-cluster = ["k8s.clusters.agent", "vpc.publicAdmin", "load-balancer.admin"]
    k8s-nodes   = ["container-registry.images.puller"]
    functions   = ["ai.vision.user", "storage.viewer", "storage.uploader", "functions.functionInvoker"]
    app         = ["storage.viewer", "storage.uploader"]
    ci          = ["container-registry.images.pusher", "k8s.viewer", "k8s.cluster-api.cluster-admin"]
    alb         = ["alb.editor", "vpc.publicAdmin", "certificate-manager.certificates.downloader", "compute.viewer"]
  }
  bindings = merge([for sa, roles in local.accounts : { for r in roles : "${sa}:${r}" => { sa = sa, role = r } }]...)
}

resource "yandex_iam_service_account" "sa" {
  for_each = local.accounts
  name     = "sa-${var.name}-${each.key}"
}

resource "yandex_resourcemanager_folder_iam_member" "role" {
  for_each  = local.bindings
  folder_id = var.folder_id
  role      = each.value.role
  member    = "serviceAccount:${yandex_iam_service_account.sa[each.value.sa].id}"
}

resource "yandex_iam_service_account_static_access_key" "app" {
  service_account_id = yandex_iam_service_account.sa["app"].id
}

output "sa" {
  value      = { for k, s in yandex_iam_service_account.sa : k => s.id }
  depends_on = [yandex_resourcemanager_folder_iam_member.role]
}
output "app_access_key" {
  value     = yandex_iam_service_account_static_access_key.app.access_key
  sensitive = true
}
output "app_secret_key" {
  value     = yandex_iam_service_account_static_access_key.app.secret_key
  sensitive = true
}
