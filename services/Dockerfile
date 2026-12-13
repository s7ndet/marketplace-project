FROM python:3.12-slim AS build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
ARG SERVICE
COPY --from=build /install /usr/local
WORKDIR /app
COPY common ./common
COPY ${SERVICE}/main.py .
ADD https://storage.yandexcloud.net/cloud-certs/CA.pem /app/ca.pem
RUN chmod 644 /app/ca.pem
USER 10001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
