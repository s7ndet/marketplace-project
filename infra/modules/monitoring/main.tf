variable "name" { type = string }

# Запросы нужно проверить в Monitoring -> Metric Explorer и при необходимости поправить здесь.
locals {
  charts = {
    cpu = {
      title = "CPU узлов Kubernetes, %"
      query = "cpu_usage{service=\"compute\"}"
      x     = 0
      y     = 0
    }
    ram = {
      title = "RAM узлов Kubernetes"
      query = "{service=\"compute\", name=\"*mem*\"}"
      x     = 12
      y     = 0
    }
    rps = {
      title = "Запросы в секунду (ALB)"
      query = "{service=\"application-load-balancer\", name=\"*request*\"}"
      x     = 0
      y     = 8
    }
    errors = {
      title = "Ошибки HTTP 5xx (ALB)"
      query = "{service=\"application-load-balancer\", name=\"*5xx*\"}"
      x     = 12
      y     = 8
    }
    db = {
      title = "Метрики PostgreSQL"
      query = "{service=\"managed-postgresql\", name=\"*cpu*\"}"
      x     = 0
      y     = 16
    }
  }
}

resource "yandex_monitoring_dashboard" "this" {
  name  = "${var.name}-overview"
  title = "${var.name}: обзор"

  dynamic "widgets" {
    for_each = local.charts
    content {
      position {
        x = widgets.value.x
        y = widgets.value.y
        w = 12
        h = 8
      }
      chart {
        chart_id       = widgets.key
        title          = widgets.value.title
        display_legend = true
        queries {
          target {
            query = widgets.value.query
          }
        }
      }
    }
  }
}
