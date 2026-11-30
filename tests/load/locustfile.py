"""Load profile for the deployed app.

ReadUser: cheap read endpoints (health, workflow, graph view, KPIs, traces) - platform and Cosmos read path.
QueryUser: real grounded queries through OpenRouter, kept to a few users so credit use stays small.

Run: APP_URL=https://... locust -f tests/load/locustfile.py --headless -u 200 -r 10 -t 5m --csv tests/load/results/run
"""
import os
import random

from locust import HttpUser, between, task

HOST = os.environ.get("APP_URL", "https://ragcmp-app.yellowpebble-45f3b012.eastus.azurecontainerapps.io").rstrip("/")

QUESTIONS = [
    "How often are privileged access reviews performed?",
    "Which control governs privileged access reviews?",
    "Which team audits the owner of the control that governs privileged access reviews?",
    "Which severity tiers are used for vendor risk?",
]


class ReadUser(HttpUser):
    host = HOST
    weight = 9
    wait_time = between(0.5, 2)

    @task(3)
    def health(self):
        self.client.get("/api/health", name="GET /api/health")

    @task(2)
    def graph_view(self):
        self.client.get("/api/graph?tenant_id=eval-demo&practice_area=grc", name="GET /api/graph")

    @task(2)
    def workflow(self):
        self.client.get("/api/workflow", name="GET /api/workflow")

    @task(1)
    def kpis(self):
        self.client.get("/api/kpis", name="GET /api/kpis")

    @task(1)
    def traces(self):
        self.client.get("/api/traces?tenant_id=eval-demo&limit=20", name="GET /api/traces")


class QueryUser(HttpUser):
    host = HOST
    weight = 1
    wait_time = between(20, 40)

    @task
    def grounded_query(self):
        pipeline = random.choice(["hybrid", "graph"])
        self.client.post(
            "/api/query",
            json={"query": random.choice(QUESTIONS), "tenant_id": "eval-demo", "practice_area": "grc", "pipeline": pipeline},
            name=f"POST /api/query ({pipeline})",
            timeout=180,
        )
