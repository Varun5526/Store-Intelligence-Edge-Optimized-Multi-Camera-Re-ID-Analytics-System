# Purplle Store Intelligence System

> [!IMPORTANT]
> **Video Walkthrough Demo:** [Watch the System Walkthrough & Live Streamlit Dashboard Demo](https://drive.google.com/file/d/1r35y7mteaU9qZLYmdwOSkDMwv35QWWPr/view?usp=sharing)

An end-to-end, real-time computer vision pipeline that processes multi-camera CCTV footage to generate business-relevant metrics, conversion funnels, and store layout optimization insights.

---

## 🚀 Quickstart & System Execution (Instructions to Run)

This system is fully containerized and supports both direct local multi-process execution and Docker containerization. Follow the steps below to setup, run, and test the project.

### 📋 Prerequisites

Ensure you have the following installed on your machine:

- **Python 3.9+** (if running locally without Docker)
- **Docker & Docker Compose** (if running via containers)
- **Pip** (Python package installer)

---

### 📦 Setup & Database Initialization

1. **Clone & Navigate:** Extract the workspace zip and open a terminal inside the project root directory.
2. **Install Dependencies (Local):** If running locally, install the required packages:

   ```bash
   pip install -r requirements.txt
   ```

3. **Initialize Database:** Setup the SQLite database tables and sync the seed sales transaction records from the POS CSV:

   ```bash
   python database.py
   ```

   *(Note: This creates the tables and seeds 470+ transaction rows instantly in `data/store_intelligence.db`)*

---

### 🏃‍♂️ Running the System

You can run the system using either of the options below:

#### Option 1: Local Multi-Process Launcher (Recommended for Local Dev)

Run our unified Python process manager to start both the **FastAPI Backend** and the **Streamlit UI** concurrently:

```bash
python start.py
```

- **Interactive Dashboard UI:** Open your browser to [http://localhost:8501](http://localhost:8501) to explore the real-time glassmorphism analytics dashboard.
- **FastAPI OpenAPI Interactive Docs:** Visit [http://localhost:8000/docs](http://localhost:8000/docs) to view and test all 11 API endpoints manually.

#### Option 2: Production Containerization (Docker)

Build and run the fully containerized multi-process setup:

```bash
docker compose up --build
```

This runs the entire server, binds the SQLite database, and exposes the Dashboard on port `8501` and FastAPI on port `8000`.

---

### 🧪 Running Automated Tests

The system includes a suite of 10 automated integration tests covering the FastAPI endpoints, ingestion batch limits (max 500), idempotency, and health check routes.

To execute the tests, make sure dependencies are installed and run:

```bash
pytest test_api.py -v
```

---

### 📹 Running the Computer Vision Pipeline (Optional)

The CV tracking pipeline (`pipeline.py`) runs the stateful **Multi-Camera Re-ID** algorithm on raw CCTV video streams.

1. Place the 5 camera video streams (`CAM 1.mp4` through `CAM 5.mp4`) inside the `CCTV Footage-20260529T160731Z-3-00144614ea/CCTV Footage/` folder.
2. Run the tracker:

```bash
python pipeline.py
```

Note: The system processes video frames offline, extracts appearance color signatures, filters employee staff profiles, and logs visitor entry/exit events and crowd bottleneck anomalies directly to the database. If video files are missing, the pipeline gracefully skips them.

---

## 🏗️ Repository Structure

- `pipeline.py` — Stateful **Multi-Camera Re-ID** tracking pipeline that runs HOG person detection, HSV appearance signature extraction, and logs events & anomalies into SQLite.
- `main.py` — High-performance FastAPI server exposing case-insensitive endpoints (`/metrics`, `/Metrics`, `/funnel`, `/anomalies`, `/layout`, `/observability`, `/correlation`) that queries SQLite and fuses real-time tracking with sales transactional CSV records. Also includes custom Prometheus request-monitoring middleware.
- `dashboard.py` — Premium Streamlit Dashboard showing dynamic conversion funnels, layout comparison metrics, transaction feeds, and active bottleneck alerts.
- `database.py` — Data persistent layer managing SQL schemas (`events`, `anomalies`, `orders`) and syncing transactional data directly from the POS CSV.
- `start.py` — Graceful multi-process child-forking launcher.
- `DESIGN.md` & `CHOICES.md` — In-depth architectural trade-offs, engineering justifications, and topological design schemas.

---

## 🔮 Core Intelligence & Algorithms

### 1. Stateful Multi-Camera Re-Identification (Re-ID)

To track distinct customer paths without double-counting, we extract a **64-dimensional normalized HSV color signature** from each detection bounding box. A global Re-ID engine evaluates new tracks using:

- **Cosine Similarity:** Match signatures with a threshold $\ge 0.65$.
- **Temporal Windows:** Constraints matches to candidates active within the last 180 seconds.
- **Spatial Topology Adjacency:** Transition matching is only allowed between adjacent aisles to mathematically eliminate false matching profiles:
  - `CAM_1` (Entrance) $\leftrightarrow$ `CAM_2` (Makeup), `CAM_3` (Skincare), or `CAM_5` (Billing)
  - `CAM_2` (Makeup) $\leftrightarrow$ `CAM_1` (Entrance), `CAM_3` (Skincare), or `CAM_4` (Fragrance)
  - `CAM_3` (Skincare) $\leftrightarrow$ `CAM_1` (Entrance), `CAM_2` (Makeup), or `CAM_4` (Fragrance)
  - `CAM_4` (Fragrance) $\leftrightarrow$ `CAM_2` (Makeup), `CAM_3` (Skincare), or `CAM_5` (Billing)
  - `CAM_5` (Billing) $\leftrightarrow$ `CAM_4` (Fragrance) or `CAM_1` (Entrance)

### 2. Edge Case & Operational Heuristics

- **Re-entries:** Shoppers exiting and re-entering the entrance (`CAM_1`) within a 3-minute window keep their unified `global_cust_xxx` ID, protecting footfall metrics from artificial inflation.
- **Employee Staff Filtering:** Pedestrians dwelling at the checkout (`CAM_5`) for more than 50 seconds are classified as store staff. Their ID is converted to `staff_xxx` and a retrospective SQLite rewrite transaction (`flag_staff_in_db`) updates all their past history. They are excluded from all funnel and metric APIs.
