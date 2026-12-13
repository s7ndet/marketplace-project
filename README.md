# Маркетплейс с авто-модерацией фото (тема 7)

Фото: catalog выдаёт Presigned URL → raw-uploads → триггер → Cloud Function → Vision moderation →
approved копируется в processed-data → статус в PostgreSQL.

## Роли
| Роль | Папки |
|---|---|
| 1. Architect / IaC / FinOps | infra/ |
| 2. Backend / Serverless | services/, functions/, tests/ |
| 3. DevOps / SRE | services/Dockerfile, k8s/, .github/, load/ |

Каждый участник изучает и коммитит свою часть со своего аккаунта: это отдельный критерий (15 баллов).

## Запуск
1. Один раз вручную: сервисный аккаунт sa-terraform (admin на учебный каталог), его key.json,
   статический ключ и бакет для state. Ключи не коммитить.
2. Роль 1:
       cd infra/environments/dev
       cp terraform.tfvars.example terraform.tfvars   # заполнить
       export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...
       terraform init -backend-config="bucket=ИМЯ_БАКЕТА_STATE"
       terraform apply
3. Роль 3: `yc managed-kubernetes cluster get-credentials shop-dev-k8s --external`
4. Заполнить k8s/config.yaml (имена бакетов из terraform output), применить и создать Secret:
       kubectl apply -f k8s/config.yaml
       kubectl create secret generic shop-secret \
         --from-literal=DATABASE_URL='postgresql://app:ПАРОЛЬ@DB_HOST:6432/shop?sslmode=verify-full&sslrootcert=/app/ca.pem' \
         --from-literal=AWS_ACCESS_KEY_ID=... --from-literal=AWS_SECRET_ACCESS_KEY=...
   Спецсимволы в пароле внутри URL нужно кодировать.
5. GitHub: secret YC_SA_KEY (ключ sa-ci), vars REGISTRY_ID, CLUSTER_NAME, FOLDER_ID. Push в main.
   Runner'ам GitHub нужен доступ к Kubernetes API: расширьте api_cidrs или используйте self-hosted runner.
6. Ingress: установить ALB Ingress Controller по документации Yandex Cloud (ключ для sa-alb),
   выпустить сертификат в Certificate Manager (нужен домен), заполнить k8s/ingress.yaml.tmpl и применить.
7. Нагрузка: `k6 run -e BASE_URL=https://ДОМЕН load/test.js`, рядом `kubectl get hpa -w`.

## Ещё нужно сделать команде
- Дашборд и 2 алерта в Monitoring (CPU узла > 80% 3 мин; ошибки 5xx). Проверьте, можно ли их описать кодом:
  задание запрещает создавать ресурсы вручную.
- Сбор логов в Cloud Logging (Fluent Bit из Marketplace).
- Budget Alert в Billing и расчёт в калькуляторе (docs/report.md).
- Авторизация в API (сейчас её нет).
