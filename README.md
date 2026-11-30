# Keuanganku

Aplikasi manajemen keuangan pribadi berbasis web dengan kategorisasi transaksi otomatis (machine learning).
Satu pengguna, tanpa login. Penyimpanan SQLite lokal.

## Menjalankan
```
pip install -r requirements.txt
python make_dataset.py     # dataset SINTETIS (sekali saja)
python train.py            # bandingkan 3 model, simpan yang terbaik ke models/
python app.py              # buka http://127.0.0.1:5000
python app.py --wifi       # izinkan akses dari HP/laptop lain di Wi-Fi yang sama (jaringan tepercaya saja)
python -m unittest tests.test_app -v
```

## Fitur
- Tambah Transaksi: prediksi kategori + keyakinan saat mengetik. Jika keyakinan < 60%, kategori wajib dipilih manual.
- Riwayat: cari, filter kategori/rekening, edit, hapus. Rekening: multi-rekening, transfer, detail, hapus (dilindungi).
- Dashboard: total saldo, pemasukan, pengeluaran, selisih, pengeluaran per kategori.
- Scan struk: foto atau unggah struk, OCR membaca merchant, tanggal, dan total, lalu kategori ditebak. Pengguna menyetujui atau mengoreksi sebelum disimpan. Foto tidak disimpan.
- Investasi: aset (saham, reksa dana, obligasi, emas, kripto, lainnya), catat beli/jual, modal rata-rata, untung/rugi, distribusi aset. Harga live untuk saham (Yahoo Finance), kripto dan emas (CoinGecko) dengan penanda waktu; jika sumber gagal, harga lama dipertahankan dan ditandai gagal. Reksa dana, obligasi, dan lainnya diisi manual. Scan screenshot pembelian membuat draf yang diperiksa lalu diterapkan.
- Penelitian: log klasifikasi (prediksi vs kategori final, keyakinan, durasi input) + ekspor CSV.

- Anggaran (batas per kategori, status Aman/Mendekati/Terlampaui), Tabungan (target dan kontribusi, tidak mengubah saldo rekening), Notifikasi, Pengaturan (ID responden anonim, backup, kosongkan data).

## Aturan saldo
saldo = saldo awal + pemasukan - pengeluaran + transfer masuk - transfer keluar. Nominal disimpan sebagai integer rupiah.

## Catatan
- Dataset latih sintetis: angka evaluasi di results/ optimistis. Gunakan log di menu Penelitian untuk hasil pemakaian nyata.
- Belum dibangun: Login. Belum ada login, CSRF token, atau HTTPS. Jalankan lokal, jangan dipublikasikan apa adanya.
- Font memuat dari Google Fonts (perlu internet); tanpa itu tampilan memakai font sistem.

## Analisis data penelitian
- `python uji_data_nyata.py data_uji.csv`: uji 3 model (dilatih pada data sintetis) pada transaksi NYATA responden. Format: `template/data_uji_template.csv`.
- `python hitung_sus.py sus.csv`: skor SUS dari jawaban responden. Format: `template/sus_template.csv`.
- `contoh_dummy/` hanya untuk menguji skrip. Id berawalan DUMMY, hasilnya diberi tanda CONTOH dan TIDAK BOLEH dilaporkan sebagai hasil penelitian.

## Scan struk (OCR)
```
python -m pip install -r requirements-ocr.txt
```
- Memakai RapidOCR (model sudah ada di paketnya, tanpa unduhan terpisah). Jika pemasangan gagal (misalnya Python terlalu baru, 3.14), pakai Python 3.12 atau 3.13, atau pasang Tesseract OCR lalu `pip install pytesseract`.
- Tanpa OCR, seluruh fitur lain tetap jalan dan halaman Scan menampilkan petunjuk.
- Kualitas bergantung pada foto: struk datar, terang, dan tulisan jelas. Hasil bisa keliru (misalnya spasi hilang atau total salah), karena itu pengguna selalu memeriksa dan menyetujui. Total yang diperkirakan dari angka terbesar diberi peringatan.
- Log klasifikasi mencatat sumber input (`manual` atau `scan`), sehingga akurasi scan bisa dibandingkan dengan input ketikan.

## Perbaikan scan struk dan latih ulang
- Gambar dibaca dalam beberapa versi (asli, kontras, diperbesar, hitam-putih). Nominal dipilih lewat voting; jika bacaan berbeda atau hanya satu bacaan, aplikasi menampilkan kandidat nominal untuk dipilih.
- Salah baca umum pada nominal Rp (mis. `Bp5e.e0e` menjadi `Rp50.000`) diperbaiki, baris tanggal dan jam tidak dihitung sebagai nominal, dan kata kunci struk EDC (AMOUNT, SALE) dikenali.
- `kategori_merchant.py`: daftar merchant dan kata kunci (SPBU, Pertamina, Indomaret, KFC, PLN, Kimia Farma, dan lainnya) dicocokkan toleran terhadap salah baca. Tambahkan baris baru sendiri. Kategori dari daftar ini ditandai `aturan` di log.
- Dataset sintetis diperluas dengan istilah merchant. Jalankan ulang `python make_dataset.py` lalu `python train.py`.
- `python latih_ulang.py` melatih ulang model dari koreksi nyata di log (minimal 50 baris), menilai dengan validasi silang, dan hanya mengganti model jika macro-F1 naik sedikitnya 0,01. Model lama dicadangkan.
- Keterbatasan: bacaan yang sama-sama keliru pada semua versi gambar (mis. foto buram) tetap bisa lolos, jadi nominal selalu diperiksa pengguna.

## Investasi: batasan
- Harga live memakai API publik tanpa kunci (CoinGecko, Yahoo Finance) yang bisa berubah, dibatasi laju, atau tertunda. Harga emas adalah harga emas dunia per gram (indikatif), bukan harga Antam. Selalu bandingkan dengan sumber resmi.
- Pencatatan investasi terpisah dari saldo rekening. Perhitungan memakai metode rata-rata biaya.
- Pembaca screenshot memakai aturan umum, bukan format tiap aplikasi, sehingga hasilnya harus diperiksa sebelum diterapkan.
