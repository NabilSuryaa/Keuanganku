# 💰 Keuanganku
### Aplikasi Pengelolaan Keuangan Pribadi Berbasis Web dengan Klasifikasi Transaksi Menggunakan Support Vector Machine

<p align="center">
  <strong>Kelola keuangan lebih mudah, terstruktur, dan cerdas.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.x-blue?logo=python" />
  <img src="https://img.shields.io/badge/Framework-Flask-black?logo=flask" />
  <img src="https://img.shields.io/badge/Machine%20Learning-SVM-orange" />
  <img src="https://img.shields.io/badge/Database-SQLite-blue" />
  <img src="https://img.shields.io/badge/Status-Development-yellow" />
</p>

---

## 📌 Tentang Proyek

**Keuanganku** merupakan aplikasi pengelolaan keuangan pribadi berbasis web yang dikembangkan untuk membantu pengguna mencatat, mengelola, dan memantau aktivitas keuangan dalam satu platform.

Aplikasi ini dilengkapi fitur klasifikasi transaksi otomatis menggunakan algoritma **Support Vector Machine (SVM)**. Sistem memanfaatkan deskripsi transaksi untuk membantu menentukan kategori pengeluaran maupun pemasukan.

Proyek ini dikembangkan sebagai bagian dari penelitian pengembangan aplikasi (*Research and Development*).

## ✨ Fitur Utama

| Fitur | Deskripsi |
|---|---|
| 📊 Dashboard | Menampilkan ringkasan kondisi keuangan |
| 💸 Transaksi | Mencatat pemasukan dan pengeluaran |
| 🤖 Klasifikasi Otomatis | Mengelompokkan transaksi menggunakan SVM |
| 🎙️ Input Suara | Mengisi draf transaksi dari ucapan bahasa Indonesia; hasil dan kategori tetap bisa diperiksa sebelum disimpan |
| 📷 Scan Struk | Membaca rincian struk menjadi beberapa baris yang bisa diperiksa, disimpan terpisah, atau digabung menjadi satu transaksi |
| 📝 Catatan Transaksi | Menambahkan catatan opsional pada transaksi manual, suara, dan scan; catatan tampil di Riwayat |
| 🏦 Rekening | Mengelola rekening dan saldo |
| 🔄 Transfer | Mencatat perpindahan saldo antar rekening |
| 📅 Anggaran | Mengatur batas per kategori untuk bulan dan tahun pilihan, dengan catatan opsional dan Undo saat dihapus |
| 🎯 Tabungan | Membuat target dan mencatat kontribusi tabungan |
| 📈 Investasi | Mencatat aset dan aktivitas investasi |
| 🔔 Notifikasi | Memberikan informasi terkait aktivitas tertentu |
| ↩️ Undo | Memulihkan data yang dihapus selama 10 detik |
| 📑 Riwayat | Memfilter catatan transaksi per bulan dan mengekspor rentang tanggal pilihan ke CSV atau Excel |
| 🧪 Penelitian | Menampilkan informasi dan log klasifikasi untuk kebutuhan evaluasi |

Halaman **Riwayat** dapat difilter berdasarkan bulan, kategori, rekening, dan deskripsi. Ekspor di halaman yang sama menerima tanggal awal dan akhir manual, sehingga dapat mengambil beberapa bulan sekaligus; ekspor mencakup transaksi pemasukan/pengeluaran, transfer, serta investasi. CSV menggabungkan semua aktivitas dalam satu tabel; Excel memisahkannya ke worksheet **Transaksi**, **Transfer**, dan **Investasi**.

Navigasi HP memakai bar bawah mengambang; gelembung kaca biru di latar dapat digeser dengan mouse atau sentuhan.

### Input suara

Di halaman **Tambah Transaksi**, pilih **Mulai bicara**, lalu ucapkan deskripsi, tanggal, nominal, dan rekening jika perlu, misalnya “makan nasi goreng sepuluh ribu pakai BCA”. Jika nama rekening cocok dengan rekening yang tersimpan, rekening otomatis dipilih dan namanya tidak dimasukkan ke deskripsi. Indikator berubah saat mikrofon aktif, suara terdeteksi, ucapan berhenti, dan draf selesai diproses. Fitur ini memakai pengenal suara yang tersedia di browser (umumnya Chrome/Edge) dan dapat memerlukan koneksi internet. Aplikasi menerima hasil teks; selalu periksa draf dan kategori sebelum menyimpan.

Dashboard menonjolkan saldo gabungan seluruh rekening, dengan pemasukan, pengeluaran, dan selisih bulan terpilih sebagai ringkasan pendamping. Grafik arus kas, pengeluaran per kategori, dan transaksi terbaru ditata dalam panel terpisah. Angka saldo menghitung naik saat halaman dibuka, batang grafik tumbuh dari bawah, gelembung kaca mengambang, dan daftar riwayat masuk bertahap. Gerakan otomatis mengikuti preferensi reduced motion perangkat.

## 🧠 Machine Learning

Salah satu komponen utama Keuanganku adalah sistem klasifikasi transaksi berbasis **Support Vector Machine (SVM)**.

Tahapan pengolahan teks meliputi:

1. Pembersihan teks (*text preprocessing*).
2. Ekstraksi fitur menggunakan TF-IDF.
3. Penggabungan fitur kata (*word n-gram*) dan karakter (*character n-gram*).
4. Klasifikasi menggunakan Support Vector Machine.
5. Prediksi kategori transaksi.

### Kategori Transaksi

Model dikembangkan untuk mengenali 10 kategori:

- Belanja
- Hiburan
- Kebutuhan rumah
- Kesehatan
- Lainnya
- Makanan dan minuman
- Pemasukan
- Pendidikan
- Tagihan
- Transportasi

### Hasil Evaluasi Model

| Model | Accuracy | Macro-F1 |
|---|---:|---:|
| Multinomial Naive Bayes | 91,06% | 91,21% |
| Logistic Regression | 91,94% | 92,06% |
| **Support Vector Machine** | **93,11%** | **93,12%** |

Berdasarkan evaluasi internal, SVM memperoleh nilai Macro-F1 tertinggi dibandingkan model pembanding.

## 🛠️ Teknologi yang Digunakan

- **Python** – Bahasa pemrograman utama.
- **Flask** – Framework pengembangan aplikasi web.
- **SQLite** – Database aplikasi.
- **Scikit-learn** – Pengembangan model machine learning.
- **TF-IDF** – Ekstraksi fitur teks.
- **HTML, CSS, JavaScript** – Pengembangan antarmuka.
- **OCR** – Ekstraksi informasi dari gambar struk.

## 📂 Struktur Proyek

```text
Keuanganku/
├── app.py
├── harga.py
├── hitung_sus.py
├── kategori_merchant.py
├── latih_ulang.py
├── make_dataset.py
├── ocr.py
├── ocr_invest.py
├── preprocess.py
├── train.py
├── requirements.txt
├── requirements-ocr.txt
│
├── contoh_dummy/
├── dataset/
├── models/
├── static/
├── template/
├── templates/
└── tests/
```

## 🚀 Instalasi dan Menjalankan Aplikasi

### 1. Clone Repository

```bash
git clone https://github.com/NabilSuryaa/Keuanganku.git
```

### 2. Masuk ke Folder Proyek

```bash
cd Keuanganku
```

### 3. Buat Virtual Environment

```bash
python -m venv .venv
```

Aktifkan virtual environment di Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

### 4. Instal Dependensi

```bash
pip install -r requirements.txt
```

### 5. Jalankan Aplikasi

```bash
python app.py
```

Buka browser dan akses:

```text
http://127.0.0.1:5000
```

## 📊 Tujuan Pengembangan

Pengembangan Keuanganku bertujuan untuk:

1. Menghasilkan aplikasi pengelolaan keuangan pribadi berbasis web.
2. Mengimplementasikan machine learning untuk membantu klasifikasi transaksi.
3. Menguji performa model klasifikasi menggunakan metrik evaluasi.
4. Mengevaluasi kelayakan aplikasi melalui validasi ahli dan pengujian usability.

## 🔒 Catatan Keamanan

- Database pribadi tidak disertakan dalam repository.
- Jangan mengunggah file `.env`, password, token, atau informasi rahasia.
- Gunakan data dummy untuk demonstrasi dan pengujian publik.

## 👨‍💻 Pengembang

**Nabil Surya Al Hakim**

Mahasiswa Sains Data  
UIN K.H. Abdurrahman Wahid Pekalongan

GitHub: [@NabilSuryaa](https://github.com/NabilSuryaa)

---

<p align="center">
  <strong>Keuanganku — Kelola Keuangan, Pahami Pengeluaran, Rencanakan Masa Depan.</strong>
</p>
