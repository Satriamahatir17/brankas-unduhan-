"""Aplikasi web pengunduh media (tanpa bot Telegram).

Jalankan:  python3 app.py            -> http://localhost:8765
Opsional:  APP_PASSWORD=rahasia PORT=8765 python3 app.py

Tempel link halaman -> server mencari video/gambar di halaman itu,
mengunduhnya (antrean 1-per-1), lalu file muncul di "Brankas Unduhan"
untuk diputar / diunduh ke HP atau PC.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

from extractor import USER_AGENT, MediaCandidate, assert_public_url, extract_media

PORT = int(os.environ.get("PORT", "8765"))
PASSWORD = os.environ.get("APP_PASSWORD", "")
DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "downloads"))
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
work_queue: "queue.Queue[str]" = queue.Queue()


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def filename_for(candidate: MediaCandidate) -> str:
    name = Path(urlparse(candidate.url).path).name
    if not name or "." not in name:
        digest = hashlib.md5(candidate.url.encode()).hexdigest()
        ext = ".mp4" if candidate.kind in ("video", "hls") else ".jpg"
        name = f"{digest}{ext}"
    if candidate.kind == "hls":
        name = str(Path(name).with_suffix(".mp4"))
    return name


def update_job(job_id: str, **fields) -> None:
    with jobs_lock:
        jobs[job_id].update(fields)


def download_direct(job_id: str, candidate: MediaCandidate, referer: str) -> Path:
    assert_public_url(candidate.url)
    dest = DOWNLOAD_DIR / filename_for(candidate)
    headers = {"User-Agent": USER_AGENT, "Referer": referer}
    with requests.get(candidate.url, headers=headers, stream=True,
                      timeout=60) as resp:
        resp.raise_for_status()
        assert_public_url(resp.url)
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=256 * 1024):
                fh.write(chunk)
                done += len(chunk)
                update_job(job_id, downloaded=done, total=total,
                           size_label=human_size(done))
    return dest


def download_hls(candidate: MediaCandidate, referer: str) -> Path:
    assert_public_url(candidate.url)
    dest = DOWNLOAD_DIR / filename_for(candidate)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-headers", f"User-Agent: {USER_AGENT}\r\nReferer: {referer}\r\n",
        "-i", candidate.url, "-c", "copy", "-bsf:a", "aac_adtstoasc",
        str(dest),
    ]
    subprocess.run(cmd, check=True, timeout=3600)
    return dest


def process_job(job_id: str) -> None:
    with jobs_lock:
        page_url = jobs[job_id]["url"]
    try:
        update_job(job_id, status="mencari", message="Mencari media...")
        candidates = extract_media(page_url)
        if not candidates:
            update_job(job_id, status="gagal",
                       message="Media tidak ditemukan (mungkin butuh login/DRM).")
            return
        cand = candidates[0]
        update_job(job_id, status="mengunduh", kind=cand.kind,
                   message=f"Mengunduh dari {urlparse(cand.url).netloc}...")
        if cand.kind == "hls":
            path = download_hls(cand, referer=page_url)
        else:
            path = download_direct(job_id, cand, referer=page_url)
        size = path.stat().st_size
        update_job(job_id, status="selesai", filename=path.name,
                   downloaded=size, total=size, size_label=human_size(size),
                   message="Selesai")
    except Exception as exc:
        update_job(job_id, status="gagal", message=str(exc))


def worker() -> None:
    while True:
        job_id = work_queue.get()
        try:
            process_job(job_id)
        finally:
            work_queue.task_done()


HTML = """<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Brankas Unduhan</title>
<style>
  body{font-family:ui-monospace,Menlo,Consolas,monospace;background:#f4f8ff;
       color:#173a5e;margin:0;padding:16px}
  .wrap{max-width:720px;margin:auto}
  .card{background:#fff;border:3px solid #2b6fe3;padding:18px;margin-bottom:14px}
  h1{color:#2b6fe3;letter-spacing:3px;margin:0;font-size:30px;line-height:1.25}
  .sub{color:#5b6b7a;margin-top:6px}
  .row{display:flex;gap:10px;flex-wrap:wrap}
  input[type=url]{flex:1;min-width:220px;padding:14px;border:2px solid #b9d2f2;
       font:inherit;background:#fff}
  button{padding:14px 20px;border:0;background:#2b6fe3;color:#fff;
       font:inherit;font-weight:700;cursor:pointer;letter-spacing:1px}
  .job{background:#fff;border:3px solid #35b36b;padding:16px;margin-bottom:12px}
  .job.gagal{border-color:#d9534f}.job.mengunduh,.job.mencari{border-color:#2b6fe3}
  .name{font-weight:700;word-break:break-all}
  .meta{color:#5b6b7a;margin:6px 0}
  .bar{height:10px;background:#e3edfb}.bar>i{display:block;height:100%;
       background:#35b36b;width:0;transition:width .4s}
  a.btn{display:inline-block;padding:10px 18px;background:#dff0ff;color:#173a5e;
       text-decoration:none;font-weight:700;margin:8px 8px 0 0}
  .empty{color:#5b6b7a;text-align:center;padding:28px}
</style></head><body><div class="wrap">
  <div class="card">
    <h1>BRANKAS<br>UNDUHAN</h1>
    <div class="sub" id="summary">0 selesai · 0 aktif · antrean 1-per-1</div>
  </div>
  <div class="card">
    <form id="form" class="row">
      <input type="url" id="url" required
             placeholder="Tempel link halaman video/gambar di sini...">
      <button type="submit">UNDUH</button>
    </form>
    <div class="sub">Tanpa bot Telegram. Link langsung .mp4/.jpg juga bisa.</div>
  </div>
  <div id="list"><div class="empty">Belum ada unduhan.</div></div>
</div>
<script>
const list=document.getElementById('list'), summary=document.getElementById('summary');
async function refresh(){
  const jobs=await (await fetch('/api/jobs')).json();
  const done=jobs.filter(j=>j.status==='selesai').length;
  const active=jobs.filter(j=>['antre','mencari','mengunduh'].includes(j.status)).length;
  summary.textContent=`${done} selesai · ${active} aktif · antrean 1-per-1`;
  if(!jobs.length){list.innerHTML='<div class="empty">Belum ada unduhan.</div>';return;}
  list.innerHTML=jobs.slice().reverse().map(j=>{
    const pct=j.total?Math.round(j.downloaded*100/j.total):0;
    const title=j.filename||j.url;
    const actions=j.status==='selesai'
      ? `<a class="btn" href="/files/${encodeURIComponent(j.filename)}">▶ PUTAR / BUKA</a>
         <a class="btn" href="/files/${encodeURIComponent(j.filename)}" download>⬇ SIMPAN KE PERANGKAT</a>`:'';
    return `<div class="job ${j.status}">
      <div class="name">${title}</div>
      <div class="meta">${j.status.toUpperCase()} · ${j.size_label||''} ${j.message||''}</div>
      <div class="bar"><i style="width:${pct}%"></i></div>${actions}</div>`;
  }).join('');
}
document.getElementById('form').addEventListener('submit',async e=>{
  e.preventDefault();
  const url=document.getElementById('url').value.trim();
  await fetch('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({url})});
  document.getElementById('url').value=''; refresh();
});
refresh(); setInterval(refresh,2000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # senyap
        pass

    def _authorized(self) -> bool:
        if not PASSWORD:
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                decoded = base64.b64decode(header[6:]).decode()
                return decoded.split(":", 1)[-1] == PASSWORD
            except Exception:
                return False
        return False

    def _send(self, code: int, body: bytes, content_type: str,
              extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        if not self._authorized():
            self._send(401, b"Perlu kata sandi.", "text/plain",
                       {"WWW-Authenticate": 'Basic realm="Brankas Unduhan"'})
            return
        path = urlparse(self.path).path
        if path == "/":
            self._send(200, HTML.encode(), "text/html; charset=utf-8")
        elif path == "/api/jobs":
            with jobs_lock:
                self._json(200, list(jobs.values()))
        elif path.startswith("/files/"):
            name = Path(unquote(path[len("/files/"):])).name
            file_path = DOWNLOAD_DIR / name
            if not file_path.is_file():
                self._json(404, {"error": "file tidak ada"})
                return
            suffix = file_path.suffix.lower()
            ctype = {".mp4": "video/mp4", ".webm": "video/webm",
                     ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                     ".png": "image/png", ".webp": "image/webp",
                     ".gif": "image/gif"}.get(suffix, "application/octet-stream")
            self._send(200, file_path.read_bytes(), ctype)
        else:
            self._json(404, {"error": "tidak ditemukan"})

    def do_POST(self):
        if not self._authorized():
            self._json(401, {"error": "perlu kata sandi"})
            return
        if urlparse(self.path).path != "/api/jobs":
            self._json(404, {"error": "tidak ditemukan"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            url = str(data.get("url", "")).strip()
            assert_public_url(url)
        except Exception as exc:
            self._json(400, {"error": str(exc)})
            return
        job_id = uuid.uuid4().hex[:12]
        with jobs_lock:
            jobs[job_id] = {
                "id": job_id, "url": url, "status": "antre",
                "message": "Menunggu antrean...", "filename": "",
                "kind": "", "downloaded": 0, "total": 0, "size_label": "",
                "created": time.time(),
            }
        work_queue.put(job_id)
        self._json(201, {"id": job_id})


def main() -> None:
    threading.Thread(target=worker, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Brankas Unduhan jalan di http://localhost:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
