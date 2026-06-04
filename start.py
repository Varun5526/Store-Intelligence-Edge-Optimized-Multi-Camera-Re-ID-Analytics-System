import subprocess
import sys
import time

print("[INFO] Starting Purplle Store Intelligence Multi-Process Launcher...")

print("[1/2] Launching FastAPI Backend on port 8000...")
api_proc = subprocess.Popen([
    sys.executable, "-m", "uvicorn", "main:app", 
    "--host", "0.0.0.0", 
    "--port", "8000"
])

print("[2/2] Launching Streamlit Live Dashboard on port 8501...")
dash_proc = subprocess.Popen([
    sys.executable, "-m", "streamlit", "run", "dashboard.py", 
    "--server.port", "8501", 
    "--server.address", "0.0.0.0",
    "--server.headless", "true"
])

print("[INFO] Both processes are running. Monitoring process health...")

try:
    while True:
        time.sleep(1)
        api_status = api_proc.poll()
        dash_status = dash_proc.poll()
        
        if api_status is not None:
            print(f"[ERROR] FastAPI server exited unexpectedly with code {api_status}!")
            dash_proc.terminate()
            sys.exit(api_status)
            
        if dash_status is not None:
            print(f"[ERROR] Streamlit dashboard exited unexpectedly with code {dash_status}!")
            api_proc.terminate()
            sys.exit(dash_status)
            
except KeyboardInterrupt:
    print("\n[INFO] KeyboardInterrupt received. Gracefully terminating all processes...")
    api_proc.terminate()
    dash_proc.terminate()
    api_proc.wait()
    dash_proc.wait()
    print("[INFO] All processes stopped successfully.")
