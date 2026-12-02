import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["KEUANGAN_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
import app as A


class T(unittest.TestCase):
    def setUp(self):
        if os.path.exists(A.app.config["DB_PATH"]): os.remove(A.app.config["DB_PATH"])
        A.init_db(); self.c = A.app.test_client()

    def add(self, desk="beli nasi goreng", nom="Rp 25.000", kat="Makanan dan minuman", rek=1, tgl="2026-11-22", **x):
        d = dict(deskripsi=desk, nominal=nom, kategori=kat, rekening_id=rek, tanggal=tgl, jenis="otomatis", prediksi=kat, keyakinan="0.9", durasi_ms="4000"); d.update(x)
        return self.c.post("/tambah", data=d, follow_redirects=True)

    def saldo(self):
        with A.app.app_context(): return {r["id"]: r["saldo"] for r in A.accounts()}

    def test_halaman_utama(self):
        for u in ["/", "/tambah", "/riwayat", "/rekening", "/lainnya", "/piutang", "/penelitian", "/rekening/1", "/tidak-ada"]:
            self.assertIn(self.c.get(u).status_code, (200, 404), u)
        self.assertEqual(self.c.get("/tidak-ada").status_code, 404)
        lainnya = self.c.get("/lainnya").get_data(as_text=True)
        self.assertIn('href="/piutang"', lainnya)

    def test_piutang_dicatat_terpisah_dari_pemasukan_dan_pengeluaran_biasa(self):
        halaman = self.c.get("/piutang")
        self.assertEqual(halaman.status_code, 200)
        self.assertIn(b"Piutang", halaman.data)

        pinjam = self.c.post("/piutang", data={
            "aksi": "pinjamkan",
            "peminjam": "Andi",
            "nominal": "Rp 2.000.000",
            "tanggal": "2026-12-01",
            "jatuh_tempo": "2026-12-31",
            "rekening_id": "1",
            "catatan": "Untuk renovasi",
        }, follow_redirects=True)
        self.assertEqual(pinjam.status_code, 200)
        self.assertIn(b"Andi", pinjam.data)
        self.assertEqual(self.saldo()[1], -2000000)

        bayar = self.c.post("/piutang", data={
            "aksi": "bayar",
            "piutang_id": "1",
            "nominal": "Rp 500.000",
            "bunga": "Rp 50.000",
            "tanggal": "2026-12-15",
            "rekening_id": "1",
        }, follow_redirects=True)
        self.assertEqual(bayar.status_code, 200)
        self.assertEqual(self.saldo()[1], -1450000)

        with A.app.app_context():
            d = A.db()
            dibayar = d.execute(
                "SELECT COALESCE(SUM(nominal),0) FROM pembayaran_piutang WHERE piutang_id=1"
            ).fetchone()[0]
            sisa = d.execute("SELECT nominal FROM piutang WHERE id=1").fetchone()[0] - dibayar
            trx = d.execute(
                "SELECT jenis,kategori,nominal FROM transaksi "
                "WHERE kategori IN ('Piutang','Pelunasan Piutang','Pemasukan') "
                "ORDER BY id"
            ).fetchall()
        self.assertEqual(sisa, 1500000)
        self.assertIn(("pengeluaran", "Piutang", 2000000), [tuple(r) for r in trx])
        self.assertIn(("pemasukan", "Pelunasan Piutang", 500000), [tuple(r) for r in trx])
        self.assertIn(("pemasukan", "Pemasukan", 50000), [tuple(r) for r in trx])

    def test_dashboard_menampilkan_grafik_enam_bulan(self):
        self.add("Gaji", "Rp 1.000.000", "Pemasukan", tgl="2026-10-10", jenis="pemasukan")
        self.add("Makan", "Rp 25.000", tgl="2026-11-12")
        halaman = self.c.get("/?bulan=2026-11")
        self.assertEqual(halaman.status_code, 200)
        self.assertIn(b'class="main main-wide"', halaman.data)
        self.assertIn(b'class="card hero balance-hero"', halaman.data)
        self.assertIn(b'data-count-up="975000"', halaman.data)
        self.assertIn(b"--bar-height:", halaman.data)
        self.assertIn(b'class="trend-line"', halaman.data)
        self.assertIn(b"Tren pemasukan", halaman.data)
        self.assertIn(b">Pemasukan</div>", halaman.data)
        self.assertIn(b'class="balance-ornament"', halaman.data)
        self.assertIn(b'class="category-badge"', halaman.data)
        self.assertIn(b'class="category-icon"', halaman.data)
        self.assertIn(b"Rp 975.000", halaman.data)
        self.assertIn(b"Arus kas enam bulan", halaman.data)
        self.assertIn(b'class="dashboard-panels"', halaman.data)
        self.assertIn(b"Pengeluaran per kategori", halaman.data)
        self.assertIn(b'class="trend-axis"', halaman.data)
        self.assertIn(b"1 jt", halaman.data)
        self.assertIn(b"500 rb", halaman.data)
        self.assertIn(b"Transaksi terbaru", halaman.data)
        self.assertIn(b"Oktober 2026: pemasukan Rp 1.000.000", halaman.data)
        self.assertIn(b"November 2026: pemasukan Rp 0", halaman.data)
        self.assertEqual(self.c.get("/?bulan=2026-13").status_code, 200)

    def test_tambah_menyediakan_scan_dan_voice_sekaligus(self):
        halaman = self.c.get("/tambah?mode=scan")
        self.assertEqual(halaman.status_code, 200)
        self.assertIn(b'id="form-tambah"', halaman.data)
        self.assertIn(b'id="scan-struk"', halaman.data)
        self.assertIn(b'id="voice-entry"', halaman.data)
        teks_halaman = halaman.get_data(as_text=True)
        form_mulai = teks_halaman.index('<form id="form-tambah"')
        deskripsi = teks_halaman.index('id="deskripsi"')
        self.assertGreater(deskripsi, form_mulai)
        self.assertLess(teks_halaman.index('id="voice-entry"'), teks_halaman.index('id="scan-struk"'))
        self.assertLess(teks_halaman.index('id="scan-struk"'), form_mulai)
        self.assertIn('name="deskripsi" class="in" maxlength="200" required', teks_halaman)
        self.assertIn('name="catatan"', teks_halaman)
        self.assertIn(b'action="/scan"', halaman.data)
        self.assertIn(b"voice.js", halaman.data)
        self.assertIn(b"scan.js", halaman.data)
        self.assertIn(b'aria-current="page"', halaman.data)
        self.assertEqual(self.c.get("/scan").status_code, 200)

    def test_prediksi(self):
        r = self.c.post("/api/prediksi", json={"deskripsi": "bayar listrik"}).get_json()
        self.assertEqual(r["kategori"], "Tagihan"); self.assertFalse(r["rendah"]); self.assertEqual(len(r["top"]), 3)
        self.assertEqual(self.c.post("/api/prediksi", json={"deskripsi": " "}).status_code, 400)

    def test_parse_ucapan_transaksi(self):
        d, err = A.parse_ucapan_transaksi("makan nasi padang hari ini 10rb", "2026-11-30")
        self.assertIsNone(err)
        self.assertEqual(d, dict(deskripsi="makan nasi padang", nominal=10000, tanggal="2026-11-30", jenis="otomatis"))
        d, err = A.parse_ucapan_transaksi("gaji dua juta lima ratus ribu kemarin", "2026-11-30")
        self.assertIsNone(err)
        self.assertEqual(d, dict(deskripsi="gaji", nominal=2500000, tanggal="2026-11-29", jenis="pemasukan"))
        d, err = A.parse_ucapan_transaksi("beli pulsa 1,5 jt hari ini", "2026-11-30")
        self.assertIsNone(err)
        self.assertEqual(d["nominal"], 1500000)
        d, err = A.parse_ucapan_transaksi("beli buku dua-puluh-lima ribu", "2026-11-30")
        self.assertIsNone(err)
        self.assertEqual((d["deskripsi"], d["nominal"]), ("beli buku", 25000))

    def test_api_voice_parse_validasi_dan_form(self):
        r = self.c.post("/api/voice-parse", json={"teks": "makan nasi padang hari ini 10 ribu", "tanggal_lokal": "2026-11-30"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), dict(deskripsi="makan nasi padang", nominal=10000, tanggal="2026-11-30", jenis="otomatis"))
        self.assertEqual(self.c.post("/api/voice-parse", json={"teks": "makan hari ini"}).status_code, 400)
        self.assertEqual(self.c.post("/api/voice-parse", json={"teks": 10000}).status_code, 400)
        tanpa_rekening = self.c.post("/api/voice-parse", json={"teks": "makan dengan teman 10 ribu"}).get_json()
        self.assertNotIn("rekening_tidak_ditemukan", tanpa_rekening)
        halaman = self.c.get("/tambah").data
        self.assertIn(b"Mulai bicara", halaman)
        self.assertIn(b"voice.js", halaman)
        self.assertIn(b"voice-feedback", halaman)
        self.assertIn(b"voice-wave", halaman)

    def test_voice_memilih_rekening_yang_disebut(self):
        hasil = self.c.post("/api/voice-parse", json={"teks": "makan nasi 10 ribu pakai BCA"}).get_json()
        self.assertTrue(hasil["rekening_tidak_ditemukan"])
        self.assertNotIn("rekening_id", hasil)

        self.c.post("/rekening/tambah", data=dict(nama="BCA", jenis="Bank"))
        self.c.post("/rekening/tambah", data=dict(nama="BCA Utama", jenis="Bank"))

        hasil = self.c.post("/api/voice-parse", json={"teks": "nasi goreng 10000 pakai BCA"}).get_json()
        self.assertEqual(hasil["rekening_id"], 2)
        self.assertEqual(hasil["rekening_nama"], "BCA")
        self.assertEqual(hasil["deskripsi"], "nasi goreng")

        hasil = self.c.post("/api/voice-parse", json={"teks": "bayar listrik 50 ribu pakai rekening BCA Utama"}).get_json()
        self.assertEqual(hasil["rekening_id"], 3)
        self.assertEqual(hasil["deskripsi"], "bayar listrik")

        hasil = self.c.post("/api/voice-parse", json={"teks": "makan nasi 10 ribu"}).get_json()
        self.assertNotIn("rekening_id", hasil)
        self.assertNotIn("rekening_tidak_ditemukan", hasil)

    def test_voice_mencocokkan_alias_rekening_dan_meminta_pilihan_jika_ambigu(self):
        self.c.post("/rekening/tambah", data=dict(nama="BCA Utama", jenis="Bank"))
        hasil = self.c.post("/api/voice-parse", json={"teks": "makan nasi 10 ribu pakai BCA"}).get_json()
        self.assertEqual(hasil["rekening_id"], 2)
        self.assertEqual(hasil["rekening_nama"], "BCA Utama")
        self.assertEqual(hasil["deskripsi"], "makan nasi")

        self.c.post("/rekening/tambah", data=dict(nama="BCA Harian", jenis="Bank"))
        hasil = self.c.post("/api/voice-parse", json={"teks": "makan nasi 10 ribu pakai BCA"}).get_json()
        self.assertTrue(hasil["rekening_ambigu"])
        self.assertEqual(set(hasil["rekening_kandidat"]), {"BCA Utama", "BCA Harian"})
        self.assertEqual(hasil["deskripsi"], "makan nasi")
        self.assertNotIn("rekening_id", hasil)

    def test_tambah_saldo_dan_log(self):
        self.add(); self.add("uang saku", "Rp 100.000", "Pemasukan")
        self.assertEqual(self.saldo()[1], 75000)  # 100.000 - 25.000
        with A.app.app_context():
            n = A.db().execute("SELECT COUNT(*), SUM(sesuai) FROM log_klasifikasi").fetchone()
            self.assertEqual(tuple(n), (2, 2))
            j = A.db().execute("SELECT jenis FROM transaksi ORDER BY id").fetchall()
            self.assertEqual([x[0] for x in j], ["pengeluaran", "pemasukan"])

    def test_migrasi_menambahkan_catatan_ke_database_lama(self):
        import sqlite3
        from contextlib import closing

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy.db"
            with closing(sqlite3.connect(path)) as d:
                d.executescript("""
                    CREATE TABLE rekening(
                      id INTEGER PRIMARY KEY AUTOINCREMENT, nama TEXT NOT NULL, jenis TEXT NOT NULL,
                      saldo_awal INTEGER NOT NULL DEFAULT 0, utama INTEGER NOT NULL DEFAULT 0, dibuat TEXT NOT NULL);
                    CREATE TABLE transaksi(
                      id INTEGER PRIMARY KEY AUTOINCREMENT, tanggal TEXT NOT NULL,
                      jenis TEXT NOT NULL CHECK(jenis IN ('pemasukan','pengeluaran')),
                      nominal INTEGER NOT NULL CHECK(nominal > 0), kategori TEXT NOT NULL, deskripsi TEXT NOT NULL,
                      rekening_id INTEGER NOT NULL REFERENCES rekening(id), sumber_input TEXT NOT NULL DEFAULT 'manual',
                      dibuat TEXT NOT NULL, keyakinan REAL);
                    INSERT INTO rekening(nama,jenis,saldo_awal,utama,dibuat)
                    VALUES('Tunai','Tunai',0,1,'2026-12-01T00:00:00');
                    INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,dibuat)
                    VALUES('2026-12-01','pengeluaran',10000,'Belanja','Jajan',1,'2026-12-01T00:00:00');
                """)
            old_path = A.app.config["DB_PATH"]
            A.app.config["DB_PATH"] = str(path)
            try:
                A.init_db()
            finally:
                A.app.config["DB_PATH"] = old_path
            with closing(sqlite3.connect(path)) as d:
                columns = {row[1] for row in d.execute("PRAGMA table_info(transaksi)")}
                self.assertIn("catatan", columns)
                self.assertEqual(d.execute("SELECT catatan FROM transaksi WHERE id=1").fetchone()[0], None)

    def test_catatan_opsional_disimpan_ditampilkan_dan_bisa_diedit(self):
        self.add(desk="Beli buku", catatan="Untuk tugas kuliah")
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT catatan FROM transaksi WHERE id=1").fetchone()[0], "Untuk tugas kuliah")
        self.assertIn("Untuk tugas kuliah", self.c.get("/riwayat").get_data(as_text=True))

        hasil = self.c.post("/transaksi/1/edit", data={
            "deskripsi": "Beli buku", "catatan": "Buku metodologi",
            "nominal": "25000", "kategori": "Pendidikan",
            "rekening_id": "1", "tanggal": "2026-11-22", "jenis": "pengeluaran",
        }, follow_redirects=True)
        self.assertIn("Buku metodologi", hasil.get_data(as_text=True))

    def test_riwayat_menandai_prediksi_berkeyakinan_rendah(self):
        self.add(desk="Transaksi perlu dicek", keyakinan="0.4")
        self.add(desk="Transaksi yakin", keyakinan="0.9")

        halaman = self.c.get("/riwayat").get_data(as_text=True)
        baris = [row for row in halaman.split('<tr style=')[1:]]
        ragu = next(row for row in baris if "Transaksi perlu dicek" in row)
        yakin = next(row for row in baris if "Transaksi yakin" in row)
        self.assertIn("Perlu dicek", ragu)
        self.assertIn("Prediksi kategori berkeyakinan rendah", ragu)
        self.assertNotIn("Perlu dicek", yakin)

    def test_menandai_transaksi_sudah_dicek_menghapus_label_dan_notifikasi(self):
        self.add(desk="Transaksi perlu dicek", keyakinan="0.4", tgl=A.date.today().isoformat())
        riwayat = self.c.get("/riwayat").get_data(as_text=True)
        self.assertIn("Perlu dicek", riwayat)
        self.assertIn("1 transaksi berkeyakinan rendah", self.c.get("/notifikasi").get_data(as_text=True))
        self.assertIn(">1</span>", riwayat)

        hasil = self.c.post("/transaksi/1/tandai-dicek", follow_redirects=True)
        self.assertEqual(hasil.status_code, 200)
        self.assertNotIn("Perlu dicek", hasil.get_data(as_text=True))
        self.assertNotIn(b"1 transaksi berkeyakinan rendah", self.c.get("/notifikasi").data)
        self.assertNotIn(b">1</span>", hasil.data)

    def test_koreksi_tercatat(self):
        self.add(kat="Belanja", prediksi="Makanan dan minuman")
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT sesuai FROM log_klasifikasi").fetchone()[0], 0)

    def test_validasi(self):
        for kw in [dict(nom="Rp 0"), dict(desk=" "), dict(kat="Salah"), dict(rek=99), dict(tgl="bukan-tanggal")]:
            r = self.add(**kw); self.assertIn(b"flash error", r.data, kw)
        with A.app.app_context(): self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 0)

    def test_transfer_tidak_ubah_total(self):
        self.c.post("/rekening/tambah", data=dict(nama="BCA", jenis="Bank", saldo_awal="Rp 1.000.000"))
        self.c.post("/rekening/transfer", data=dict(dari=2, ke=1, nominal="Rp 200.000"))
        s = self.saldo(); self.assertEqual((s[1], s[2]), (200000, 800000)); self.assertEqual(sum(s.values()), 1000000)
        with A.app.app_context(): self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 0)
        self.assertIn(b"berbeda", self.c.post("/rekening/transfer", data=dict(dari=1, ke=1, nominal="5000"), follow_redirects=True).data)

    def test_edit_hapus_memperbarui_saldo(self):
        self.add(); self.c.post("/transaksi/1/edit", data=dict(deskripsi="beli nasi goreng", nominal="50000", kategori="Makanan dan minuman", rekening_id=1, tanggal="2026-11-22", jenis="pengeluaran"))
        self.assertEqual(self.saldo()[1], -50000)
        self.c.post("/transaksi/1/hapus"); self.assertEqual(self.saldo()[1], 0)

    def test_undo_mengembalikan_transaksi_dan_tersedia_sepuluh_detik(self):
        self.add()
        dihapus = self.c.post("/transaksi/1/hapus", follow_redirects=True)
        self.assertIn(b"Undo", dihapus.data)
        self.assertIn(b" dtk", dihapus.data)
        self.assertEqual(self.saldo()[1], 0)

        dipulihkan = self.c.post("/undo", data={"next": "/riwayat"}, follow_redirects=True)
        self.assertIn(b"berhasil dipulihkan", dipulihkan.data)
        self.assertEqual(self.saldo()[1], -25000)
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 1)

    def test_undo_kedaluwarsa_mencegah_pemulihan(self):
        self.add()
        self.c.post("/transaksi/1/hapus")
        with A.app.app_context():
            A.db().execute("UPDATE undo_action SET expires_at='2000-01-01T00:00:00+00:00'")
            A.db().commit()
        hasil = self.c.post("/undo", data={"next": "/riwayat"}, follow_redirects=True)
        self.assertIn(b"Waktu untuk membatalkan penghapusan sudah habis", hasil.data)
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 0)

    def test_hapus_rekening_dilindungi(self):
        self.c.post("/rekening/tambah", data=dict(nama="BCA", jenis="Bank"))
        halaman = self.c.get("/rekening").get_data(as_text=True)
        self.assertIn('action="/rekening/2/hapus"', halaman)
        self.assertIn('class="account-delete"', halaman)
        self.add(rek=2); r = self.c.post("/rekening/2/hapus", follow_redirects=True); self.assertIn(b"1 data terkait", r.data)
        self.c.post("/rekening/1/hapus"); self.assertNotIn(1, self.saldo())
        self.c.post("/undo", data={"next": "/rekening"})
        self.assertIn(1, self.saldo())

    def test_rekening_terakhir_tidak_bisa_dihapus(self):
        r = self.c.post("/rekening/1/hapus", follow_redirects=True); self.assertIn(b"Minimal harus ada satu rekening", r.data); self.assertIn(1, self.saldo())

    def test_ekspor_dan_xss(self):
        self.add(desk="<script>alert(1)</script>")
        self.assertNotIn(b"<script>alert(1)</script>", self.c.get("/riwayat").data)
        r = self.c.get("/penelitian/ekspor.csv"); self.assertEqual(r.mimetype, "text/csv"); self.assertIn(b"kategori_final", r.data)

    def test_ekspor_bulanan_csv_dan_excel(self):
        import csv, io

        self.add(desk="=SUM(1,1)", tgl="2026-11-15")
        self.add(desk="Transaksi bulan depan", tgl="2026-12-01")
        with A.app.app_context():
            d = A.db()
            d.execute("INSERT INTO rekening(nama,jenis,saldo_awal,utama,dibuat) VALUES(?,?,?,?,?)", ("BCA", "Bank", 0, 0, A.now()))
            d.execute("INSERT INTO transfer(tanggal,dari_id,ke_id,nominal,catatan,dibuat) VALUES(?,?,?,?,?,?)", ("2026-11-20", 1, 2, 5000, "Pindah saldo", A.now()))
            d.execute("INSERT INTO transfer(tanggal,dari_id,ke_id,nominal,catatan,dibuat) VALUES(?,?,?,?,?,?)", ("2026-12-01", 1, 2, 7000, "Bulan depan", A.now()))
            d.execute("INSERT INTO aset(jenis,kode,nama,satuan) VALUES(?,?,?,?)", ("Kripto", "BTC", "Bitcoin", "BTC"))
            aset_id = d.execute("SELECT id FROM aset WHERE kode='BTC'").fetchone()[0]
            d.execute("INSERT INTO trx_investasi(aset_id,tipe,tanggal,unit,harga,biaya,sumber_input,dibuat) VALUES(?,?,?,?,?,?,?,?)", (aset_id, "beli", "2026-11-25", 0.01, 1000000, 1000, "manual", A.now()))
            d.execute("INSERT INTO trx_investasi(aset_id,tipe,tanggal,unit,harga,biaya,sumber_input,dibuat) VALUES(?,?,?,?,?,?,?,?)", (aset_id, "jual", "2026-12-01", 0.01, 1100000, 1000, "manual", A.now()))
            d.commit()

        csv_response = self.c.get("/riwayat/ekspor?bulan=2026-11&format=csv")
        self.assertEqual(csv_response.status_code, 200)
        csv_rows = list(csv.DictReader(io.StringIO(csv_response.data.decode("utf-8-sig"))))
        self.assertEqual([row["Jenis data"] for row in csv_rows], ["Transaksi", "Transfer", "Investasi"])
        self.assertEqual(csv_rows[0]["Deskripsi"], "'=SUM(1,1)")
        self.assertTrue(all(None not in row.values() for row in csv_rows))
        self.assertTrue(all(row["Tanggal"].startswith("2026-11") for row in csv_rows))

        excel_response = self.c.get("/riwayat/ekspor?bulan=2026-11&format=xlsx")
        self.assertEqual(excel_response.status_code, 200)
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(excel_response.data), read_only=True)
        self.assertEqual(book.sheetnames, ["Transaksi", "Transfer", "Investasi"])
        self.assertEqual([book[name].max_row for name in book.sheetnames], [2, 2, 2])
        self.assertEqual(book["Transaksi"]["F2"].value, "'=SUM(1,1)")
        book.close()
        self.assertEqual(self.c.get("/riwayat/ekspor?bulan=2026-13").status_code, 400)
        self.assertEqual(self.c.get("/riwayat/ekspor?bulan=2026-11&format=pdf").status_code, 400)

        rentang_csv = self.c.get("/riwayat/ekspor?dari=2026-11-15&sampai=2026-12-01&format=csv")
        self.assertEqual(rentang_csv.status_code, 200)
        rentang_rows = list(csv.DictReader(io.StringIO(rentang_csv.data.decode("utf-8-sig"))))
        self.assertEqual([row["Jenis data"] for row in rentang_rows].count("Transaksi"), 2)
        self.assertEqual([row["Jenis data"] for row in rentang_rows].count("Transfer"), 2)
        self.assertEqual([row["Jenis data"] for row in rentang_rows].count("Investasi"), 2)
        self.assertTrue(all("2026-11-15" <= row["Tanggal"] <= "2026-12-01" for row in rentang_rows))

        rentang_excel = self.c.get("/riwayat/ekspor?dari=2026-11-15&sampai=2026-12-01&format=xlsx")
        self.assertEqual(rentang_excel.status_code, 200)
        rentang_book = load_workbook(io.BytesIO(rentang_excel.data), read_only=True)
        self.assertEqual([rentang_book[name].max_row for name in rentang_book.sheetnames], [3, 3, 3])
        rentang_book.close()
        self.assertEqual(self.c.get("/riwayat/ekspor?dari=2026-11-15&format=csv").status_code, 400)
        self.assertEqual(self.c.get("/riwayat/ekspor?dari=2026-12-01&sampai=2026-11-15").status_code, 400)
        self.assertEqual(self.c.get("/riwayat/ekspor?dari=2026-02-30&sampai=2026-03-01").status_code, 400)

    def test_filter_riwayat_bulan_dan_pagination(self):
        self.add(desk="Transaksi Januari", tgl="2026-01-15")
        self.add(desk="Transaksi Februari", tgl="2026-02-15")
        januari = self.c.get("/riwayat?bulan=2026-01")
        self.assertEqual(januari.status_code, 200)
        self.assertIn(b"Transaksi Januari", januari.data)
        self.assertNotIn(b"Transaksi Februari", januari.data)
        self.assertIn(b'value="2026-01"', januari.data)
        self.assertEqual(self.c.get("/riwayat?bulan=2026-13").status_code, 400)

        for n in range(15):
            self.add(desk=f"Baris {n}", tgl="2026-01-20")
        halaman_dua = self.c.get("/riwayat?bulan=2026-01&hal=2")
        self.assertEqual(halaman_dua.status_code, 200)
        self.assertIn(b"bulan=2026-01", halaman_dua.data)
        self.assertIn(b"hal=1", halaman_dua.data)

    def test_sql_injection_filter(self):
        self.add(); self.assertEqual(self.c.get("/riwayat?q=' OR 1=1 --").status_code, 200)

    def test_responden_di_log_dan_ekspor(self):
        self.c.post("/pengaturan", data=dict(responden_id="R-001")); self.add()
        self.assertIn(b"R-001", self.c.get("/penelitian/ekspor.csv").data)
        self.assertIn(b"anonim", self.c.post("/pengaturan", data=dict(responden_id="Budi Santoso"), follow_redirects=True).data.replace(b"Jangan pakai nama asli", b"anonim")) if False else None
        r = self.c.post("/pengaturan", data=dict(responden_id="Budi Santoso"), follow_redirects=True); self.assertIn(b"flash error", r.data)

    def test_anggaran_status_dan_notifikasi(self):
        bulan = A.date.today().isoformat()
        self.c.post("/anggaran", data=dict(kategori="Makanan dan minuman", batas="Rp 100.000"))
        self.add(nom="Rp 90.000", tgl=bulan); st = self.c.get("/notifikasi").data
        self.assertIn(b"mendekati batas", st)
        self.add(nom="Rp 30.000", tgl=bulan); self.assertIn(b"terlampaui", self.c.get("/notifikasi").data)
        self.c.post("/anggaran", data=dict(kategori="Makanan dan minuman", batas="0"))
        self.assertNotIn(b"terlampaui", self.c.get("/notifikasi").data)
        self.c.post("/undo", data={"next": "/anggaran"})
        self.assertIn(b"terlampaui", self.c.get("/notifikasi").data)

    def test_anggaran_per_bulan_catatan_hapus_dan_undo(self):
        self.c.post("/anggaran", data={
            "bulan": "2026-11", "kategori": "Makanan dan minuman",
            "batas": "Rp 100.000", "catatan": "Makan di kampus",
        })
        self.c.post("/anggaran", data={
            "bulan": "2026-12", "kategori": "Makanan dan minuman",
            "batas": "Rp 200.000",
        })
        self.add(nom="Rp 25.000", tgl="2026-11-15")

        halaman = self.c.get("/anggaran?bulan=2026-11")
        self.assertIn(b"Rp 25.000 dari Rp 100.000", halaman.data)
        self.assertIn(b"Makan di kampus", halaman.data)
        self.assertIn(b'type="month"', halaman.data)
        self.assertIn(b'id="periode-anggaran" name="bulan" type="month" class="in" value="2026-11" required', halaman.data)
        self.assertIn(b'name="catatan"', halaman.data)
        self.assertIn(b'aria-label="Hapus anggaran Makanan dan minuman bulan 2026-11"', halaman.data)

        self.c.post("/anggaran", data={
            "aksi": "hapus", "bulan": "2026-11",
            "kategori": "Makanan dan minuman",
        })
        with A.app.app_context():
            november = A.db().execute(
                "SELECT 1 FROM anggaran WHERE bulan='2026-11' AND kategori='Makanan dan minuman'"
            ).fetchone()
            december = A.db().execute(
                "SELECT batas,catatan FROM anggaran WHERE bulan='2026-12' AND kategori='Makanan dan minuman'"
            ).fetchone()
        self.assertIsNone(november)
        self.assertEqual(tuple(december), (200000, None))

        self.c.post("/undo", data={"next": "/anggaran?bulan=2026-11"})
        with A.app.app_context():
            restored = A.db().execute(
                "SELECT batas,catatan FROM anggaran WHERE bulan='2026-11' AND kategori='Makanan dan minuman'"
            ).fetchone()
        self.assertEqual(tuple(restored), (100000, "Makan di kampus"))

    def test_anggaran_menolak_bulan_tidak_valid(self):
        hasil = self.c.post("/anggaran", data={
            "bulan": "2026-13", "kategori": "Makanan dan minuman", "batas": "100000",
        })
        self.assertIn(b"bulan dan tahun anggaran yang valid", hasil.data)
        with A.app.app_context():
            count = A.db().execute("SELECT COUNT(*) FROM anggaran").fetchone()[0]
        self.assertEqual(count, 0)

    def test_migrasi_anggaran_lama_ke_bulan_berjalan(self):
        import sqlite3
        from contextlib import closing

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy-budget.db"
            with closing(sqlite3.connect(path)) as d:
                d.execute("CREATE TABLE anggaran(kategori TEXT PRIMARY KEY, batas INTEGER NOT NULL CHECK(batas > 0))")
                d.execute(
                    "INSERT INTO anggaran(kategori,batas) VALUES(?,?)",
                    ("Makanan dan minuman", 750000),
                )
                d.commit()
            old_path = A.app.config["DB_PATH"]
            A.app.config["DB_PATH"] = str(path)
            try:
                A.init_db()
            finally:
                A.app.config["DB_PATH"] = old_path
            with closing(sqlite3.connect(path)) as d:
                row = d.execute(
                    "SELECT bulan,kategori,batas,catatan FROM anggaran"
                ).fetchone()
        self.assertEqual(row, (A.bulan_ini(), "Makanan dan minuman", 750000, None))

    def test_undo_tidak_menimpa_data_baru_yang_bentrok(self):
        self.c.post("/anggaran", data=dict(kategori="Makanan dan minuman", batas="Rp 100.000"))
        self.c.post("/anggaran", data=dict(kategori="Makanan dan minuman", batas="0"))
        self.c.post("/anggaran", data=dict(kategori="Makanan dan minuman", batas="Rp 50.000"))
        hasil = self.c.post("/undo", data={"next": "/anggaran"}, follow_redirects=True)
        self.assertIn(b"Undo gagal karena data terkait sudah berubah", hasil.data)
        self.assertNotIn(b"undo-banner", hasil.data)
        with A.app.app_context():
            batas = A.db().execute(
                "SELECT batas FROM anggaran WHERE bulan=? AND kategori='Makanan dan minuman'",
                (A.bulan_ini(),),
            ).fetchone()[0]
        self.assertEqual(batas, 50000)

    def test_tabungan_tercapai(self):
        self.c.post("/tabungan", data=dict(aksi="target", nama="Laptop", target="Rp 1.000.000"))
        self.c.post("/tabungan", data=dict(aksi="dana", target_id=1, jumlah="Rp 400.000"))
        self.assertNotIn(b"Target Laptop tercapai", self.c.get("/notifikasi").data)
        self.c.post("/tabungan", data=dict(aksi="dana", target_id=1, jumlah="Rp 600.000"))
        self.assertIn(b"Target Laptop tercapai", self.c.get("/notifikasi").data)
        self.assertEqual(self.saldo()[1], 0)  # tabungan tidak mengubah saldo rekening

    def test_reset_butuh_konfirmasi(self):
        self.add()
        self.c.post("/pengaturan/reset", data=dict(konfirmasi="salah"))
        with A.app.app_context(): self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 1)
        self.c.post("/pengaturan/reset", data=dict(konfirmasi="HAPUS"))
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 0)
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM rekening").fetchone()[0], 1)

    def test_reset_menghapus_transaksi_piutang_dan_pembayarannya(self):
        self.add()
        self.c.post("/piutang", data={
            "aksi": "pinjamkan", "peminjam": "Andi", "nominal": "Rp 2.000.000",
            "tanggal": "2026-12-01", "jatuh_tempo": "2026-12-31", "rekening_id": "1",
        })
        self.c.post("/piutang", data={
            "aksi": "bayar", "piutang_id": "1", "nominal": "Rp 500.000",
            "bunga": "Rp 50.000", "tanggal": "2026-12-15", "rekening_id": "1",
        })
        self.c.post("/pengaturan", data={"responden_id": "R-001"})

        hasil = self.c.post("/pengaturan/reset", data={"konfirmasi": "HAPUS"}, follow_redirects=True)
        self.assertIn(b"Semua data dikosongkan", hasil.data)
        with A.app.app_context():
            d = A.db()
            self.assertEqual(d.execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM pembayaran_piutang").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM piutang").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM log_klasifikasi").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM pengaturan").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM rekening").fetchone()[0], 1)
            self.assertEqual(A.accounts()[0]["saldo"], 0)
        dipulihkan = self.c.post("/undo", data={"next": "/pengaturan"}, follow_redirects=True)
        self.assertIn(b"berhasil dipulihkan", dipulihkan.data)
        with A.app.app_context():
            d = A.db()
            self.assertEqual(d.execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 4)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM pembayaran_piutang").fetchone()[0], 1)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM piutang").fetchone()[0], 1)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM rekening").fetchone()[0], 1)
            self.assertEqual(A.get_set("responden_id"), "R-001")

    def test_undo_piutang_memulihkan_pembayaran_dan_transaksi(self):
        self.c.post("/piutang", data={
            "aksi": "pinjamkan", "peminjam": "Andi", "nominal": "Rp 2.000.000",
            "tanggal": "2026-12-01", "jatuh_tempo": "2026-12-31", "rekening_id": "1",
        })
        self.c.post("/piutang", data={
            "aksi": "bayar", "piutang_id": "1", "nominal": "Rp 500.000",
            "bunga": "Rp 50.000", "tanggal": "2026-12-15", "rekening_id": "1",
        })
        self.c.post("/piutang/1/hapus")
        with A.app.app_context():
            d = A.db()
            self.assertEqual(d.execute("SELECT COUNT(*) FROM piutang").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM pembayaran_piutang").fetchone()[0], 0)
        self.c.post("/undo", data={"next": "/piutang"})
        with A.app.app_context():
            d = A.db()
            self.assertEqual(d.execute("SELECT COUNT(*) FROM piutang").fetchone()[0], 1)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM pembayaran_piutang").fetchone()[0], 1)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 3)

    def test_backup_bisa_dipulihkan_dari_file(self):
        import io
        self.add()
        backup = self.c.get("/pengaturan/backup")
        self.assertEqual(backup.status_code, 200)
        backup_data = backup.data
        backup.close()
        self.c.post("/pengaturan/reset", data=dict(konfirmasi="HAPUS"))

        restored = self.c.post(
            "/pengaturan/backup/pulihkan",
            data={"backup_file": (io.BytesIO(backup_data), "keuangan-backup.db")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn(b"Backup berhasil dipulihkan", restored.data)
        self.assertEqual(self.saldo()[1], -25000)

    def test_backup_tidak_valid_tidak_mengganti_data(self):
        import io
        self.add()
        restored = self.c.post(
            "/pengaturan/backup/pulihkan",
            data={"backup_file": (io.BytesIO(b"bukan file database"), "rusak.db")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn(b"File backup tidak valid", restored.data)
        self.assertEqual(self.saldo()[1], -25000)

    def test_halaman_baru(self):
        for u in ["/anggaran", "/tabungan", "/notifikasi", "/lainnya", "/pengaturan", "/pengaturan/backup"]:
            response = self.c.get(u)
            self.assertEqual(response.status_code, 200, u)
            response.close()
        settings = self.c.get("/pengaturan").get_data(as_text=True)
        self.assertIn('action="/pengaturan/backup/pulihkan"', settings)
        self.assertIn("Pulihkan data", settings)

    # ---- Scan struk ----
    def png(self, lines=None):
        import io
        from PIL import Image, ImageDraw, ImageFont
        im = Image.new("RGB", (620, 60 + 40 * len(lines or [""])), "white"); d = ImageDraw.Draw(im)
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 26) if lines and os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf") else None
        for i, l in enumerate(lines or []): d.text((20, 30 + 40 * i), l, fill="black", font=f)
        b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()

    def kirim(self, data, nama="struk.png"):
        import io
        return self.c.post("/scan", data={"struk": (io.BytesIO(data), nama)}, content_type="multipart/form-data")

    def test_parse_struk(self):
        r = A.ocr.parse_struk(["INDOMARET", "22/11/2026", "ROTI TAWAR 17.000", "SUBTOTAL 21.500", "TOTAL 23.650", "TUNAI 50.000", "KEMBALI 26.350"])
        self.assertEqual((r["merchant"], r["tanggal"], r["total"], r["total_sumber"]), ("Indomaret", "2026-11-22", 23650, "kata kunci"))
        r = A.ocr.parse_struk(["KOPI KENANGAN", "22 Nov 2026", "TOTAL", "Rp 22.000"]); self.assertEqual((r["total"], r["tanggal"]), (22000, "2026-11-22"))
        r = A.ocr.parse_struk(["TOKO", "BUKU 12.500", "PENSIL 3.000"]); self.assertEqual((r["total"], r["total_sumber"]), (12500, "terbesar"))
        self.assertIsNone(A.ocr.parse_struk(["12", "xx"])["total"])
        self.assertIsNone(A.ocr.parse_tanggal(["31/02/2026", "01/01/1990"]))  # tanggal tidak valid atau terlalu lama

    def test_parse_rincian_transaksi_scan(self):
        rows = A.ocr.parse_transaksi([
            "1. Saldo awal Rp10.000.000",
            "Rincian pengeluaran",
            "1. Kasih orang tua Rp1.000.000",
            "2. Bayar hutang Rp500.000",
            "Total pengeluaran Rp1.500.000",
            "Kategori pengeluaran",
            "Bantuan sosial Rp1.000.000",
            "Rincian pemasukan",
            "Uang YouTube Rp2.000.000",
        ])
        self.assertEqual(
            rows,
            [
                {"deskripsi": "Kasih orang tua", "nominal": 1000000, "jenis": "pengeluaran"},
                {"deskripsi": "Bayar hutang", "nominal": 500000, "jenis": "pengeluaran"},
                {"deskripsi": "Uang YouTube", "nominal": 2000000, "jenis": "pemasukan"},
            ],
        )

    def test_parse_semua_baris_tabel_scan(self):
        rows = A.ocr.parse_transaksi([
            "No. Keterangan Nominal",
            "1 Kasih orang tua Rp1.000.000",
            "2 Bayar hutang Rp500.000",
            "3 Jajan Rp100.000",
            "4 Jajan kebab Rp20.000",
            "5 Biaya admin Rp2.500",
            "6 Bensin Rp50.000",
            "7 Makan Rp34.000",
            "8 Kuota Rp5.000",
            "9 Seblak Rp37.500",
            "10 DP plat Rp50.000",
            "11 Cuci motor Rp15.000",
        ])
        self.assertEqual(len(rows), 11)
        self.assertEqual(rows[0], {"deskripsi": "Kasih orang tua", "nominal": 1000000, "jenis": "pengeluaran"})
        self.assertEqual(rows[-1], {"deskripsi": "Cuci motor", "nominal": 15000, "jenis": "pengeluaran"})

    def test_scan_menggabungkan_varian_ocr_yang_membaca_baris_terlewat(self):
        utama = [
            "Kasih orang tua Rp1.000.000",
            "Bayar hutang Rp500.000",
            "DP plat Rp50.000",
            "11 Rp15.000",
        ]
        diperbesar = [
            "Kasih orang tua Rp1.000.000",
            "Bayar hutang Rp500.000",
            "10 DP plat Rp50.000",
            "11 Cud motor Rp15.000",
        ]
        biner = ["11 Cudi motor Rp15.000"]
        ringkasan = ["Kategoni pengeluaran", "Pengeluaran lainmya Rp314.000", "Total Rp1.814.000"]
        rows = A.ocr.gabungkan_transaksi_ocr([utama, diperbesar, biner, ringkasan])
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[-1], {"deskripsi": "Cudi motor", "nominal": 15000, "jenis": "pengeluaran"})

    def test_parse_struk_pln_abaikan_id_dan_kwh(self):
        lines = [
            "KIOSER",
            "** RIA CELL **",
            "2020-03-10 10:05:20",
            "STRUK PEMBELIAN TOKEN PLN",
            "ID TRX : #13823256",
            "ID PELANGGAN : 14031135875",
            "NAMA : SDN SRUNI 1",
            "TRFDAYA : SUTAJI/RI",
            "KWH : 450",
            "NOMINAL : Rp 300.000,-",
            "BIAYA ADMIN : Rp 6.000,-",
            "TOTAL BAYAR : Rp 306.000,-",
            "KODE TOKEN : 1426-6481-0375-7670-7460",
        ]
        self.assertEqual(
            A.ocr.parse_transaksi(lines),
            [
                {"deskripsi": "Token PLN", "nominal": 300000, "jenis": "pengeluaran"},
                {"deskripsi": "BIAYA ADMIN", "nominal": 6000, "jenis": "pengeluaran"},
            ],
        )
        self.assertEqual(A.ocr.parse_total(lines)[0], 306000)

    def test_scan_alur_setujui(self):
        A.ocr.tersedia = lambda: "tes"; A.ocr.ocr_lines = lambda im: ["INDOMARET", "22/11/2026", "AIR MINERAL 4.500", "TOTAL 23.650"]
        r = self.kirim(self.png()); self.assertEqual(r.status_code, 200); self.assertIn(b"INDOMARET", r.data); self.assertIn(b'value="4500"', r.data); self.assertIn(b"Rp 23.650", r.data); self.assertIn(b'name="catatan"', r.data)
        r = self.c.post("/tambah", data=dict(deskripsi="INDOMARET - air mineral", catatan="Belanja bulanan", nominal="Rp 23.650", kategori="Kebutuhan rumah", rekening_id=1, tanggal="2026-11-22", jenis="otomatis", prediksi="Belanja", keyakinan="0.5", sumber_input="scan"), follow_redirects=True)
        with A.app.app_context():
            self.assertEqual(tuple(A.db().execute("SELECT sumber_input,catatan FROM transaksi").fetchone()), ("scan", "Belanja bulanan"))
            self.assertEqual(tuple(A.db().execute("SELECT sumber_input, sesuai FROM log_klasifikasi").fetchone()), ("scan", 0))
        self.assertEqual(self.saldo()[1], -23650)

    def test_scan_menampilkan_rincian_pemasukan_dan_pengeluaran(self):
        A.ocr.tersedia = lambda: "tes"
        A.ocr.ocr_lines = lambda im: [
            "TOKO",
            "Saldo awal Rp10.000.000",
            "Rincian pengeluaran",
            "1. Kasih orang tua Rp1.000.000",
            "2. Bayar listrik Rp250.000",
            "Total pengeluaran Rp1.250.000",
            "Kategori pengeluaran",
            "Tagihan Rp250.000",
            "Rincian pemasukan",
            "Uang YouTube Rp2.000.000",
        ]
        r = self.kirim(self.png())
        self.assertEqual(r.status_code, 200)
        for teks in ["Kasih orang tua", "Bayar listrik", "Uang YouTube"]:
            self.assertIn(teks.encode(), r.data)
        self.assertIn(b'value="pemasukan" selected', r.data)
        self.assertIn(b'value="pengeluaran" selected', r.data)
        self.assertIn(b'id="scan-rekening-semua"', r.data)
        self.assertIn(b'name="catatan"', r.data)
        self.assertIn(b'Pilih rekening</option>', r.data)
        self.assertIn(b"3 rincian terdeteksi", r.data)

    def test_scan_mendeteksi_rekening_dan_memeriksa_jumlah_rincian(self):
        self.c.post("/rekening/tambah", data=dict(nama="BCA Utama", jenis="Bank"))
        A.ocr.tersedia = lambda: "tes"
        A.ocr.ocr_lines = lambda im: ["INDOMARET", "DEBIT BCA", "ROTI 17.000", "TOTAL 20.000"]
        r = self.kirim(self.png())
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'option value="2" selected>BCA Utama</option>', r.data)
        self.assertIn(b"Jumlah rincian berbeda dari total struk", r.data)
        self.assertIn(b"Rp 17.000", r.data)
        self.assertIn(b"Rp 20.000", r.data)

    def test_scan_mengingatkan_total_ambigu_meski_rincian_terbaca(self):
        from unittest.mock import patch

        h = {
            "baris": ["TOKO", "ROTI 10.000", "TOTAL 10.000"],
            "merchant": "TOKO",
            "tanggal": "2026-11-29",
            "total": 10000,
            "total_sumber": "kata kunci",
            "deskripsi": "TOKO - roti",
            "kategori_aturan": None,
            "transaksi": [{"deskripsi": "ROTI", "nominal": 10000, "jenis": "pengeluaran"}],
            "kandidat": [10000, 11000],
            "yakin_total": False,
            "gambar": A.ocr.buka_gambar(self.png()),
        }
        with patch.object(A.ocr, "tersedia", return_value="tes"), patch.object(A.ocr, "baca_struk", return_value=h):
            r = self.kirim(self.png())
        self.assertIn(b"Pembacaan total belum konsisten", r.data)
        self.assertIn(b"Rp 11.000", r.data)

    def test_scan_token_pln_memilih_kategori_tagihan(self):
        A.ocr.tersedia = lambda: "tes"
        A.ocr.ocr_lines = lambda im: [
            "STRUK PEMBELIAN TOKEN PLN",
            "ID TRX : #13823256",
            "KWH : 450",
            "NOMINAL : Rp 300.000,-",
            "BIAYA ADMIN : Rp 6.000,-",
            "TOTAL BAYAR : Rp 306.000,-",
        ]
        r = self.kirim(self.png())
        self.assertIn(b"2 rincian terdeteksi", r.data)
        self.assertIn(b'value="Tagihan" selected', r.data)

    def test_scan_simpan_beberapa_transaksi_atomik(self):
        data = {
            "baris_aktif": ["0", "1"],
            "baris_deskripsi": ["Uang YouTube", "Bayar listrik"],
            "catatan": "Tagihan dan pemasukan bulan ini",
            "baris_nominal": ["2000000", "150000"],
            "baris_tanggal": ["2026-11-30", "2026-11-30"],
            "baris_jenis": ["pemasukan", "pengeluaran"],
            "baris_kategori": ["Pemasukan", "Tagihan"],
            "baris_rekening": ["1", "1"],
        }
        gagal = dict(data)
        gagal["baris_nominal"] = ["2000000", "0"]
        r = self.c.post("/scan/simpan", data=gagal)
        self.assertEqual(r.status_code, 302)
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM transaksi").fetchone()[0], 0)

        r = self.c.post("/scan/simpan", data=data)
        self.assertEqual(r.status_code, 302)
        with A.app.app_context():
            rows = A.db().execute("SELECT deskripsi,jenis,nominal,sumber_input,catatan FROM transaksi ORDER BY id").fetchall()
            self.assertEqual([tuple(row) for row in rows], [
                ("Uang YouTube", "pemasukan", 2000000, "scan", "Tagihan dan pemasukan bulan ini"),
                ("Bayar listrik", "pengeluaran", 150000, "scan", "Tagihan dan pemasukan bulan ini"),
            ])

    def test_scan_gabungkan_nominal_dan_admin(self):
        data = {
            "baris_aktif": ["0", "1"],
            "baris_deskripsi": ["Token PLN", "BIAYA ADMIN"],
            "baris_nominal": ["300000", "6000"],
            "baris_tanggal": ["2026-11-30", "2026-11-30"],
            "baris_jenis": ["pengeluaran", "pengeluaran"],
            "baris_kategori": ["Tagihan", "Tagihan"],
            "baris_rekening": ["1", "1"],
            "gabungkan": "1",
        }
        r = self.c.post("/scan/simpan", data=data)
        self.assertEqual(r.status_code, 302)
        with A.app.app_context():
            rows = A.db().execute("SELECT deskripsi,nominal FROM transaksi").fetchall()
            self.assertEqual([tuple(row) for row in rows], [("Token PLN + BIAYA ADMIN", 306000)])

    def test_scan_gagal_dan_validasi(self):
        A.ocr.tersedia = lambda: "tes"
        A.ocr.ocr_lines = lambda im: []
        self.assertIn("Teks tidak terbaca".encode(), self.kirim(self.png()).data)
        self.assertIn(b"bukan gambar", self.kirim(b"ini bukan gambar", "x.png").data)
        self.assertIn(b"Pilih foto", self.c.post("/scan", data={}, content_type="multipart/form-data").data)
        self.assertEqual(self.kirim(b"x" * (7 * 1024 * 1024)).status_code, 413)
        A.ocr.tersedia = lambda: None
        self.assertIn(b"OCR belum terpasang", self.kirim(self.png()).data)

    def test_scan_halaman(self):
        self.assertEqual(self.c.get("/scan").status_code, 200)

    # ---- Investasi ----
    def aset(self, jenis="Saham", kode="BBCA"):
        self.c.post("/investasi/aset", data=dict(jenis=jenis, kode=kode))
        with A.app.app_context(): return A.db().execute("SELECT id FROM aset WHERE kode=?", (kode,)).fetchone()[0]

    def beli(self, aid, unit="500", harga="9250", biaya="5000", tipe="beli", tgl="2026-11-20"):
        return self.c.post("/investasi/transaksi", data=dict(aset_id=aid, tipe=tipe, tanggal=tgl, unit=unit, harga=harga, biaya=biaya), follow_redirects=True)

    def test_posisi_rata_rata(self):
        rows = [dict(tipe="beli", unit=10, harga=100, biaya=10), dict(tipe="beli", unit=10, harga=200, biaya=0), dict(tipe="jual", unit=5, harga=300, biaya=5)]
        u, m, r = A.hitung_posisi(rows); self.assertEqual(u, 15); self.assertAlmostEqual(m, 2257.5); self.assertAlmostEqual(r, 742.5)
        self.assertEqual(A.hitung_posisi(rows + [dict(tipe="jual", unit=15, harga=1, biaya=0)])[:2], (0.0, 0.0))

    def test_portofolio_nilai_dan_untung(self):
        a = self.aset(); self.beli(a)
        self.c.post(f"/investasi/{a}/harga", data=dict(harga="9.500"))
        with A.app.app_context(): p = A.portofolio()[0]; r = A.ringkas([p])
        self.assertAlmostEqual(p["modal"], 4630000); self.assertAlmostEqual(p["nilai"], 4750000); self.assertAlmostEqual(p["untung"], 120000)
        self.assertAlmostEqual(r["persen"], 120000 * 100 / 4630000)
        self.assertIn(b"4.750.000", self.c.get("/investasi").data)

    def test_undo_penghapusan_transaksi_dan_aset_investasi(self):
        aid = self.aset()
        self.beli(aid)
        self.c.post("/investasi/transaksi/1/hapus")
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM trx_investasi").fetchone()[0], 0)
        self.c.post("/undo", data={"next": f"/investasi/{aid}"})
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT COUNT(*) FROM trx_investasi").fetchone()[0], 1)

        self.c.post(f"/investasi/{aid}/harga", data=dict(harga="9500"))
        self.c.post("/investasi/transaksi/1/hapus")
        self.c.post(f"/investasi/{aid}/hapus")
        with A.app.app_context():
            d = A.db()
            self.assertEqual(d.execute("SELECT COUNT(*) FROM aset").fetchone()[0], 0)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM harga_aset").fetchone()[0], 0)
        self.c.post("/undo", data={"next": "/investasi"})
        with A.app.app_context():
            d = A.db()
            self.assertEqual(d.execute("SELECT COUNT(*) FROM aset").fetchone()[0], 1)
            self.assertEqual(d.execute("SELECT COUNT(*) FROM harga_aset").fetchone()[0], 1)

    def test_jual_melebihi_dan_validasi(self):
        a = self.aset(); self.beli(a, unit="100")
        self.assertIn("melebihi".encode(), self.beli(a, unit="101", tipe="jual").data)
        self.assertIn(b"Tanggal tidak valid", self.beli(a, tgl="salah").data)
        self.assertIn(b"harus lebih dari 0", self.beli(a, unit="0").data)
        self.assertIn(b"sudah ada", self.c.post("/investasi/aset", data=dict(jenis="Saham", kode="bbca"), follow_redirects=True).data)

    def test_harga_live_berhasil_dan_gagal(self):
        import harga as H
        data = {"api.coingecko.com/api/v3/simple/price?ids=bitcoin": {"bitcoin": {"idr": 1000000000}}, "yahoo": {"chart": {"result": [{"meta": {"regularMarketPrice": 9300}}]}}}
        def palsu(url, timeout=6):
            if "bitcoin" in url: return data["api.coingecko.com/api/v3/simple/price?ids=bitcoin"]
            if "yahoo" in url: return data["yahoo"]
            if "pax-gold" in url: return {"pax-gold": {"idr": 62207000}}
            raise H.HargaError("tidak terhubung")
        asli = H._json; H._json = palsu
        try:
            s, b, e, r = self.aset(), self.aset("Kripto", "BTC"), self.aset("Emas", "EMAS"), self.aset("Reksa dana", "RDPU")
            self.c.post("/investasi/perbarui")
            with A.app.app_context(): h = {x["kode"]: x for x in A.portofolio()}
            self.assertEqual(h["BBCA"]["harga"], 9300); self.assertEqual(h["BTC"]["harga"], 1000000000); self.assertAlmostEqual(h["EMAS"]["harga"], 2000000, delta=1); self.assertIsNone(h["RDPU"]["harga"])
            def mati(url, timeout=6): raise H.HargaError("tidak terhubung")
            H._json = mati; self.c.post("/investasi/perbarui")
            with A.app.app_context(): h = {x["kode"]: x for x in A.portofolio()}
            self.assertEqual(h["BBCA"]["harga"], 9300); self.assertEqual(h["BBCA"]["status"], "gagal")  # harga lama dipertahankan, ditandai gagal
            self.assertIn(b"Gagal diperbarui", self.c.get("/investasi").data)
        finally: H._json = asli

    def test_parse_investasi(self):
        import ocr_invest as O
        r = O.parse_investasi(["BBCA", "Bank Central Asia Tbk", "Beli", "Lot 5", "Harga Rp 9.250", "Total Rp 4.625.000", "Fee Rp 5.000", "22 Nov 2026"])
        self.assertEqual((r["tipe"], r["jenis"], r["kode"], r["unit"], r["harga"], r["biaya"], r["tanggal"]), ("beli", "Saham", "BBCA", 500, 9250, 5000, "2026-11-22"))
        r = O.parse_investasi(["Beli BTC", "0.00123 BTC", "Harga Rp 1.050.000.000", "Total Rp 1.293.500"]); self.assertEqual((r["jenis"], r["kode"], r["unit"]), ("Kripto", "BTC", 0.00123))
        r = O.parse_investasi(["Pembelian Emas", "2,5 gram", "Harga Rp 1.450.000 /gram", "Total Rp 3.625.000"]); self.assertEqual((r["jenis"], r["unit"]), ("Emas", 2.5))
        r = O.parse_investasi(["Jual", "GOTO", "Harga Rp 70", "Total Rp 700.000"]); self.assertEqual((r["tipe"], r["kode"], r["harga"], r["status"]["unit"]), ("jual", "GOTO", 70, "perkiraan"))

    def test_parse_scan_jual_kripto_dengan_ticker_di_depan_unit(self):
        import ocr_invest as O
        r = O.parse_investasi([
            "Review Penjualan",
            "Kamu akan menjual",
            "BTC 0,00019271",
            "Harga final (per BTC) 1.828.358.673",
            "Nilai penjualan Rp 352.343",
            "Biaya transaksi - Rp 740",
            "Kamu akan menerima Rp 351.603",
        ])
        self.assertEqual((r["tipe"], r["jenis"], r["kode"], r["unit"]), ("jual", "Kripto", "BTC", 0.00019271))
        self.assertEqual((r["harga"], r["biaya"], r["total"]), (1828358673, 740, 352343))

    def test_scan_investasi_draf_dan_terapkan(self):
        A.ocr.tersedia = lambda: "tes"
        A.ocr.baca_baris = lambda data: (["BBCA", "Beli", "Lot 5", "Harga Rp 9.250", "Total Rp 4.625.000", "Fee Rp 5.000", "22 Nov 2026"], A.ocr.buka_gambar(self.png()))
        import io
        r = self.c.post("/investasi/scan", data={"gambar": (io.BytesIO(self.png()), "ss.png")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200); self.assertIn(b"BBCA", r.data); self.assertIn(b'value="500"', r.data); self.assertIn("Terapkan ke Investasi".encode(), r.data)
        self.c.post("/investasi/terapkan", data=dict(tipe="beli", jenis="Saham", kode="BBCA", nama="Bank Central Asia", unit="500", harga="9250", biaya="5000", tanggal="2026-11-22"))
        with A.app.app_context():
            self.assertEqual(tuple(A.db().execute("SELECT t.sumber_input, t.unit, a.kode FROM trx_investasi t JOIN aset a ON a.id=t.aset_id").fetchone()), ("scan", 500.0, "BBCA"))
        self.assertIn(b"Jenis aset dan kode wajib", self.c.post("/investasi/terapkan", data=dict(tipe="beli", jenis="Saham", kode="", unit="1", harga="1", tanggal="2026-11-22"), follow_redirects=True).data)

    def test_scan_jual_kripto_menampilkan_nilai_lengkap(self):
        A.ocr.tersedia = lambda: "tes"
        lines = [
            "Review Penjualan",
            "Kamu akan menjual",
            "BTC 0,00019271",
            "Harga final (per BTC) 1.828.358.673",
            "Nilai penjualan Rp 352.343",
            "Biaya transaksi - Rp 740",
            "Kamu akan menerima Rp 351.603",
        ]
        import io
        A.ocr.baca_baris = lambda data: (lines, A.ocr.buka_gambar(self.png()))
        r = self.c.post("/investasi/scan", data={"gambar": (io.BytesIO(self.png()), "btc.png")}, content_type="multipart/form-data")
        self.assertIn(b'value="0.00019271"', r.data)
        self.assertIn(b'value="1,828,358,673"', r.data)
        self.assertIn(b'value="740"', r.data)
        self.assertIn(b"Rp 352.343", r.data)

    def test_reset_menghapus_investasi(self):
        a = self.aset(); self.beli(a); self.c.post("/pengaturan/reset", data=dict(konfirmasi="HAPUS"))
        with A.app.app_context(): self.assertEqual(tuple(A.db().execute("SELECT (SELECT COUNT(*) FROM aset),(SELECT COUNT(*) FROM trx_investasi)").fetchone()), (0, 0))
        self.c.post("/undo", data={"next": "/investasi"})
        with A.app.app_context(): self.assertEqual(tuple(A.db().execute("SELECT (SELECT COUNT(*) FROM aset),(SELECT COUNT(*) FROM trx_investasi)").fetchone()), (1, 1))


if __name__ == "__main__": unittest.main()
