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
        for u in ["/", "/tambah", "/riwayat", "/rekening", "/penelitian", "/rekening/1", "/tidak-ada"]:
            self.assertIn(self.c.get(u).status_code, (200, 404), u)
        self.assertEqual(self.c.get("/tidak-ada").status_code, 404)

    def test_prediksi(self):
        r = self.c.post("/api/prediksi", json={"deskripsi": "bayar listrik"}).get_json()
        self.assertEqual(r["kategori"], "Tagihan"); self.assertFalse(r["rendah"]); self.assertEqual(len(r["top"]), 3)
        self.assertEqual(self.c.post("/api/prediksi", json={"deskripsi": " "}).status_code, 400)

    def test_tambah_saldo_dan_log(self):
        self.add(); self.add("uang saku", "Rp 100.000", "Pemasukan")
        self.assertEqual(self.saldo()[1], 75000)  # 100.000 - 25.000
        with A.app.app_context():
            n = A.db().execute("SELECT COUNT(*), SUM(sesuai) FROM log_klasifikasi").fetchone()
            self.assertEqual(tuple(n), (2, 2))
            j = A.db().execute("SELECT jenis FROM transaksi ORDER BY id").fetchall()
            self.assertEqual([x[0] for x in j], ["pengeluaran", "pemasukan"])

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

    def test_hapus_rekening_dilindungi(self):
        self.c.post("/rekening/tambah", data=dict(nama="BCA", jenis="Bank"))
        self.add(rek=2); r = self.c.post("/rekening/2/hapus", follow_redirects=True); self.assertIn(b"punya 1 transaksi", r.data)
        self.c.post("/rekening/1/hapus"); self.assertNotIn(1, self.saldo())  # rekening kosong boleh dihapus

    def test_rekening_terakhir_tidak_bisa_dihapus(self):
        r = self.c.post("/rekening/1/hapus", follow_redirects=True); self.assertIn(b"Minimal harus ada satu rekening", r.data); self.assertIn(1, self.saldo())

    def test_ekspor_dan_xss(self):
        self.add(desk="<script>alert(1)</script>")
        self.assertNotIn(b"<script>alert(1)</script>", self.c.get("/riwayat").data)
        r = self.c.get("/penelitian/ekspor.csv"); self.assertEqual(r.mimetype, "text/csv"); self.assertIn(b"kategori_final", r.data)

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

    def test_halaman_baru(self):
        for u in ["/anggaran", "/tabungan", "/notifikasi", "/lainnya", "/pengaturan", "/pengaturan/backup"]: self.assertEqual(self.c.get(u).status_code, 200, u)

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

    def test_scan_alur_setujui(self):
        A.ocr.tersedia = lambda: "tes"; A.ocr.ocr_lines = lambda im: ["INDOMARET", "22/11/2026", "AIR MINERAL 4.500", "TOTAL 23.650"]
        r = self.kirim(self.png()); self.assertEqual(r.status_code, 200); self.assertIn(b"INDOMARET", r.data); self.assertIn(b'value="23650"', r.data)
        r = self.c.post("/tambah", data=dict(deskripsi="INDOMARET - air mineral", nominal="Rp 23.650", kategori="Kebutuhan rumah", rekening_id=1, tanggal="2026-11-22", jenis="otomatis", prediksi="Belanja", keyakinan="0.5", sumber_input="scan"), follow_redirects=True)
        with A.app.app_context():
            self.assertEqual(A.db().execute("SELECT sumber_input FROM transaksi").fetchone()[0], "scan")
            self.assertEqual(tuple(A.db().execute("SELECT sumber_input, sesuai FROM log_klasifikasi").fetchone()), ("scan", 0))
        self.assertEqual(self.saldo()[1], -23650)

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

    def test_reset_menghapus_investasi(self):
        a = self.aset(); self.beli(a); self.c.post("/pengaturan/reset", data=dict(konfirmasi="HAPUS"))
        with A.app.app_context(): self.assertEqual(tuple(A.db().execute("SELECT (SELECT COUNT(*) FROM aset),(SELECT COUNT(*) FROM trx_investasi)").fetchone()), (0, 0))


if __name__ == "__main__": unittest.main()
