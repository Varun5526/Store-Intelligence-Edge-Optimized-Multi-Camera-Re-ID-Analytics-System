# PROMPT: "Write a pytest suite for a FastAPI backend testing POST /events/ingest batch limits (max 500), idempotency, partial validation success (HTTP 207), GET /stores/{id}/metrics, GET /stores/{id}/funnel, GET /stores/{id}/heatmap, GET /stores/{id}/anomalies, and GET /health endpoints."
# CHANGES MADE:
# - Adjusted endpoint paths to align with dynamic {id} store parameters.
# - Mocked Pydantic validation structures inside test data payloads.
# - Implemented database transaction clean-ups for clean test runs.

from fastapi.testclient import TestClient
from main import app
import database
import uuid
import pytest

client = TestClient(app)

@pytest.fixture(autouse=True)
def clean_db():
    # Setup test database connection
    conn = database.get_db_connection()
    cursor = conn.cursor()
    # Clean up test events from events table to maintain isolation
    cursor.execute("DELETE FROM events WHERE store_id = 'STORE_TEST'")
    cursor.execute("DELETE FROM anomalies WHERE store_id = 'STORE_TEST'")
    conn.commit()
    conn.close()
    yield

def test_read_root():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert data["status"] == "online"

def test_events_ingest_batch_limit():
    # Construct batch of 501 events to trigger limit rejection
    large_payload = []
    for _ in range(501):
        large_payload.append({
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_ENTRY",
            "visitor_id": "VIS_001",
            "event_type": "ENTRY",
            "timestamp": "2026-03-03T14:22:10Z",
            "confidence": 0.99
        })
    response = client.post("/events/ingest", json=large_payload)
    assert response.status_code == 400
    assert "exceeds maximum limit" in response.json()["detail"]

def test_events_ingest_success_and_idempotency():
    event_id1 = str(uuid.uuid4())
    event_id2 = str(uuid.uuid4())
    
    payload = [
        {
            "event_id": event_id1,
            "store_id": "STORE_TEST",
            "camera_id": "CAM_ENTRY_01",
            "visitor_id": "VIS_abc123",
            "event_type": "ENTRY",
            "timestamp": "2026-03-03T14:22:10Z",
            "confidence": 0.95,
            "metadata": {"sku_zone": "makeup"}
        },
        {
            "event_id": event_id2,
            "store_id": "STORE_TEST",
            "camera_id": "CAM_ENTRY_01",
            "visitor_id": "VIS_abc123",
            "event_type": "EXIT",
            "timestamp": "2026-03-03T14:25:10Z",
            "confidence": 0.98
        }
    ]
    
    # 1. Valid ingest
    response = client.post("/events/ingest", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["processed"] == 2
    assert data["failed"] == 0
    
    # 2. Idempotent call with identical event_ids (should skip inserts, but return processed count)
    response_dup = client.post("/events/ingest", json=payload)
    assert response_dup.status_code == 200
    assert response_dup.json()["processed"] == 2
    assert response_dup.json()["failed"] == 0

def test_events_ingest_partial_success():
    event_id = str(uuid.uuid4())
    payload = [
        {
            "event_id": event_id,
            "store_id": "STORE_TEST",
            "camera_id": "CAM_ENTRY_01",
            "visitor_id": "VIS_abc123",
            "event_type": "ENTRY",
            "timestamp": "2026-03-03T14:22:10Z",
            "confidence": 0.95
        },
        {
            # Malformed event: missing visitor_id
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_ENTRY_01",
            "event_type": "EXIT",
            "timestamp": "2026-03-03T14:25:10Z",
            "confidence": "INVALID_FLOAT" # Malformed float
        }
    ]
    
    response = client.post("/events/ingest", json=payload)
    assert response.status_code == 207  # Multi-Status partial success
    data = response.json()
    assert data["processed"] == 1
    assert data["failed"] == 1
    assert len(data["errors"]) == 1
    assert data["errors"][0]["index"] == 1

def test_store_metrics_endpoint():
    # Insert test events to get metrics
    vis_id = "VIS_test_metric"
    payload = [
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_1",
            "visitor_id": vis_id,
            "event_type": "ENTRY",
            "timestamp": "2026-04-10T16:40:00",
            "confidence": 0.95
        },
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_5",
            "visitor_id": vis_id,
            "event_type": "ZONE_ENTER",
            "zone_id": "billing_counter",
            "timestamp": "2026-04-10T16:41:00",
            "confidence": 0.95
        },
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_5",
            "visitor_id": vis_id,
            "event_type": "ZONE_EXIT",
            "zone_id": "billing_counter",
            "timestamp": "2026-04-10T16:42:00",
            "dwell_ms": 60000,
            "confidence": 0.95
        }
    ]
    
    ingest_resp = client.post("/events/ingest", json=payload)
    assert ingest_resp.status_code == 200
    
    # Test metrics route
    for path in ["/stores/STORE_TEST/metrics", "/stores/STORE_TEST/Metrics"]:
        response = client.get(path)
        assert response.status_code == 200
        data = response.json()
        assert data["total_visitors"] == 1
        assert "conversion_rate" in data
        assert "avg_dwell_per_zone" in data
        assert data["avg_dwell_per_zone"]["billing_counter"] == 60.0 # 60000 ms

def test_store_funnel_endpoint():
    vis_id = "VIS_funnel_test"
    payload = [
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_1",
            "visitor_id": vis_id,
            "event_type": "ENTRY",
            "timestamp": "2026-04-10T16:40:00",
            "confidence": 0.95
        },
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_2",
            "visitor_id": vis_id,
            "event_type": "ZONE_ENTER",
            "zone_id": "makeup_aisle",
            "timestamp": "2026-04-10T16:40:30",
            "confidence": 0.95
        }
    ]
    
    ingest_resp = client.post("/events/ingest", json=payload)
    assert ingest_resp.status_code == 200
    
    response = client.get("/stores/STORE_TEST/funnel")
    assert response.status_code == 200
    data = response.json()
    assert "funnel_steps" in data
    steps = data["funnel_steps"]
    assert len(steps) == 4
    assert steps[0]["step"] == "1. Entry"
    assert steps[0]["count"] == 1
    assert steps[1]["step"] == "2. Zone Visit"
    assert steps[1]["count"] == 1

def test_store_heatmap_endpoint():
    vis_id = "VIS_heatmap_test"
    payload = [
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_2",
            "visitor_id": vis_id,
            "event_type": "ZONE_ENTER",
            "zone_id": "makeup_aisle",
            "timestamp": "2026-04-10T16:40:00",
            "confidence": 0.95
        },
        {
            "event_id": str(uuid.uuid4()),
            "store_id": "STORE_TEST",
            "camera_id": "CAM_2",
            "visitor_id": vis_id,
            "event_type": "ZONE_EXIT",
            "zone_id": "makeup_aisle",
            "timestamp": "2026-04-10T16:40:30",
            "dwell_ms": 30000,
            "confidence": 0.95
        }
    ]
    
    ingest_resp = client.post("/events/ingest", json=payload)
    assert ingest_resp.status_code == 200
    
    response = client.get("/stores/STORE_TEST/heatmap")
    assert response.status_code == 200
    data = response.json()
    assert data["data_confidence"] == "low" # sessions < 20
    assert len(data["heatmap"]) == 1
    assert data["heatmap"][0]["zone_id"] == "makeup_aisle"
    assert data["heatmap"][0]["normalized_visits"] == 100.0

def test_store_anomalies_endpoint():
    # Log anomaly to DB
    database.log_anomaly(
        anomaly_type="queue_delay",
        description="Checkout bottleneck detected",
        camera_id="CAM_5",
        severity="medium",
        store_id="STORE_TEST",
        suggested_action="Open lane 2"
    )
    
    response = client.get("/stores/STORE_TEST/anomalies")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 1
    assert data[0]["anomaly_type"] == "queue_delay"
    assert data[0]["severity"] == "MEDIUM"
    assert data[0]["suggested_action"] == "Open lane 2"

def test_health_check_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert data["database"] == "connected"
    assert "last_event_timestamps" in data

def test_observability_endpoint():
    # Make request to increase count
    client.get("/")
    
    response = client.get("/observability")
    assert response.status_code == 200
    assert "api_requests_total" in response.text
    assert "api_request_duration_seconds_sum" in response.text
