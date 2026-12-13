terraform {
  required_version = ">= 1.6"
  required_providers {
    yandex = { source = "yandex-cloud/yandex" }
  }
  backend "s3" {
    endpoints                   = { s3 = "https://storage.yandexcloud.net" }
    region                      = "ru-central1"
    key                         = "prod/terraform.tfstate"
    skip_region_validation      = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_s3_checksum            = true
  }
}

provider "yandex" {
  cloud_id                 = var.cloud_id
  folder_id                = var.folder_id
  service_account_key_file = var.sa_key_file
  storage_access_key       = var.tf_access_key
  storage_secret_key       = var.tf_secret_key
}

locals { name = "shop-prod" }

module "vpc" {
  source    = "../../modules/vpc"
  name      = local.name
  api_cidrs = var.api_cidrs
}

module "iam" {
  source    = "../../modules/iam"
  name      = local.name
  folder_id = var.folder_id
}

module "storage" {
  source     = "../../modules/storage"
  prefix     = "${local.name}-${var.folder_id}"
  access_key = var.tf_access_key
  secret_key = var.tf_secret_key
}

module "db" {
  source     = "../../modules/db"
  name       = local.name
  network_id = module.vpc.network_id
  subnets    = module.vpc.private_subnets
  zones      = ["a", "b"]
  preset     = "s2.micro"
  sg_id      = module.vpc.sg.db
  password   = var.db_password
}

module "k8s" {
  source     = "../../modules/k8s"
  name       = local.name
  network_id = module.vpc.network_id
  subnets    = module.vpc.private_subnets
  sg_id      = module.vpc.sg.k8s
  cluster_sa = module.iam.sa["k8s-cluster"]
  node_sa    = module.iam.sa["k8s-nodes"]
  nodes      = 3
}

resource "yandex_container_registry" "this" { name = local.name }

data "archive_file" "fn" {
  type        = "zip"
  source_dir  = "${path.module}/../../../functions/moderation"
  output_path = "${path.module}/fn.zip"
  excludes    = ["__pycache__"]
}

resource "yandex_function" "moderation" {
  name               = "${local.name}-moderation"
  runtime            = "python312"
  entrypoint         = "index.handler"
  memory             = 256
  execution_timeout  = "60"
  service_account_id = module.iam.sa["functions"]
  user_hash          = data.archive_file.fn.output_base64sha256
  content { zip_filename = data.archive_file.fn.output_path }
  connectivity { network_id = module.vpc.network_id }
  environment = {
    FOLDER_ID        = var.folder_id
    PROCESSED_BUCKET = module.storage.processed
    DATABASE_URL     = "postgresql://app:${urlencode(var.db_password)}@${module.db.host}:6432/shop?sslmode=require"
  }
}

resource "yandex_function_trigger" "upload" {
  name = "${local.name}-on-upload"
  object_storage {
    bucket_id    = module.storage.raw
    prefix       = "products/"
    create       = true
    batch_cutoff = 1
    batch_size   = 1
  }
  function {
    id                 = yandex_function.moderation.id
    service_account_id = module.iam.sa["functions"]
  }
}

output "registry_id" { value = yandex_container_registry.this.id }
output "db_host" { value = module.db.host }
output "raw_bucket" { value = module.storage.raw }
output "processed_bucket" { value = module.storage.processed }
output "public_subnet_id" { value = module.vpc.public_subnet_id }
output "alb_sg_id" { value = module.vpc.sg.alb }
output "app_access_key" {
  value     = module.iam.app_access_key
  sensitive = true
}
output "app_secret_key" {
  value     = module.iam.app_secret_key
  sensitive = true
}
