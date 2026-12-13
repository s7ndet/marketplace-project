output "cluster_name" { value = yandex_kubernetes_cluster.this.name }
output "node_group_instance_group_id" { value = yandex_kubernetes_node_group.this.instance_group_id }
