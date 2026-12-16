"""Manage a detached loopback web service independently of the launching session."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "output/web_demo"


def health(port):
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.get(f"http://127.0.0.1:{port}/api/health", timeout=2)
        response.raise_for_status()
        result = response.json()
        return result if isinstance(result, dict) and result.get("status") == "ready" else None
    except (requests.RequestException, ValueError):
        return None
    finally:
        session.close()


def owned_process(state):
    """Check the saved PID and Linux start time before signalling any process."""
    try:
        process = Path("/proc") / str(int(state["pid"]))
        command = (process / "cmdline").read_bytes().split(b"\0")
        return (b"web_demo.server" in command and
                (process / "stat").read_text().split()[21] == state["start_time"])
    except (OSError, ValueError, KeyError, IndexError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "status", "stop"])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--device", default="cuda:1")
    parser.add_argument("--startup-timeout", type=int, default=180)
    args = parser.parse_args()
    RUNTIME.mkdir(exist_ok=True, parents=True)
    state_path = RUNTIME / f"service_{args.port}.json"
    log_path = RUNTIME / f"server_{args.port}.log"
    try:
        state = json.loads(state_path.read_text())
    except (OSError, ValueError):
        state = {}
    current = health(args.port)
    if args.action == "status":
        print(json.dumps({"running": bool(current), "owned_process": owned_process(state),
                          "pid": state.get("pid"), "health": current, "log": str(log_path)},
                         ensure_ascii=False, indent=2))
        raise SystemExit(0 if current else 1)
    if args.action == "stop":
        if owned_process(state):
            os.kill(state["pid"], signal.SIGTERM)
            print(f"Stopped this service: PID {state['pid']}")
        else:
            print("No matching managed process; no process was signalled.")
        return
    if current:
        print(f"Already ready: http://127.0.0.1:{args.port}")
        return
    if owned_process(state):
        raise SystemExit(f"The service is still starting (PID {state['pid']}); see {log_path}")

    environment = os.environ.copy()
    environment.setdefault("OMP_NUM_THREADS", "3")
    with log_path.open("ab", buffering=0) as log:
        process = subprocess.Popen(
            [sys.executable, "-u", "-B", "-m", "web_demo.server", "--host", "127.0.0.1",
             "--port", str(args.port), "--device", args.device],
            cwd=str(ROOT), env=environment, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
        )
    state = {"pid": process.pid,
             "start_time": (Path("/proc") / str(process.pid) / "stat").read_text().split()[21],
             "port": args.port, "device": args.device, "log": str(log_path)}
    state_path.write_text(json.dumps(state, indent=2))
    print(f"Detached service started: PID {process.pid}; log: {log_path}", flush=True)
    for _ in range(args.startup_timeout):
        if process.poll() is not None:
            raise SystemExit(f"Service exited ({process.returncode}); inspect {log_path}")
        current = health(args.port)
        if current:
            print(f"Ready: http://127.0.0.1:{args.port}", flush=True)
            print(json.dumps(current, ensure_ascii=False), flush=True)
            return
        time.sleep(1)
    raise SystemExit(f"Model is still loading; inspect {log_path} or run status")


if __name__ == "__main__":
    main()
