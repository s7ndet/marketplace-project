import base64
import json
import os
import urllib.parse
import urllib.request

VISION = "https://vision.api.cloud.yandex.net/vision/v1/batchAnalyze"
STORAGE = "https://storage.yandexcloud.net"
MAX_BYTES = 1_000_000

def decide(scores):
    worst = max(scores.get("adult", 1.0), scores.get("gruesome", 1.0))
    if worst >= 0.7:
        return "rejected"
    return "manual_review" if worst >= 0.3 else "approved"

def call(url, token, data=None, method="GET", headers=None):
    h = {"Authorization": f"Bearer {token}", **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=h), timeout=15) as r:
        return r.read()

def moderate(image, token):
    body = {"folderId": os.environ["FOLDER_ID"], "analyze_specs": [{
        "content": base64.b64encode(image).decode(),
        "features": [{"type": "CLASSIFICATION", "classificationConfig": {"model": "moderation"}}]}]}
    res = json.loads(call(VISION, token, json.dumps(body).encode(), "POST", {"Content-Type": "application/json"}))
    props = res["results"][0]["results"][0]["classification"]["properties"]
    return {p["name"]: p.get("probability", 0.0) for p in props}

def handler(event, context):
    import psycopg
    token = context.token["access_token"]
    for m in event["messages"]:
        bucket, key = m["details"]["bucket_id"], m["details"]["object_id"]
        path = urllib.parse.quote(key)
        image = call(f"{STORAGE}/{bucket}/{path}", token)
        scores, status = {}, "manual_review"
        if len(image) <= MAX_BYTES:
            try:
                scores = moderate(image, token)
                status = decide(scores)
            except Exception as e:
                print(json.dumps({"level": "ERROR", "msg": f"vision failed: {e}", "key": key}))
        if status == "approved":
            call(f"{STORAGE}/{os.environ['PROCESSED_BUCKET']}/{path}", token, b"", "PUT",
                 {"x-amz-copy-source": f"/{bucket}/{path}"})
        with psycopg.connect(os.environ["DATABASE_URL"]) as c:
            c.execute("UPDATE product_images SET status=%s, scores=%s WHERE key=%s",
                      (status, json.dumps(scores), key))
        print(json.dumps({"level": "INFO", "msg": "moderated", "key": key, "status": status}))
    return {"statusCode": 200}
