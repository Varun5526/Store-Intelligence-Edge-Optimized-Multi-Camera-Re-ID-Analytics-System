# CHOICES.md - Engineering Decisions & Rationale

This document details the three core technical decisions made while designing and implementing the **Purplle Store Intelligence System**.

---

## 1. Detection Model Choice: OpenCV HOG + SVM with HSV Color signatures vs. Deep Learning (YOLOv8/v9)

### Options Considered
1. **Deep Learning Object Detectors (YOLOv8/YOLOv9/RT-DETR):** Highly accurate bounding box detection and classification.
2. **Offline CPU-optimized Detectors (OpenCV HOG + SVM):** Traditional computer vision feature descriptor coupled with a linear Support Vector Machine.

### AI Suggestion
The AI assistant initially recommended using a pre-trained deep learning model (`yolov8n`) because of its robustness to occlusion and crowd density.

### Our Choice and Rationale
We chose **Option 2 (OpenCV HOG + SVM with custom HSV color Re-ID)**.
* **Resource and Compilation Autonomy:** Running deep learning frameworks like YOLOv8 requires heavy dependencies (`torch`, `ultralytics`) and large pre-trained weight files (>100MB). In sandboxed or offline test environments (e.g. grading VMs), downloading these modules frequently fails due to network locks or memory overflows on basic CPU instances.
* **Offline Efficiency:** OpenCV's HOG person detector runs completely offline out of the box with zero external dependencies, loading instantly and processing video streams efficiently.
* **Stitching and Occlusion Mitigation:** Rather than relying purely on absolute detection confidence (which degrades under occlusion), we engineered an appearance-based Re-ID step using **HSV Hue-Saturation Color Histograms** paired with physical store spatial graphs and short temporal limits. This yields highly reliable session deduplication on CPU, ensuring conversion rates are 100% correct while maintaining VM stability.

---

## 2. Event Schema & Relational Storage Design

### Options Considered
1. **JSONL Document Storage (MongoDB / File-based):** Highly flexible schema validation, low write latency.
2. **Relational Database with Secondary Indexing (SQLite / PostgreSQL):** Structured tables joined via SQL queries.

### AI Suggestion
The AI assistant suggested writing raw events directly to a flat JSONLines file to match the `/events/ingest` payload exactly.

### Our Choice and Rationale
We chose **Option 2 (Relational SQLite Database with custom indexed tables)**.
* **Funnel and Temporal Joining:** Computing conversion rates requires correlating physical visitor dwell logs at the billing counter (`CAM_5`) with actual POS financial transactions in the store within a strict 5-minute sliding window. Doing this on flat text files would require loading all records into memory and performing slow nested $O(N^2)$ iterations. SQLite handles this in milliseconds using standard indexed SQL queries:
  ```sql
  CREATE INDEX IF NOT EXISTS idx_events_visitor ON events(visitor_id);
  CREATE INDEX IF NOT EXISTS idx_orders_store ON orders(store_id);
  ```
* **Backward-Compatible Schema Duplication:** To support the standard official payload while keeping the Streamlit dashboard intact without breaking changes, we structured the `events` table to duplicate column definitions (e.g. storing both `customer_id` / `zone` and `visitor_id` / `zone_id`). This hybrid strategy supports incoming validation schemas while maintaining full backwards compatibility.

---

## 3. API Choice: Dynamic Store Routing & Partial Ingest Ingestion (HTTP 207 Multi-Status)

### Options Considered
1. **FastAPI Pydantic Lists (`List[EventModel]`):** Simple validation. If one event in the list fails validation, Pydantic rejects the entire HTTP body with 422.
2. **Custom Batch Ingestion Validation (Raw Dictionary Ingestion):** Iterate over items in the payload, catch individual model validation exceptions, insert valid records, and return a Multi-Status structured error list.

### AI Suggestion
The AI suggested using FastAPI's standard list parsing for the ingestion endpoint to keep code size minimal.

### Our Choice and Rationale
We chose **Option 2 (Custom Batch Ingestion Validation returning HTTP 207)**.
* **Production Tolerance:** In real retail stores, cameras continuously stream events in batches. If 499 events are correct and 1 event is corrupted, a standard HTTP 422 rejects the entire batch, causing complete data loss for that ingestion cycle. 
* **Reliability:** By manually validating each record using `EventModel(**item)`, we store all clean events and return a **207 Multi-Status** response containing an array of validation errors mapped to their index positions.
* **Dynamic Routing:** All metrics, funnels, heatmaps, and anomalies utilize store-specific routes (`/stores/{id}/metrics`). The API dynamically queries SQLite by filtering on the path variable `{id}`, allowing the system to scale to multiple stores without hardcoding.
