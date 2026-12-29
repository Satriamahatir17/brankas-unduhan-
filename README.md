# Brankas Unduhan (Aplikasi Web)

Versi web dari pengunduh media — **tanpa bot Telegram**, jadi tidak ada
urusan akun Telegram sama sekali.

## Cara pakai

1. Jalankan servernya:

   ```bash
   pip install -r requirements.txt
   python3 app.py
   ```

2. Buka `http://localhost:8765` di browser HP/PC.
3. Tempel link halaman yang ada video/gambarnya, tekan **UNDUH**.
4. File masuk antrean 1-per-1, progresnya terlihat, dan setelah selesai
   muncul di daftar untuk **diputar** atau **disimpan ke perangkat**.

## Catatan

- Untuk dipakai dari HP di luar jaringan rumah, servernya perlu ditaruh
  di tempat yang online (mis. komputer Maxwell / VPS) dan dilindungi
  kata sandi: `APP_PASSWORD=rahasia python3 app.py`
- Tidak ada batas 50 MB seperti bot Telegram; batasnya hanya ruang
  penyimpanan server dan kuota internet saat mengunduh ke perangkat.
- Sama seperti versi bot: media yang butuh login akun tertentu atau
  terenkripsi DRM tidak bisa diambil hanya dari link.
- HLS `.m3u8` digabung jadi MP4 memakai `ffmpeg`.

## Menjadikannya web asli (online, bisa dibuka dari mana saja)

Zip ini bukan web yang bisa langsung dibuka; isinya kode yang harus
dijalankan di server. Cara paling mudah tanpa VPS:

1. Buat akun GitHub, buat repository baru, unggah isi folder ini
   (`app.py`, `extractor.py`, `requirements.txt`, `Dockerfile`,
   `render.yaml`, `Procfile`, `README.md`).
2. Buat akun di Render.com, pilih **New → Blueprint**, hubungkan
   repository tadi. Render membaca `render.yaml` + `Dockerfile` dan
   membangun aplikasinya otomatis (termasuk memasang ffmpeg).
3. Setelah deploy selesai, Render memberi alamat seperti
   `https://brankas-unduhan.onrender.com` — itulah web aslinya.
4. Kata sandi login dibuat otomatis sebagai environment variable
   `APP_PASSWORD`; lihat nilainya di dashboard Render → Environment.
   Saat membuka web-nya, browser akan meminta username (isi bebas)
   dan kata sandi itu.

Catatan hosting gratis: server bisa "tidur" saat tidak dipakai
(bangun lagi ±1 menit saat dibuka) dan file di folder `downloads/`
bisa hilang saat server restart — jadi segera simpan file hasil
unduhan ke perangkatmu. Untuk pemakaian serius, pakai VPS.
