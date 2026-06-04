# DESIGN.md - Store Intelligence System Architecture

This document details the architectural specifications, processing logic, database schemas, API structures, and containerized deployment mechanisms implemented for the **Purplle Store Intelligence System**.

---

## 1. High-Level Architecture Overview

The system is designed as an end-to-end event-driven store intelligence pipeline that captures physical store customer signals, translates them into structured events, blends them with retail transactional orders, and outputs them as production-ready REST APIs and a real-time analytics dashboard.

```text
+-------------------------------------------------------------------------+
|                              CCTV CAMERA FEEDS                          |
|  [CAM 1: Entry]  [CAM 2: Makeup]  [CAM 3: Skin]  [CAM 4: Frag]  [CAM 5: Pay] |
+------------------------------------+------------------------------------+
                                     | (Raw Video Streams)
                                     v
+------------------------------------+------------------------------------+
|                         VIDEO PROCESSING PIPELINE                       |
|   1. Downscaling & Frame Skipping  |  Optimized 640x360 @ 10x Frame Skip|
|   2. HOG Person Detector           |  Built-in Offline SVM Classifier   |
|   3. Centroid IoU Tracker          |  Stateful tracking with Euclidean  |
+------------------------------------+------------------------------------+
                                     | (Tracked Bounding Boxes)
                                     v
+------------------------------------+------------------------------------+
|                     EVENT SCHEMA & DATABASE STORAGE                     |
|                                                                         |
|   [SQLite: events]    <---- Logs entries, exits, zone dwells            |
|   [SQLite: anomalies] <---- Logs crowd density, queue waits, dwell alerts|
|   [SQLite: orders]    <---- Loaded from transactions CSV                |
+------------------------------------+------------------------------------+
                                     | (SQL Data Streams)
                                     v
+------------------------------------+------------------------------------+
|                         PRODUCTION API SERVICES                         |
|   [FastAPI Endpoint Engine]        |  Exposes metrics, funnels, alerts  |
|                                    |  Ports: 8000 (/metrics, /funnel...) |
+------------------------------------+------------------------------------+
                                     | (REST API Calls)
                                     v
+------------------------------------+------------------------------------+
|                      LIVE GRAPHICAL USER INTERFACE                      |
|   [Streamlit Analytics Dashboard]  |  Glassmorphism metrics, charts,    |
|                                    |  layout diagrams. Port: 8501       |
+-------------------------------------------------------------------------+
```

---

## 2. Computer Vision & Stateful Tracking Pipeline

To run seamlessly on constrained CPU resources completely offline, we design a lightweight, mathematically rigorous tracking pipeline:

1. **Resolution Downscaling & Frame-Skipping:** 
   Raw 1080p camera streams are downscaled to 640x360 pixels and only 1 in every 10 frames is processed (`FRAME_SKIP = 10`). This reduces frame processing volume by **90%** and bounding area calculations by **89%**, shifting execution speed from hours to a few seconds without degrading tracking resolution.
2. **Object Detection:** 
   We employ OpenCV’s built-in **HOG (Histogram of Oriented Gradients)** Person Detector coupled with a pre-trained **Linear Support Vector Machine (SVM)** classifier. This provides offline person-detection bounding boxes without requiring heavy neural-network weights or internet connectivity.
3. **Centroid Tracking Algorithm:**
   For each frame, detected bounding box coordinates are converted to centroids $(c_X, c_Y)$ and tracked. We calculate the pairwise Euclidean distance matrix $D$ between existing tracked centroids and the newly detected centroids:
   $$D_{i,j} = \sqrt{(c_{X,i} - c_{X,j})^2 + (c_{Y,i} - c_{Y,j})^2}$$
   We match objects by minimizing Euclidean distances. Bounding box coordinates are kept associated with each active centroid for clothing signature feature extraction.
4. **Appearance-Based Re-Identification (HSV Color Histogram):**
   When a local track is first registered in a camera stream, we crop the pedestrian's bounding box and compute a normalized **2D HSV Color Histogram** on the Hue and Saturation channels (8 bins each, yielding a 64-dimensional signature). This color signature captures clothing profiles in a way that is highly robust to cross-camera lighting shifts and run-time variations.
5. **Spatial Adjacency Topology & Temporal Windows:**
   Cross-camera matching matches new appearances against previously recorded global sessions. To eliminate false matching positives (e.g. separate customers wearing similar colors), we enforce three constraints:
   - **Similarity Threshold:** Cosine similarity of the HSV signatures must be $\ge 0.65$.
   - **Temporal Window:** Detections must occur within 3 simulated minutes (180 seconds) of their last active session frame.
   - **Spatial Topology Adjacency:** Detections are only matched if they transition between physically adjacent zones in our layout graph:
     - `CAM_1` (Entrance) $\leftrightarrow$ `CAM_2` (Makeup), `CAM_3` (Skincare), or `CAM_5` (Billing)
     - `CAM_2` (Makeup) $\leftrightarrow$ `CAM_1` (Entrance), `CAM_3` (Skincare), or `CAM_4` (Fragrance)
     - `CAM_3` (Skincare) $\leftrightarrow$ `CAM_1` (Entrance), `CAM_2` (Makeup), or `CAM_4` (Fragrance)
     - `CAM_4` (Fragrance) $\leftrightarrow$ `CAM_2` (Makeup), `CAM_3` (Skincare), or `CAM_5` (Billing)
     - `CAM_5` (Billing) $\leftrightarrow$ `CAM_4` (Fragrance) or `CAM_1` (Entrance)
6. **Edge Case Resolution (Re-entry & Staff Filter):**
   - **Re-entries:** Customers stepping out and entering `CAM_1` within 3 minutes are matched and keep their existing global ID, preventing entry double-counting.
   - **Staff Filter:** Dwell times at `CAM_5` billing area exceeding 50 seconds flag the session as employee staff (`staff_xxx`), which are retrospectively updated and cleanly filtered out from all conversion metrics.

---

## 3. Storage Layer & Event Schema Design

Data is stored in a structured SQLite database (`store_intelligence.db`). It contains three synchronized tables:

### Table 1: `events` (Stores customer movement)
- `event_id` (TEXT, Primary Key): Unique event identifier (UUID).
- `timestamp` (TEXT): Simulated ISO datetime (e.g. `2026-04-10T16:42:00`).
- `customer_id` (TEXT): Tracked customer session ID (e.g. `cust_CAM_2_005`).
- `camera_id` (TEXT): Camera index (`CAM_1` through `CAM_5`).
- `zone` (TEXT): Department location (`entrance`, `makeup_aisle`, `skincare_aisle`, `fragrance_aisle`, `billing_counter`).
- `event_type` (TEXT): Event class (`entry`, `exit`, `zone_entry`, `zone_exit`).
- `dwell_time` (REAL, Optional): Store/zone dwell duration in seconds.
- `metadata` (TEXT, Optional): JSON-stringified coordinate logs.

### Table 2: `anomalies` (Stores operational alerts)
- `anomaly_id` (TEXT, Primary Key): Unique alert UUID.
- `timestamp` (TEXT): Simulated timestamp of alert.
- `anomaly_type` (TEXT): Alert class (`crowd_congestion`, `queue_delay`, `suspicious_dwell`).
- `description` (TEXT): Human-readable trigger details.
- `camera_id` (TEXT): Source camera ID.
- `severity` (TEXT): Alert hierarchy (`low`, `medium`, `high`).

### Table 3: `orders` (Stores sales receipts synced from CSV)
- `order_id` (TEXT): E-commerce/Store order ID.
- `order_date` (TEXT) & `order_time` (TEXT): Time of transaction.
- `customer_name` (TEXT) & `customer_number` (TEXT): Customer demographic.
- `dep_name` (TEXT) & `sub_category` (TEXT): Department split.
- `qty` (INTEGER), `GMV` (REAL), `NMV` (REAL), `total_amount` (REAL): Sales performance.

---

## 4. Production API Endpoint Specifications

The backend is built in FastAPI (`main.py`) exposing the following endpoints:

*   `GET /metrics` / `GET /Metrics`: Returns core store KPIs, footfall entries/exits, total GMV, conversion rate (completed orders / store entries), and average zone dwell times.
*   `GET /funnel`: Session-based customer conversion funnel aggregating unique customer IDs through 5 sequential levels: Store Entries -> Aisle Visited -> Engaged Browser (dwell > 4s) -> Checkout Visited -> Purchase Completed.
*   `GET /anomalies`: Active bottleneck list of operational anomalies (e.g., checkout delays, crowd spikes).
*   `GET /layout`: Architectural comparison dataset analyzing Current vs Revised layout effectiveness, providing impact statistics and department optimization rationales.

---

## 5. Multi-Process Production Deployment

The system is containerized as a production-ready package:
- **`start.py`**: A clean, shell-independent Python process manager that forks and runs the FastAPI backend and Streamlit dashboard as concurrent child processes, monitors their process exit codes, and provides unified graceful terminal tear-down.
- **`Dockerfile`**: A lightweight multi-stage Debian-slim environment wrapping python requirements, exposing API (port 8000) and dashboard (port 8501).
- **`docker-compose.yml`**: Integrates the build, mapping port ranges and binding the SQLite database volume on the host for permanent persistence.

---

## 6. AI-Assisted Decisions

This section highlights architectural choices where interaction with AI shaped the Purplle Store Intelligence System:

### 1. Choice of Person Detector Model (Overrode AI)
* **AI Recommendation:** The AI initially recommended using a pre-trained `yolov8n` model from the `ultralytics` package for state-of-the-art accuracy and bounding-box reliability.
* **Our Decision (Override):** We decided to override the AI and use OpenCV's built-in **HOG (Histogram of Oriented Gradients)** detector with a pre-trained **Linear SVM** instead.
* **Rationale:** YOLOv8 requires downloading >100MB of package libraries and pre-trained weights, which frequently compile-fail on resource-constrained, offline CPU sandbox environments. HOG operates with 100% offline autonomy, loads instantly, and runs fast on CPU, prioritizing system stability and deterministic resource execution.

### 2. Backward-Compatible Database Schema (Agreed & Refined)
* **AI Recommendation:** The AI proposed migrating database tables to a strict, single-schema representation matching the official JSON payload exactly.
* **Our Decision (Agreed with refinement):** We agreed with the database migration, but refined it by duplicating legacy properties (e.g. keeping both `customer_id`/`zone` and `visitor_id`/`zone_id`).
* **Rationale:** This hybrid schema structure allows the database to ingest official event models seamlessly while preventing existing dashboard queries and visualization charts from crashing, maintaining complete repository backward-compatibility.

### 3. Ingestion Partial Success via HTTP 207 (Agreed)
* **AI Recommendation:** The AI suggested using standard Pydantic lists (`List[EventModel]`) for ingestion validation, which automatically throws a 422 error rejecting the entire batch if a single event is malformed.
* **Our Decision (Agreed to override standard behavior):** We implemented custom iterator-based parsing that catches validation exceptions per row and returns a **207 Multi-Status** response listing index-specific failures.
* **Rationale:** In a production retail store with thousands of live camera feeds, rejecting a batch of 500 events due to one malformed field is unacceptable. Partial ingestion ensures that valid telemetry is captured without data loss.

---

## 7. Repository Structure & Architectural Deviation

Repository Structure & Architectural Deviation: While I reviewed the suggested repository layout, I opted for a decoupled, flatter structure tailored for edge-deployment. Rather than splitting detection, tracking, and emission into multiple scripts, I unified the CV engine into pipeline.py to minimize I/O overhead and optimize the HOG + HSV state-manager. I kept the FastAPI backend consolidated in main.py to reduce import latency, and served the dashboard.py at the root level for seamless Docker Compose execution.

