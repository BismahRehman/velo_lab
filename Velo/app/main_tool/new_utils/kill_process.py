import signal
import os
import time
from ...api.endpoints.stop_recipe import RUNNING_PROCESSES, PROCESS_LOCK, RecipeState
import psutil


def cleanup_running_recipes():
    print("\n🧹 Running cleanup_on_shutdown...")
    import multiprocessing
    active_children = multiprocessing.active_children()
    print(f"Active children: {active_children}")

    for proc in active_children:
        print(f"Killing process PID={proc.pid}")
        proc.terminate()
        proc.join(timeout=3)

    # Optional safety net
    parent = psutil.Process(os.getpid())
    for child in parent.children(recursive=True):
        print(f"Force killing orphan PID={child.pid}")
        try:
            child.kill()
        except Exception:
            pass

    print("✅ Cleanup complete")

