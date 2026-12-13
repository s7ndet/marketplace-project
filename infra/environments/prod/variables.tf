variable "cloud_id" { type = string }
variable "folder_id" { type = string }
variable "sa_key_file" { type = string }
variable "tf_access_key" { type = string }
variable "tf_secret_key" {
  type      = string
  sensitive = true
}
variable "db_password" {
  type      = string
  sensitive = true
}
variable "api_cidrs" {
  type        = list(string)
  description = "Кому доступен Kubernetes API"
}
