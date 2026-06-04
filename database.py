import sqlite3
import pandas as pd
import os
import json
import uuid
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "store_intelligence.db")
CSV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "Brigade_Bangalore_10_April_26 (1)bc6219c.csv")

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    print(f"Initializing database at: {DB_PATH}")
    # Ensure data directory exists
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 1. Create events table (aligned with official schema + backwards compatibility)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS events (
        event_id TEXT PRIMARY KEY,
        store_id TEXT NOT NULL,
        camera_id TEXT NOT NULL,
        visitor_id TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        zone_id TEXT,
        zone TEXT,
        dwell_ms INTEGER,
        dwell_time REAL,
        is_staff BOOLEAN NOT NULL DEFAULT 0,
        confidence REAL NOT NULL DEFAULT 1.0,
        metadata TEXT
    )
    """)
    
    # 2. Create anomalies table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS anomalies (
        anomaly_id TEXT PRIMARY KEY,
        store_id TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        anomaly_type TEXT NOT NULL,
        description TEXT NOT NULL,
        camera_id TEXT NOT NULL,
        severity TEXT NOT NULL,
        suggested_action TEXT
    )
    """)
    
    # 3. Create orders table (synced from CSV, supports both POS schema and full retail CSV schema)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id TEXT NOT NULL,
        transaction_id TEXT NOT NULL,
        coupon_code TEXT,
        offer_name TEXT,
        discount_code TEXT,
        invoice_number TEXT,
        invoice_type TEXT,
        order_date TEXT NOT NULL,
        order_time TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        store_id TEXT NOT NULL,
        store_name TEXT,
        city TEXT,
        customer_name TEXT,
        customer_number TEXT,
        sku TEXT,
        product_id TEXT,
        ean TEXT,
        product_name TEXT,
        brand_name TEXT,
        dep_name TEXT,
        sub_category TEXT,
        qty INTEGER NOT NULL DEFAULT 1,
        GMV REAL,
        NMV REAL,
        total_amount REAL NOT NULL,
        basket_value_inr REAL NOT NULL,
        taxable_amt REAL,
        tax_amt REAL
    )
    """)
    
    # Create indexes for optimal lookup performance
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_visitor ON events(visitor_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_customer ON events(customer_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_query ON events(camera_id, event_type)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_store ON events(store_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_anomalies_store ON anomalies(store_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_store ON orders(store_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_dep ON orders(dep_name)")
    
    conn.commit()
    
    # Sync transaction data from CSV if orders table is empty
    cursor.execute("SELECT COUNT(*) FROM orders")
    count = cursor.fetchone()[0]
    
    if count == 0 and os.path.exists(CSV_PATH):
        print(f"Syncing transactions from: {CSV_PATH}")
        try:
            df = pd.read_csv(CSV_PATH)
            mapped_rows = []
            for _, row in df.iterrows():
                o_id = str(row.get('order_id', ''))
                t_id = str(row.get('transaction_id', o_id))
                
                # Format dates and times into unified ISO string
                order_date = str(row.get('order_date', '10-04-2026'))
                order_time = str(row.get('order_time', '12:00:00'))
                
                # standard parser for DD-MM-YYYY format
                try:
                    dt = datetime.strptime(f"{order_date} {order_time}", "%d-%m-%Y %H:%M:%S")
                except ValueError:
                    try:
                        dt = datetime.strptime(f"{order_date} {order_time}", "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        dt = datetime.now()
                
                ts_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                
                store_id = str(row.get('store_id', 'ST1008'))
                tot_amt = float(row.get('total_amount', 0)) if not pd.isna(row.get('total_amount')) else 0.0
                basket_val = float(row.get('basket_value_inr', tot_amt)) if not pd.isna(row.get('basket_value_inr')) else tot_amt
                
                mapped_rows.append((
                    o_id,
                    t_id,
                    str(row.get('coupon_code', '')) if not pd.isna(row.get('coupon_code')) else None,
                    str(row.get('offer_name', '')) if not pd.isna(row.get('offer_name')) else None,
                    str(row.get('discount_code', '')) if not pd.isna(row.get('discount_code')) else None,
                    str(row.get('invoice_number', '')) if not pd.isna(row.get('invoice_number')) else None,
                    str(row.get('invoice_type', '')) if not pd.isna(row.get('invoice_type')) else None,
                    order_date,
                    order_time,
                    ts_iso,
                    store_id,
                    str(row.get('store_name', 'Brigade Road')),
                    str(row.get('city', 'Bangalore')),
                    str(row.get('customer_name', 'Anonymous')) if not pd.isna(row.get('customer_name')) else None,
                    str(row.get('customer_number', '')) if not pd.isna(row.get('customer_number')) else None,
                    str(row.get('sku', '')),
                    str(row.get('product_id', '')),
                    str(row.get('ean', '')) if not pd.isna(row.get('ean')) else None,
                    str(row.get('product_name', '')) if not pd.isna(row.get('product_name')) else None,
                    str(row.get('brand_name', '')) if not pd.isna(row.get('brand_name')) else None,
                    str(row.get('dep_name', '')),
                    str(row.get('sub_category', '')) if not pd.isna(row.get('sub_category')) else None,
                    int(row.get('qty', 1)) if not pd.isna(row.get('qty')) else 1,
                    float(row.get('GMV', 0)) if not pd.isna(row.get('GMV')) else 0.0,
                    float(row.get('NMV', 0)) if not pd.isna(row.get('NMV')) else 0.0,
                    tot_amt,
                    basket_val,
                    float(row.get('taxable_amt', 0)) if not pd.isna(row.get('taxable_amt')) else 0.0,
                    float(row.get('tax_amt', 0)) if not pd.isna(row.get('tax_amt')) else 0.0
                ))
            
            cursor.executemany("""
            INSERT INTO orders (
                order_id, transaction_id, coupon_code, offer_name, discount_code, invoice_number, invoice_type,
                order_date, order_time, timestamp, store_id, store_name, city, customer_name, customer_number,
                sku, product_id, ean, product_name, brand_name, dep_name, sub_category, qty,
                GMV, NMV, total_amount, basket_value_inr, taxable_amt, tax_amt
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, mapped_rows)
            conn.commit()
            print(f"Synced {len(mapped_rows)} transaction lines successfully!")
        except Exception as e:
            print("Error syncing transactions:", e)
            conn.rollback()
            
    conn.close()

def log_event(visitor_id=None, camera_id=None, zone_id=None, event_type=None,
              dwell_ms=None, metadata=None, timestamp=None, event_id=None,
              store_id="ST1008", is_staff=False, confidence=1.0,
              # Backwards compatibility parameters:
              customer_id=None, zone=None, dwell_time=None):
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Mapping inputs with backwards-compatibility logic
    ev_id = event_id if event_id else str(uuid.uuid4())
    ts = timestamp if timestamp else datetime.now().isoformat()
    
    vis_id = visitor_id if visitor_id else (customer_id if customer_id else "VIS_unknown")
    cam_id = camera_id if camera_id else "CAM_unknown"
    z_id = zone_id if zone_id else (zone if zone else "unknown_zone")
    
    # Normalize event type to upper case
    ev_type = event_type.upper() if event_type else "ENTRY"
    if ev_type == "ZONE_ENTRY":
        ev_type = "ZONE_ENTER"
        
    dw_ms = dwell_ms if dwell_ms is not None else (int(dwell_time * 1000) if dwell_time is not None else None)
    dw_sec = dwell_time if dwell_time is not None else (float(dw_ms / 1000.0) if dw_ms is not None else None)
    
    metadata_str = json.dumps(metadata) if isinstance(metadata, dict) else (metadata if metadata else None)
    
    cursor.execute("""
    INSERT INTO events (
        event_id, store_id, camera_id, visitor_id, customer_id, event_type, 
        timestamp, zone_id, zone, dwell_ms, dwell_time, is_staff, confidence, metadata
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (ev_id, store_id, cam_id, vis_id, vis_id, ev_type, ts, z_id, z_id, dw_ms, dw_sec, int(is_staff), confidence, metadata_str))
    
    conn.commit()
    conn.close()
    return ev_id

def log_anomaly(anomaly_type, description, camera_id, severity="low", timestamp=None, store_id="ST1008", suggested_action=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    anomaly_id = str(uuid.uuid4())
    ts = timestamp if timestamp else datetime.now().isoformat()
    
    action = suggested_action if suggested_action else f"Inspect {camera_id} zone conditions immediately."
    
    cursor.execute("""
    INSERT INTO anomalies (anomaly_id, store_id, timestamp, anomaly_type, description, camera_id, severity, suggested_action)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (anomaly_id, store_id, ts, anomaly_type, description, camera_id, severity, action))
    
    conn.commit()
    conn.close()
    return anomaly_id

if __name__ == "__main__":
    init_db()
