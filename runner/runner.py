"""Вычислитель Лоцмана: выполняет Python-задания из /jobs в изоляции.

Контейнер без сети и секретов. Каждое задание копируется во временную папку и
запускается от отдельного пользователя с лимитами CPU, памяти, файлов и времени.
"""
import json
import os
import resource
import shutil
import subprocess
import time

JOBS = os.environ.get("JOBS", "/jobs")
UID = 10003
WALL = 90
MAX_FILES, MAX_FILE = 12, 25 * 1024 * 1024

PRELUDE = '''import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams.update({"font.family": "DejaVu Sans", "figure.dpi": 120, "axes.grid": True, "grid.alpha": .3})
'''


def limits():
    os.setgid(UID)
    os.setuid(UID)
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    resource.setrlimit(resource.RLIMIT_AS, (1536 * 2 ** 20, 1536 * 2 ** 20))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE, MAX_FILE))
    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    os.setsid()


def cleanup():
    """Убить все процессы песочницы и удалить её файлы во /tmp."""
    import signal
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/status") as f:
                uid = next(l for l in f if l.startswith("Uid:")).split()[1]
            if int(uid) == UID:
                os.kill(int(pid), signal.SIGKILL)
        except Exception:
            pass
    for n in os.listdir("/tmp"):
        p = os.path.join("/tmp", n)
        try:
            if os.lstat(p).st_uid == UID or n.startswith(("w_", "mpl_")):
                shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
        except Exception:
            pass


def run(job):
    src = os.path.join(JOBS, job)
    work = f"/tmp/w_{job}"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    inputs = os.path.join(src, "inputs")
    before = set()
    if os.path.isdir(inputs):
        shutil.copytree(inputs, os.path.join(work, "inputs"))
        before = {"inputs"}
    with open(os.path.join(src, "code.py"), encoding="utf-8") as f:
        code = f.read()
    with open(os.path.join(work, "main.py"), "w", encoding="utf-8") as f:
        f.write(PRELUDE + code)
    before |= {"main.py"}
    for root, dirs, files in os.walk(work):
        os.chown(root, UID, UID)
        for n in files:
            os.chown(os.path.join(root, n), UID, UID)
    t0 = time.time()
    try:
        p = subprocess.run(["python", "main.py"], cwd=work, capture_output=True, timeout=WALL, preexec_fn=limits,
                           env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": work, "MPLCONFIGDIR": "/tmp/mpl_" + job,
                                "PYTHONIOENCODING": "utf-8"})
        ok, out, err = p.returncode == 0, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        ok, out, err = False, "", f"Превышено время выполнения ({WALL} с)"
    outdir = os.path.join(src, "out")
    os.makedirs(outdir, exist_ok=True)
    files = []
    for n in sorted(os.listdir(work)):
        path = os.path.join(work, n)
        if n in before or not os.path.isfile(path) or n.startswith("."):
            continue
        if len(files) >= MAX_FILES or os.path.getsize(path) > MAX_FILE:
            continue
        shutil.copy(path, os.path.join(outdir, n))
        files.append(n)
    shutil.rmtree(work, ignore_errors=True)
    cleanup()
    res = {"ok": ok, "stdout": out[-8000:], "stderr": err[-4000:].replace(work, "."), "files": files,
           "seconds": round(time.time() - t0, 2)}
    tmp = os.path.join(src, "result.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    os.chmod(tmp, 0o644)
    os.chown(tmp, 10001, 10001)
    for root, dirs, fs in os.walk(outdir):
        os.chown(root, 10001, 10001)
        for n in fs:
            os.chown(os.path.join(root, n), 10001, 10001)
    os.replace(tmp, os.path.join(src, "result.json"))


def main():
    os.makedirs(JOBS, exist_ok=True)
    print("runner ready", flush=True)
    while True:
        for job in sorted(os.listdir(JOBS)):
            d = os.path.join(JOBS, job)
            if os.path.isfile(os.path.join(d, "job.json")) and not os.path.exists(os.path.join(d, "result.json")):
                try:
                    run(job)
                except Exception as e:
                    with open(os.path.join(d, "result.json"), "w") as f:
                        json.dump({"ok": False, "stdout": "", "stderr": f"Ошибка вычислителя: {e}", "files": []}, f)
        time.sleep(0.3)


if __name__ == "__main__":
    main()
