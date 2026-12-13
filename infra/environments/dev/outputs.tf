output "registry_id" { value = yandex_container_registry.this.id }
output "db_host" { value = module.db.host }
output "raw_bucket" { value = module.storage.raw }
output "processed_bucket" { value = module.storage.processed }
output "public_subnet_id" { value = module.vpc.public_subnet_id }
output "alb_sg_id" { value = module.vpc.sg.alb }
output "alb_ip" { value = module.alb.ip }
output "cluster_name" { value = module.k8s.cluster_name }
output "app_access_key" {
  value     = module.iam.app_access_key
  sensitive = true
}
output "app_secret_key" {
  value     = module.iam.app_secret_key
  sensitive = true
}
