"""Manual desktop worker. Keep the entire search tree in a disposable Windows job."""
import base64
import ctypes as c
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time


def send(**fields):
    print(json.dumps(fields, ensure_ascii=True), file=sys.__stdout__, flush=True)


def contain():
    # Extended limit info starts with BASIC_LIMIT_INFORMATION on Win64.
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = c.c_void_p
    job = c.c_void_p(kernel.CreateJobObjectW(None, None))
    info = c.create_string_buffer(144 if c.sizeof(c.c_void_p) == 8 else 112)
    c.c_uint32.from_buffer(info, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
    if not (job and kernel.SetInformationJobObject(job, 9, info, len(info))
            and kernel.AssignProcessToJobObject(job, c.c_void_p(-1))):
        raise OSError("Job isolation unavailable")


def supervise():
    stream = sys.stdin.buffer
    request = json.loads(stream.readline(32768))
    size = int(request.get("size", 0))
    if not 0 <= size <= 1024**3:
        raise ValueError()
    with tempfile.TemporaryDirectory(prefix="vsc-published-") as folder:
        root = Path(folder)
        if size:
            with (root / "reference.mp4").open("xb") as target:
                while target.tell() < size:
                    line = stream.readline(512000)
                    if not line:
                        return
                    chunk = base64.b64decode(json.loads(line), validate=True)
                    if not chunk or len(chunk) > size - target.tell():
                        raise ValueError()
                    target.write(chunk)
        stopped = threading.Event()

        def watch():
            try:
                os.read(0, 1)
            finally:
                stopped.set()

        threading.Thread(target=watch, daemon=True).start()
        child = subprocess.Popen([sys.executable, "-IBu", __file__, folder],
                                 stdin=subprocess.PIPE, stdout=sys.stdout, stderr=sys.stderr, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            child.stdin.write(json.dumps(request).encode())
            child.stdin.close()
            until = time.monotonic() + 1200
            while child.poll() is None:
                if stopped.wait(.2) or time.monotonic() > until:
                    if not stopped.is_set():
                        send(error="Search time limit reached. Try a shorter clip.")
                    return
            if child.returncode:
                send(error="Search interrupted. Check the Finder runtime and available disk space.")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        try:
            supervise()
        except OSError:
            send(error="Check temporary storage. Some temporary files may remain.")
        except Exception:
            send(error="Could not receive the selected file.")
    else:
        contain()
        finder = Path(__file__).resolve().parents[2] / "Video-Source-Finder"
        sys.path[:0] = [str(Path(__file__).parent), str(finder)]
        os.environ["PATH"] = str(finder / "bin") + os.pathsep + os.environ["PATH"]
        from provenance import research
        with open(os.devnull, 'w') as quiet:
            sys.stdout = quiet
            research(Path(sys.argv[1]), json.load(sys.stdin), send)
