"""Start the supplied feed and the API for local development."""
from pathlib import Path
import subprocess
import sys
import time


def main() -> int:
    root = Path(__file__).resolve().parent
    commands = [
        [sys.executable, "-X", "utf8", "feed/server.py"],
        [sys.executable, "-X", "utf8", "-m", "uvicorn", "app.main:app", "--port", "8000"],
    ]
    processes = []
    try:
        for command in commands:
            processes.append(subprocess.Popen(command, cwd=root))
        while True:
            for process in processes:
                status = process.poll()
                if status is not None:
                    return status
            time.sleep(0.25)
    except KeyboardInterrupt:
        return 0
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
