import cv2
import os
import json
import uuid
import numpy as np
from datetime import datetime, timedelta
import database

# Video directory mapping
base_path = os.path.dirname(os.path.abspath(__file__))
rel_video_path = os.path.join(base_path, "CCTV Footage-20260529T160731Z-3-00144614ea", "CCTV Footage")
if os.path.exists(rel_video_path):
    VIDEO_DIR = rel_video_path
else:
    VIDEO_DIR = r"c:\Users\Varun\OneDrive\Desktop\Purple\CCTV Footage-20260529T160731Z-3-00144614ea\CCTV Footage"
CAMERAS = {
    "CAM 1": {"id": "CAM_1", "zone": "entrance", "name": "Main Entrance"},
    "CAM 2": {"id": "CAM_2", "zone": "makeup_aisle", "name": "Makeup Section"},
    "CAM 3": {"id": "CAM_3", "zone": "skincare_aisle", "name": "Skincare Section"},
    "CAM 4": {"id": "CAM_4", "zone": "fragrance_aisle", "name": "Fragrance & Bath Section"},
    "CAM 5": {"id": "CAM_5", "zone": "billing_counter", "name": "Billing Counter"}
}

# Parameters for optimization
FRAME_SKIP = 10         # Process every 10th frame
SCALE_WIDTH = 640       # Downscale for CPU performance
SCALE_HEIGHT = 360

class CentroidTracker:
    def __init__(self, max_disappeared=5):
        self.next_object_id = 1
        self.objects = {}       # id -> centroid (x, y)
        self.bboxes = {}        # id -> bbox (startX, startY, endX, endY)
        self.disappeared = {}   # id -> frame counter
        self.max_disappeared = max_disappeared

    def register(self, centroid, bbox=None):
        self.objects[self.next_object_id] = centroid
        if bbox is not None:
            self.bboxes[self.next_object_id] = bbox
        self.disappeared[self.next_object_id] = 0
        self.next_object_id += 1
        return self.next_object_id - 1

    def deregister(self, object_id):
        del self.objects[object_id]
        if object_id in self.bboxes:
            del self.bboxes[object_id]
        del self.disappeared[object_id]

    def update(self, rects):
        if len(rects) == 0:
            for object_id in list(self.disappeared.keys()):
                self.disappeared[object_id] += 1
                if self.disappeared[object_id] > self.max_disappeared:
                    self.deregister(object_id)
            return self.objects

        input_centroids = np.zeros((len(rects), 2), dtype="int")
        for (i, (startX, startY, endX, endY)) in enumerate(rects):
            cX = int((startX + endX) / 2.0)
            cY = int((startY + endY) / 2.0)
            input_centroids[i] = (cX, cY)

        if len(self.objects) == 0:
            for i in range(0, len(input_centroids)):
                self.register(input_centroids[i], rects[i])
        else:
            object_ids = list(self.objects.keys())
            object_centroids = list(self.objects.values())

            # Compute Euclidean distances
            D = np.linalg.norm(np.array(object_centroids)[:, np.newaxis] - input_centroids, axis=2)

            rows = D.min(axis=1).argsort()
            cols = D.argmin(axis=1)[rows]

            used_rows = set()
            used_cols = set()

            for (row, col) in zip(rows, cols):
                if row in used_rows or col in used_cols:
                    continue

                if D[row, col] > 150:
                    continue

                object_id = object_ids[row]
                self.objects[object_id] = input_centroids[col]
                self.bboxes[object_id] = rects[col]
                self.disappeared[object_id] = 0

                used_rows.add(row)
                used_cols.add(col)

            unused_rows = set(range(0, D.shape[0])).difference(used_rows)
            unused_cols = set(range(0, D.shape[1])).difference(used_cols)

            for row in unused_rows:
                object_id = object_ids[row]
                self.disappeared[object_id] += 1
                if self.disappeared[object_id] > self.max_disappeared:
                    self.deregister(object_id)

            for col in unused_cols:
                self.register(input_centroids[col], rects[col])

        return self.objects

def extract_color_signature(frame, bbox):
    """Crops the person from the frame and generates a normalized HSV color histogram signature."""
    x1, y1, x2, y2 = map(int, bbox)
    h_f, w_f = frame.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w_f, x2), min(h_f, y2)
    
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None
        
    # Convert crop to HSV color space
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    # Calculate 2D histogram on Hue & Saturation
    hist = cv2.calcHist([hsv], [0, 1], None, [8, 8], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    return hist.flatten()

def match_signature(new_sig, known_sigs, threshold=0.65):
    """Computes similarity of a new signature against a list of known signatures using Cosine Similarity."""
    best_sim = 0.0
    for sig in known_sigs:
        dot_product = np.dot(new_sig, sig)
        norm_a = np.linalg.norm(new_sig)
        norm_b = np.linalg.norm(sig)
        if norm_a == 0 or norm_b == 0:
            continue
        sim = dot_product / (norm_a * norm_b)
        if sim > best_sim:
            best_sim = sim
    return best_sim

class GlobalReIDEngine:
    def __init__(self):
        # global_id -> {
        #   'signatures': [sig_vectors],
        #   'last_seen_camera': str,
        #   'last_seen_time': datetime,
        #   'is_staff': bool,
        #   'cameras_visited': set(str)
        # }
        self.sessions = {}
        self.next_global_id = 1
        self.local_to_global = {} # (camera_id, local_id) -> global_cust_id
        
        # Spatial adjacency topology
        self.topology = {
            "CAM_1": ["CAM_2", "CAM_3", "CAM_5"],
            "CAM_2": ["CAM_1", "CAM_3", "CAM_4"],
            "CAM_3": ["CAM_1", "CAM_2", "CAM_4"],
            "CAM_4": ["CAM_2", "CAM_3", "CAM_5"],
            "CAM_5": ["CAM_4", "CAM_1"]
        }
        
    def get_global_id(self, camera_id, local_id, frame, bbox, sim_time):
        key = (camera_id, local_id)
        if key in self.local_to_global:
            # Already mapped in this camera stream
            g_id = self.local_to_global[key]
            # Update last seen and active cameras
            self.sessions[g_id]['last_seen_camera'] = camera_id
            self.sessions[g_id]['last_seen_time'] = sim_time
            self.sessions[g_id]['cameras_visited'].add(camera_id)
            return g_id
            
        # Extract clothing color signature
        new_sig = extract_color_signature(frame, bbox)
        if new_sig is None:
            # Fallback if crop is empty
            g_id = f"global_cust_{self.next_global_id:03d}"
            self.next_global_id += 1
            self.sessions[g_id] = {
                'signatures': [],
                'last_seen_camera': camera_id,
                'last_seen_time': sim_time,
                'is_staff': False,
                'cameras_visited': {camera_id}
            }
            self.local_to_global[key] = g_id
            return g_id
            
        best_match_id = None
        best_similarity = 0.0
        
        # Match candidate search
        for g_id, session in self.sessions.items():
            # Check temporal window: within last 3 minutes (180 seconds)
            time_diff = (sim_time - session['last_seen_time']).total_seconds()
            if time_diff > 180:
                continue
                
            # Check spatial topology: is adjacent or is camera_id=='CAM_1' (re-entry)
            last_cam = session['last_seen_camera']
            if last_cam != camera_id and last_cam not in self.topology[camera_id]:
                continue
                
            # Calculate signature similarity
            if session['signatures']:
                sim = match_signature(new_sig, session['signatures'])
                if sim >= 0.65 and sim > best_similarity:
                    best_similarity = sim
                    best_match_id = g_id
                    
        if best_match_id is not None:
            # Match found! Stitch identity
            self.local_to_global[key] = best_match_id
            self.sessions[best_match_id]['signatures'].append(new_sig)
            self.sessions[best_match_id]['last_seen_camera'] = camera_id
            self.sessions[best_match_id]['last_seen_time'] = sim_time
            self.sessions[best_match_id]['cameras_visited'].add(camera_id)
            return best_match_id
        else:
            # Create a brand new global identity
            g_id = f"global_cust_{self.next_global_id:03d}"
            self.next_global_id += 1
            self.sessions[g_id] = {
                'signatures': [new_sig],
                'last_seen_camera': camera_id,
                'last_seen_time': sim_time,
                'is_staff': False,
                'cameras_visited': {camera_id}
            }
            self.local_to_global[key] = g_id
            return g_id

def flag_staff_in_db(old_id, new_id):
    """Retrospectively converts a customer's logged events to employee staff in the SQLite DB."""
    conn = database.get_db_connection()
    cursor = conn.cursor()
    try:
        # Update events (visitor_id, customer_id, is_staff)
        cursor.execute("""
            UPDATE events 
            SET customer_id = ?, visitor_id = ?, is_staff = 1 
            WHERE customer_id = ? OR visitor_id = ?
        """, (new_id, new_id, old_id, old_id))
        # Update anomalies
        cursor.execute("UPDATE anomalies SET description = REPLACE(description, ?, ?) WHERE description LIKE ?", (old_id, new_id, f"%{old_id}%"))
        conn.commit()
        print(f"  [STAFF DETECTED] Retrospectively updated {old_id} to {new_id} in SQLite database.")
    except Exception as e:
        print(f"  [ERROR] Failed to retrospectively update staff: {e}")
        conn.rollback()
    finally:
        conn.close()

def run_pipeline():
    print("Initializing Stateful Re-ID Video Processing Pipeline...")
    database.init_db()
    
    # Initialize global Re-ID engine
    reid_engine = GlobalReIDEngine()
    
    # Initialize HOG
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    
    # Base simulation date (matches transactions date April 10, 2026)
    sim_base_date = datetime(2026, 4, 10, 16, 40, 0)
    
    for cam_name, cam_info in CAMERAS.items():
        video_file = f"{cam_name}.mp4"
        video_path = os.path.join(VIDEO_DIR, video_file)
        
        if not os.path.exists(video_path):
            print(f"Video file not found: {video_path}. Skipping.")
            continue
            
        print(f"\nProcessing {video_file} with Multi-Camera Re-ID...")
        cap = cv2.VideoCapture(video_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps == 0:
            fps = 30.0
            
        frame_idx = 0
        tracker = CentroidTracker(max_disappeared=5)
        
        customer_starts = {} # global_id -> start_time
        customer_last_seen = {} # global_id -> last_seen_time
        
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
                
            frame_idx += 1
            if frame_idx % FRAME_SKIP != 0:
                continue
                
            # Current simulated timestamp
            sec_elapsed = frame_idx / fps
            sim_time = sim_base_date + timedelta(seconds=sec_elapsed)
            sim_time_str = sim_time.isoformat()
            
            # Downscale frame
            resized = cv2.resize(frame, (SCALE_WIDTH, SCALE_HEIGHT))
            
            # Run detection
            boxes, weights = hog.detectMultiScale(resized, winStride=(8, 8), padding=(8, 8), scale=1.05)
            
            valid_boxes = []
            for i, box in enumerate(boxes):
                if i < len(weights) and weights[i] >= 0.2:
                    x, y, w, h = box
                    valid_boxes.append((x, y, x + w, y + h))
                    
            tracked_objects = tracker.update(valid_boxes)
            
            current_active_local_ids = list(tracked_objects.keys())
            
            # Map active local IDs to unified Global IDs
            current_active_global_ids = []
            for obj_id in current_active_local_ids:
                bbox = tracker.bboxes[obj_id]
                global_id = reid_engine.get_global_id(cam_info["id"], obj_id, resized, bbox, sim_time)
                current_active_global_ids.append(global_id)
            
            # Check for crowd congestion anomaly using unique global customer counts
            unique_globals = set(current_active_global_ids)
            if len(unique_globals) >= 4:
                desc = f"High customer density ({len(unique_globals)} people) in {cam_info['name']}."
                database.log_anomaly(
                    anomaly_type="crowd_congestion",
                    description=desc,
                    camera_id=cam_info["id"],
                    severity="medium",
                    timestamp=sim_time_str
                )
                print(f"  [ANOMALY] {desc}")
                
            for obj_id, global_id in zip(current_active_local_ids, current_active_global_ids):
                if global_id not in customer_starts:
                    customer_starts[global_id] = sim_time
                    customer_last_seen[global_id] = sim_time
                    
                    event_type = "entry" if cam_info["id"] == "CAM_1" else "zone_entry"
                    is_currently_staff = reid_engine.sessions[global_id]['is_staff']
                    active_id = global_id.replace("global_cust_", "staff_") if is_currently_staff else global_id
                    
                    database.log_event(
                        customer_id=active_id,
                        camera_id=cam_info["id"],
                        zone=cam_info["zone"],
                        event_type=event_type,
                        timestamp=sim_time_str,
                        metadata={"confidence": "HOG_Detector"}
                    )
                    print(f"  {sim_time.strftime('%H:%M:%S')} - Customer {active_id} entered {cam_info['name']}")
                else:
                    customer_last_seen[global_id] = sim_time
                    
                    dwell = (sim_time - customer_starts[global_id]).total_seconds()
                    
                    # Check for employee staff member (Dwell > 50s at billing counter represent checkout worker)
                    if cam_info["id"] == "CAM_5" and dwell > 50.0 and not reid_engine.sessions[global_id]['is_staff']:
                        reid_engine.sessions[global_id]['is_staff'] = True
                        staff_id = global_id.replace("global_cust_", "staff_")
                        flag_staff_in_db(global_id, staff_id)
                        
                    is_currently_staff = reid_engine.sessions[global_id]['is_staff']
                    active_id = global_id.replace("global_cust_", "staff_") if is_currently_staff else global_id
                    
                    if cam_info["id"] == "CAM_5" and dwell > 60:
                        desc = f"Customer {active_id} waiting at checkout for {int(dwell)}s (possible queue delay)."
                        database.log_anomaly(
                            anomaly_type="queue_delay",
                            description=desc,
                            camera_id="CAM_5",
                            severity="medium",
                            timestamp=sim_time_str
                        )
                        print(f"  [ANOMALY] {desc}")
                        
                    if cam_info["id"] == "CAM_4" and dwell > 45:
                        desc = f"Customer {active_id} dwelling in Fragrance Section for {int(dwell)}s."
                        database.log_anomaly(
                            anomaly_type="suspicious_dwell",
                            description=desc,
                            camera_id="CAM_4",
                            severity="low",
                            timestamp=sim_time_str
                        )
                        print(f"  [ANOMALY] {desc}")
                        
            # Check for exits
            for global_id in list(customer_starts.keys()):
                last_seen = customer_last_seen[global_id]
                buffer_sec = (FRAME_SKIP / fps) * 4
                if (sim_time - last_seen).total_seconds() > buffer_sec:
                    dwell_sec = (last_seen - customer_starts[global_id]).total_seconds()
                    
                    event_type = "exit" if cam_info["id"] == "CAM_1" else "zone_exit"
                    is_currently_staff = reid_engine.sessions[global_id]['is_staff']
                    active_id = global_id.replace("global_cust_", "staff_") if is_currently_staff else global_id
                    
                    database.log_event(
                        customer_id=active_id,
                        camera_id=cam_info["id"],
                        zone=cam_info["zone"],
                        event_type=event_type,
                        dwell_time=round(dwell_sec, 2),
                        timestamp=last_seen.isoformat(),
                        metadata={"final_dwell_seconds": round(dwell_sec, 2)}
                    )
                    print(f"  {last_seen.strftime('%H:%M:%S')} - Customer {active_id} left {cam_info['name']} (Dwell: {dwell_sec:.1f}s)")
                    del customer_starts[global_id]
                    del customer_last_seen[global_id]
                    
        cap.release()
        print(f"Finished processing {cam_name}.mp4.")
 
    print("\nPipeline execution completed successfully!")

if __name__ == "__main__":
    run_pipeline()
