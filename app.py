"""Keuanganku: aplikasi manajemen keuangan pribadi dengan kategorisasi transaksi otomatis (ML)."""
import csv, io, json, os, re, sqlite3
from datetime import date, datetime
from pathlib import Path

import joblib
from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, url_for

import io, base64
try:
    import ocr
except Exception:  # Pillow/numpy belum ada: fitur scan menampilkan petunjuk pemasangan
    ocr = None
import harga as harga_mod
import ocr_invest
import preprocess  # noqa: F401  (dibutuhkan agar pipeline joblib bisa dimuat)

BASE = Path(__file__).parent
CONF_MIN = 0.60  # di bawah ini kategori tidak dipaksakan, pengguna wajib memilih
PER_PAGE = 15

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "ganti-di-produksi")
app.config["DB_PATH"] = os.environ.get("KEUANGAN_DB", str(BASE / "keuangan.db"))

MODEL = joblib.load(BASE / "models/model_terbaik.joblib")
INFO = json.load(open(BASE / "models/model_info.json", encoding="utf-8"))
CATS = INFO["labels"]
JENIS_REK = ["Bank", "Tunai", "E-wallet", "Tabungan", "Lainnya"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS rekening(
  id INTEGER PRIMARY KEY AUTOINCREMENT, nama TEXT NOT NULL, jenis TEXT NOT NULL,
  saldo_awal INTEGER NOT NULL DEFAULT 0, utama INTEGER NOT NULL DEFAULT 0, dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transaksi(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tanggal TEXT NOT NULL,
  jenis TEXT NOT NULL CHECK(jenis IN ('pemasukan','pengeluaran')),
  nominal INTEGER NOT NULL CHECK(nominal > 0), kategori TEXT NOT NULL, deskripsi TEXT NOT NULL,
  rekening_id INTEGER NOT NULL REFERENCES rekening(id), sumber_input TEXT NOT NULL DEFAULT 'manual', dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transfer(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tanggal TEXT NOT NULL, dari_id INTEGER NOT NULL REFERENCES rekening(id),
  ke_id INTEGER NOT NULL REFERENCES rekening(id), nominal INTEGER NOT NULL CHECK(nominal > 0), catatan TEXT, dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS log_klasifikasi(
  id INTEGER PRIMARY KEY AUTOINCREMENT, waktu TEXT NOT NULL, deskripsi TEXT NOT NULL, prediksi TEXT NOT NULL,
  keyakinan REAL NOT NULL, kategori_final TEXT NOT NULL, sesuai INTEGER NOT NULL, durasi_ms INTEGER, sumber_input TEXT NOT NULL DEFAULT 'manual');
CREATE TABLE IF NOT EXISTS anggaran(kategori TEXT PRIMARY KEY, batas INTEGER NOT NULL CHECK(batas > 0));
CREATE TABLE IF NOT EXISTS target_tabungan(id INTEGER PRIMARY KEY AUTOINCREMENT, nama TEXT NOT NULL, target INTEGER NOT NULL CHECK(target > 0), tenggat TEXT, dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kontribusi(id INTEGER PRIMARY KEY AUTOINCREMENT, target_id INTEGER NOT NULL REFERENCES target_tabungan(id) ON DELETE CASCADE, tanggal TEXT NOT NULL, jumlah INTEGER NOT NULL CHECK(jumlah > 0));
CREATE TABLE IF NOT EXISTS pengaturan(kunci TEXT PRIMARY KEY, nilai TEXT);
CREATE TABLE IF NOT EXISTS aset(id INTEGER PRIMARY KEY AUTOINCREMENT, jenis TEXT NOT NULL, kode TEXT NOT NULL, nama TEXT NOT NULL, satuan TEXT NOT NULL, UNIQUE(jenis,kode));
CREATE TABLE IF NOT EXISTS trx_investasi(id INTEGER PRIMARY KEY AUTOINCREMENT, aset_id INTEGER NOT NULL REFERENCES aset(id), tipe TEXT NOT NULL CHECK(tipe IN ('beli','jual')), tanggal TEXT NOT NULL,
  unit REAL NOT NULL CHECK(unit > 0), harga REAL NOT NULL CHECK(harga >= 0), biaya INTEGER NOT NULL DEFAULT 0, sumber_input TEXT NOT NULL DEFAULT 'manual', dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS harga_aset(aset_id INTEGER PRIMARY KEY REFERENCES aset(id) ON DELETE CASCADE, harga REAL, waktu TEXT, sumber TEXT, status TEXT, galat TEXT);
CREATE INDEX IF NOT EXISTS ix_trx_tgl ON transaksi(tanggal);
CREATE INDEX IF NOT EXISTS ix_trx_rek ON transaksi(rekening_id);
"""
# Aturan saldo: saldo = saldo awal + pemasukan - pengeluaran + transfer masuk - transfer keluar
SALDO_SQL = """
SELECT r.*, r.saldo_awal
 + COALESCE((SELECT SUM(nominal) FROM transaksi t WHERE t.rekening_id=r.id AND t.jenis='pemasukan'),0)
 - COALESCE((SELECT SUM(nominal) FROM transaksi t WHERE t.rekening_id=r.id AND t.jenis='pengeluaran'),0)
 + COALESCE((SELECT SUM(nominal) FROM transfer f WHERE f.ke_id=r.id),0)
 - COALESCE((SELECT SUM(nominal) FROM transfer f WHERE f.dari_id=r.id),0) AS saldo
FROM rekening r ORDER BY r.utama DESC, r.id"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DB_PATH"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d is not None:
        d.close()


def init_db():
    c = sqlite3.connect(app.config["DB_PATH"])
    c.executescript(SCHEMA)
    if c.execute("SELECT COUNT(*) FROM rekening").fetchone()[0] == 0:
        c.execute("INSERT INTO rekening(nama,jenis,saldo_awal,utama,dibuat) VALUES('Tunai','Tunai',0,1,?)", (now(),))
    kol = [r[1] for r in c.execute("PRAGMA table_info(log_klasifikasi)")]
    if "responden" not in kol: c.execute("ALTER TABLE log_klasifikasi ADD COLUMN responden TEXT")
    if "metode" not in kol: c.execute("ALTER TABLE log_klasifikasi ADD COLUMN metode TEXT NOT NULL DEFAULT 'model'")
    c.commit(); c.close()


def now(): return datetime.now().isoformat(timespec="seconds")
def rupiah_int(s): d = re.sub(r"\D", "", str(s or "")); return int(d) if d else 0


@app.template_filter("rp")
def rp(v):
    v = int(round(v or 0))
    return ("− " if v < 0 else "") + "Rp " + f"{abs(v):,}".replace(",", ".")


def valid_date(s):
    try: return date.fromisoformat(s).isoformat()
    except (TypeError, ValueError): return None


def predict(teks):
    p = MODEL.predict_proba([teks])[0]
    order = p.argsort()[::-1]
    top = [(str(MODEL.classes_[i]), float(p[i])) for i in order[:3]]
    return top[0][0], top[0][1], top


def accounts(): return db().execute(SALDO_SQL).fetchall()


@app.context_processor
def inject():
    return {"CATS": CATS, "JENIS_REK": JENIS_REK, "CONF_MIN": CONF_MIN, "today": date.today().isoformat()}


# ---------------- Dashboard ----------------
@app.get("/")
def dashboard():
    d = db()
    bulan = request.args.get("bulan", "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", bulan): bulan = date.today().strftime("%Y-%m")
    q = lambda sql, *a: d.execute(sql, a).fetchone()[0] or 0
    masuk = q("SELECT SUM(nominal) FROM transaksi WHERE jenis='pemasukan' AND substr(tanggal,1,7)=?", bulan)
    keluar = q("SELECT SUM(nominal) FROM transaksi WHERE jenis='pengeluaran' AND substr(tanggal,1,7)=?", bulan)
    kat = d.execute("SELECT kategori, SUM(nominal) total FROM transaksi WHERE jenis='pengeluaran' AND substr(tanggal,1,7)=? GROUP BY kategori ORDER BY total DESC", (bulan,)).fetchall()
    recent = d.execute("SELECT t.*, r.nama rekening FROM transaksi t JOIN rekening r ON r.id=t.rekening_id ORDER BY tanggal DESC, t.id DESC LIMIT 5").fetchall()
    bulan_list = sorted({r[0] for r in d.execute("SELECT DISTINCT substr(tanggal,1,7) FROM transaksi")} | {date.today().strftime("%Y-%m")}, reverse=True)
    total = sum(a["saldo"] for a in accounts())
    return render_template("dashboard.html", bulan=bulan, bulan_list=bulan_list, masuk=masuk, keluar=keluar, total=total, kat=kat, recent=recent, maxk=(kat[0]["total"] if kat else 1))


# ---------------- Transaksi ----------------
@app.post("/api/prediksi")
def api_prediksi():
    teks = ((request.get_json(silent=True) or {}).get("deskripsi") or "").strip()[:200]
    if not teks: return jsonify(error="Deskripsi kosong"), 400
    kat, conf, top = predict(teks)
    return jsonify(kategori=kat, keyakinan=round(conf, 4), top=[{"kategori": k, "keyakinan": round(p, 4)} for k, p in top], rendah=conf < CONF_MIN)


def baca_form(f):
    """Validasi input transaksi. Mengembalikan (data, error)."""
    desk = (f.get("deskripsi") or "").strip()[:200]
    nom = rupiah_int(f.get("nominal"))
    tgl = valid_date(f.get("tanggal"))
    kat = f.get("kategori")
    rek = f.get("rekening_id", type=int)
    if not desk: return None, "Deskripsi wajib diisi."
    if nom <= 0: return None, "Nominal harus lebih dari 0."
    if not tgl: return None, "Tanggal tidak valid."
    if kat not in CATS: return None, "Pilih kategori yang benar."
    if not db().execute("SELECT 1 FROM rekening WHERE id=?", (rek,)).fetchone(): return None, "Pilih rekening."
    jenis = f.get("jenis", "otomatis")
    if jenis not in ("pemasukan", "pengeluaran"): jenis = "pemasukan" if kat == "Pemasukan" else "pengeluaran"
    return dict(deskripsi=desk, nominal=nom, tanggal=tgl, kategori=kat, rekening_id=rek, jenis=jenis), None


@app.route("/tambah", methods=["GET", "POST"])
def tambah():
    if request.method == "POST":
        data, err = baca_form(request.form)
        if err:
            flash(err, "error")
        else:
            d = db(); pred = request.form.get("prediksi", ""); conf = request.form.get("keyakinan", type=float)
            sumber = "scan" if request.form.get("sumber_input") == "scan" else "manual"
            d.execute("INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,sumber_input,dibuat) VALUES(?,?,?,?,?,?,?,?)",
                      (data["tanggal"], data["jenis"], data["nominal"], data["kategori"], data["deskripsi"], data["rekening_id"], sumber, now()))
            if pred in CATS and conf is not None:  # log hanya jika ada prediksi model
                d.execute("INSERT INTO log_klasifikasi(waktu,deskripsi,prediksi,keyakinan,kategori_final,sesuai,durasi_ms,responden,sumber_input,metode) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (now(), data["deskripsi"], pred, conf, data["kategori"], int(pred == data["kategori"]), request.form.get("durasi_ms", type=int), get_set("responden_id"), sumber, "aturan" if request.form.get("metode") == "aturan" else "model"))
            d.commit(); flash("Transaksi tersimpan.", "ok")
            return redirect(url_for("riwayat"))
    return render_template("tambah.html", rekening=accounts(), form=request.form)


@app.get("/riwayat")
def riwayat():
    q, kat, rek, page = request.args.get("q", "").strip(), request.args.get("kategori", ""), request.args.get("rekening", type=int), max(request.args.get("hal", 1, type=int), 1)
    w, a = ["1=1"], []
    if q: w.append("t.deskripsi LIKE ?"); a.append(f"%{q}%")
    if kat in CATS: w.append("t.kategori=?"); a.append(kat)
    if rek: w.append("t.rekening_id=?"); a.append(rek)
    d = db(); cond = " AND ".join(w)
    total = d.execute(f"SELECT COUNT(*) FROM transaksi t WHERE {cond}", a).fetchone()[0]
    rows = d.execute(f"SELECT t.*, r.nama rekening FROM transaksi t JOIN rekening r ON r.id=t.rekening_id WHERE {cond} ORDER BY t.tanggal DESC, t.id DESC LIMIT ? OFFSET ?", a + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
    return render_template("riwayat.html", rows=rows, rekening=accounts(), q=q, kat=kat, rek=rek, page=page, total=total, pages=max(-(-total // PER_PAGE), 1))


@app.route("/transaksi/<int:tid>/edit", methods=["GET", "POST"])
def edit(tid):
    d = db(); t = d.execute("SELECT * FROM transaksi WHERE id=?", (tid,)).fetchone() or abort(404)
    if request.method == "POST":
        data, err = baca_form(request.form)
        if err: flash(err, "error")
        else:
            d.execute("UPDATE transaksi SET tanggal=?,jenis=?,nominal=?,kategori=?,deskripsi=?,rekening_id=? WHERE id=?",
                      (data["tanggal"], data["jenis"], data["nominal"], data["kategori"], data["deskripsi"], data["rekening_id"], tid))
            d.commit(); flash("Perubahan tersimpan.", "ok"); return redirect(url_for("riwayat"))
    return render_template("edit.html", t=t, rekening=accounts())


@app.post("/transaksi/<int:tid>/hapus")
def hapus(tid):
    d = db(); d.execute("DELETE FROM transaksi WHERE id=?", (tid,)); d.commit()
    flash("Transaksi dihapus. Saldo diperbarui.", "ok"); return redirect(url_for("riwayat"))


# ---------------- Rekening ----------------
@app.get("/rekening")
def rekening():
    acc = accounts(); return render_template("rekening.html", rekening=acc, total=sum(a["saldo"] for a in acc))


@app.post("/rekening/tambah")
def rekening_tambah():
    f = request.form; nama = (f.get("nama") or "").strip()[:40]; jenis = f.get("jenis")
    if not nama or jenis not in JENIS_REK: flash("Nama dan jenis rekening wajib diisi.", "error")
    else:
        d = db(); utama = 1 if f.get("utama") else 0
        if utama: d.execute("UPDATE rekening SET utama=0")
        d.execute("INSERT INTO rekening(nama,jenis,saldo_awal,utama,dibuat) VALUES(?,?,?,?,?)", (nama, jenis, rupiah_int(f.get("saldo_awal")), utama, now()))
        d.commit(); flash("Rekening ditambahkan.", "ok")
    return redirect(url_for("rekening"))


@app.post("/rekening/transfer")
def rekening_transfer():
    f = request.form; dari, ke, nom = f.get("dari", type=int), f.get("ke", type=int), rupiah_int(f.get("nominal"))
    d = db(); ids = {r["id"] for r in accounts()}
    if dari not in ids or ke not in ids or dari == ke: flash("Pilih dua rekening yang berbeda.", "error")
    elif nom <= 0: flash("Nominal harus lebih dari 0.", "error")
    else:
        d.execute("INSERT INTO transfer(tanggal,dari_id,ke_id,nominal,catatan,dibuat) VALUES(?,?,?,?,?,?)", (valid_date(f.get("tanggal")) or date.today().isoformat(), dari, ke, nom, (f.get("catatan") or "")[:80], now()))
        d.commit(); flash("Transfer dicatat. Tidak dihitung sebagai pemasukan atau pengeluaran.", "ok")
    return redirect(url_for("rekening"))


@app.get("/rekening/<int:rid>")
def rekening_detail(rid):
    d = db(); r = next((a for a in accounts() if a["id"] == rid), None) or abort(404)
    rows = d.execute("SELECT * FROM transaksi WHERE rekening_id=? ORDER BY tanggal DESC, id DESC LIMIT 50", (rid,)).fetchall()
    return render_template("rekening_detail.html", r=r, rows=rows)


@app.post("/rekening/<int:rid>/hapus")
def rekening_hapus(rid):
    d = db()
    n = d.execute("SELECT (SELECT COUNT(*) FROM transaksi WHERE rekening_id=?)+(SELECT COUNT(*) FROM transfer WHERE dari_id=? OR ke_id=?)", (rid, rid, rid)).fetchone()[0]
    if d.execute("SELECT COUNT(*) FROM rekening").fetchone()[0] <= 1: flash("Minimal harus ada satu rekening.", "error")
    elif n: flash(f"Rekening punya {n} transaksi atau transfer. Hapus atau pindahkan dulu transaksinya.", "error"); return redirect(url_for("rekening_detail", rid=rid))
    else: d.execute("DELETE FROM rekening WHERE id=?", (rid,)); d.commit(); flash("Rekening dihapus.", "ok")
    return redirect(url_for("rekening"))




# ---------------- Investasi ----------------
JENIS_ASET = ["Saham", "Reksa dana", "Obligasi", "Emas", "Kripto", "Lainnya"]
SATUAN_DEF = {"Saham": "lembar", "Reksa dana": "unit", "Obligasi": "unit", "Emas": "gram", "Kripto": "koin", "Lainnya": "unit"}


def angka_float(s, desimal=True):
    t = re.sub(r"[^\d.,]", "", str(s or ""))
    return ocr_invest.angka(t, desimal) if t else None


def hitung_posisi(trx):
    """Metode rata-rata biaya. Mengembalikan (unit dimiliki, modal sisa, laba/rugi terealisasi)."""
    unit = modal = real = 0.0
    for t in trx:
        if t["tipe"] == "beli": modal += t["unit"] * t["harga"] + t["biaya"]; unit += t["unit"]
        else:
            avg = modal / unit if unit > 1e-12 else 0.0
            real += t["unit"] * t["harga"] - t["biaya"] - avg * t["unit"]; modal -= avg * t["unit"]; unit -= t["unit"]
    if unit < 1e-9: unit, modal = 0.0, 0.0
    return unit, modal, real


def portofolio():
    d = db(); out = []
    for a in d.execute("SELECT * FROM aset ORDER BY jenis, kode").fetchall():
        trx = d.execute("SELECT * FROM trx_investasi WHERE aset_id=? ORDER BY tanggal, id", (a["id"],)).fetchall()
        unit, modal, real = hitung_posisi(trx)
        h = d.execute("SELECT * FROM harga_aset WHERE aset_id=?", (a["id"],)).fetchone()
        hg = h["harga"] if h and h["harga"] is not None else None
        usang = bool(h and h["waktu"] and h["status"] == "ok" and (datetime.now() - datetime.fromisoformat(h["waktu"])).total_seconds() > 86400)
        nilai = unit * hg if hg is not None else None
        out.append(dict(a, unit=unit, modal=modal, real=real, n_trx=len(trx), harga=hg, sumber=h["sumber"] if h else None, waktu=h["waktu"] if h else None,
                        status=h["status"] if h else None, galat=h["galat"] if h else None, usang=usang, nilai=nilai,
                        untung=(nilai - modal) if nilai is not None else None, persen=((nilai - modal) * 100 / modal) if nilai is not None and modal > 0 else None))
    return out


def ringkas(p):
    aktif = [a for a in p if a["unit"] > 0]; berharga = [a for a in aktif if a["nilai"] is not None]
    modal_b = sum(a["modal"] for a in berharga); nilai = sum(a["nilai"] for a in berharga)
    dist = {}
    for a in aktif: dist[a["jenis"]] = dist.get(a["jenis"], 0) + (a["nilai"] if a["nilai"] is not None else a["modal"])
    tot = sum(dist.values()) or 1
    return dict(modal=sum(a["modal"] for a in aktif), nilai=nilai, untung=nilai - modal_b, persen=((nilai - modal_b) * 100 / modal_b) if modal_b > 0 else None,
                real=sum(a["real"] for a in p), tanpa_harga=len(aktif) - len(berharga), dist=sorted(((k, v, v * 100 / tot) for k, v in dist.items()), key=lambda t: -t[1]))


def simpan_harga(aset_id, hg, sumber, status, galat=None):
    d = db()
    d.execute("INSERT INTO harga_aset(aset_id,harga,waktu,sumber,status,galat) VALUES(?,?,?,?,?,?) ON CONFLICT(aset_id) DO UPDATE SET harga=excluded.harga, waktu=excluded.waktu, sumber=excluded.sumber, status=excluded.status, galat=excluded.galat",
              (aset_id, hg, now(), sumber, status, galat))


def perbarui_harga(ids=None):
    """Ambil harga live. Jika gagal, harga lama dipertahankan dan ditandai gagal. Tidak ada harga yang dikarang."""
    d = db(); ok = gagal = 0; pesan = []
    for a in d.execute("SELECT * FROM aset").fetchall():
        if (ids and a["id"] not in ids) or not harga_mod.otomatis(a["jenis"]): continue
        try:
            hg, sumber = harga_mod.ambil(a["jenis"], a["kode"]); simpan_harga(a["id"], hg, sumber, "ok"); ok += 1
        except harga_mod.HargaError as e:
            lama = d.execute("SELECT * FROM harga_aset WHERE aset_id=?", (a["id"],)).fetchone(); gagal += 1; pesan.append(f"{a['kode']}: {e}")
            d.execute("INSERT INTO harga_aset(aset_id,harga,waktu,sumber,status,galat) VALUES(?,?,?,?,?,?) ON CONFLICT(aset_id) DO UPDATE SET status='gagal', galat=excluded.galat",
                      (a["id"], None, None, None, "gagal", str(e)))
    d.commit(); return ok, gagal, pesan


def cari_atau_buat_aset(jenis, kode, nama):
    d = db(); r = d.execute("SELECT id FROM aset WHERE jenis=? AND kode=?", (jenis, kode)).fetchone()
    if r: return r["id"]
    return d.execute("INSERT INTO aset(jenis,kode,nama,satuan) VALUES(?,?,?,?)", (jenis, kode, (nama or kode)[:60], SATUAN_DEF[jenis])).lastrowid


def milik(aset_id):
    r = db().execute("SELECT * FROM trx_investasi WHERE aset_id=? ORDER BY tanggal, id", (aset_id,)).fetchall()
    return hitung_posisi(r)[0]


def validasi_trx(f, aset_id, desimal):
    tipe = f.get("tipe"); tgl = valid_date(f.get("tanggal")); unit = angka_float(f.get("unit"), desimal); hg = angka_float(f.get("harga"), False); biaya = rupiah_int(f.get("biaya"))
    if tipe not in ("beli", "jual"): return None, "Pilih jenis transaksi (beli atau jual)."
    if not tgl: return None, "Tanggal tidak valid."
    if not unit or unit <= 0: return None, "Jumlah unit harus lebih dari 0."
    if hg is None or hg < 0: return None, "Harga per unit tidak valid."
    if tipe == "jual" and unit > milik(aset_id) + 1e-9: return None, "Jumlah yang dijual melebihi yang dimiliki."
    return dict(tipe=tipe, tanggal=tgl, unit=unit, harga=hg, biaya=biaya), None


@app.get("/investasi")
def investasi():
    p = portofolio(); return render_template("investasi.html", p=p, r=ringkas(p), aset_opsi=p, otomatis=harga_mod.otomatis)


@app.post("/investasi/aset")
def investasi_aset():
    f = request.form; jenis = f.get("jenis"); kode = re.sub(r"\s+", "", (f.get("kode") or "").upper())[:20]
    if jenis not in JENIS_ASET or not kode: flash("Pilih jenis aset dan isi kode atau nama singkat.", "error")
    elif db().execute("SELECT 1 FROM aset WHERE jenis=? AND kode=?", (jenis, kode)).fetchone(): flash("Aset itu sudah ada.", "error")
    else: cari_atau_buat_aset(jenis, kode, (f.get("nama") or "").strip()); db().commit(); flash("Aset ditambahkan.", "ok")
    return redirect(url_for("investasi"))


@app.post("/investasi/transaksi")
def investasi_transaksi():
    a = db().execute("SELECT * FROM aset WHERE id=?", (request.form.get("aset_id", type=int),)).fetchone()
    if not a: flash("Pilih aset.", "error"); return redirect(url_for("investasi"))
    data, err = validasi_trx(request.form, a["id"], a["jenis"] != "Saham")
    if err: flash(err, "error")
    else:
        db().execute("INSERT INTO trx_investasi(aset_id,tipe,tanggal,unit,harga,biaya,sumber_input,dibuat) VALUES(?,?,?,?,?,?,?,?)", (a["id"], data["tipe"], data["tanggal"], data["unit"], data["harga"], data["biaya"], "manual", now()))
        db().commit(); flash("Transaksi investasi tersimpan.", "ok")
    return redirect(url_for("investasi_detail", aid=a["id"]) if not err else url_for("investasi"))


@app.get("/investasi/<int:aid>")
def investasi_detail(aid):
    a = next((x for x in portofolio() if x["id"] == aid), None) or abort(404)
    trx = db().execute("SELECT * FROM trx_investasi WHERE aset_id=? ORDER BY tanggal DESC, id DESC", (aid,)).fetchall()
    return render_template("investasi_detail.html", a=a, trx=trx, otomatis=harga_mod.otomatis(a["jenis"]))


@app.post("/investasi/<int:aid>/harga")
def investasi_harga(aid):
    hg = angka_float(request.form.get("harga"), False)
    if hg is None or hg < 0: flash("Harga tidak valid.", "error")
    else: simpan_harga(aid, hg, "Manual", "manual"); db().commit(); flash("Harga manual disimpan.", "ok")
    return redirect(url_for("investasi_detail", aid=aid))


@app.post("/investasi/perbarui")
def investasi_perbarui():
    aid = request.form.get("aset_id", type=int); ok, gagal, pesan = perbarui_harga([aid] if aid else None)
    if not ok and not gagal: flash("Tidak ada aset yang punya sumber harga otomatis (saham, kripto, emas). Reksa dana, obligasi, dan lainnya diisi manual.", "error")
    else: flash(f"Harga diperbarui: {ok} berhasil, {gagal} gagal." + (" " + "; ".join(pesan) if pesan else ""), "ok" if not gagal else "error")
    return redirect(request.referrer or url_for("investasi"))


@app.post("/investasi/transaksi/<int:tid>/hapus")
def investasi_trx_hapus(tid):
    r = db().execute("SELECT aset_id FROM trx_investasi WHERE id=?", (tid,)).fetchone() or abort(404)
    db().execute("DELETE FROM trx_investasi WHERE id=?", (tid,)); db().commit(); flash("Transaksi investasi dihapus.", "ok")
    return redirect(url_for("investasi_detail", aid=r["aset_id"]))


@app.post("/investasi/<int:aid>/hapus")
def investasi_aset_hapus(aid):
    if db().execute("SELECT COUNT(*) FROM trx_investasi WHERE aset_id=?", (aid,)).fetchone()[0]: flash("Aset masih punya transaksi. Hapus transaksinya dulu.", "error"); return redirect(url_for("investasi_detail", aid=aid))
    db().execute("DELETE FROM aset WHERE id=?", (aid,)); db().commit(); flash("Aset dihapus.", "ok"); return redirect(url_for("investasi"))


@app.route("/investasi/scan", methods=["GET", "POST"])
def investasi_scan():
    mesin = ocr.tersedia() if ocr else None
    if request.method == "GET": return render_template("investasi_scan.html", mesin=mesin)
    if not mesin: flash("OCR belum terpasang di komputer ini. Lihat petunjuk di bawah.", "error"); return render_template("investasi_scan.html", mesin=mesin)
    f = request.files.get("gambar")
    try: lines, im = ocr.baca_baris(f.read() if f else b"")
    except ValueError as e: flash(str(e), "error"); return render_template("investasi_scan.html", mesin=mesin)
    except Exception: app.logger.exception("OCR investasi gagal"); flash("Gambar tidak bisa diproses. Coba gambar lain atau isi manual.", "error"); return render_template("investasi_scan.html", mesin=mesin)
    dr = ocr_invest.parse_investasi(lines)
    if not lines or (dr["unit"] is None and dr["total"] is None and not dr["kode"]): return render_template("investasi_scan.html", mesin=mesin, gagal=True)
    buf = io.BytesIO(); im2 = im.copy(); im2.thumbnail((520, 520)); im2.save(buf, "JPEG", quality=70)
    return render_template("investasi_draft.html", d=dr, foto="data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), tanggal=dr["tanggal"] or date.today().isoformat())


@app.post("/investasi/terapkan")
def investasi_terapkan():
    f = request.form; jenis = f.get("jenis"); kode = re.sub(r"\s+", "", (f.get("kode") or "").upper())[:20]
    if jenis not in JENIS_ASET or not kode: flash("Jenis aset dan kode wajib diisi. Periksa kembali hasil pembacaan.", "error"); return redirect(url_for("investasi_scan"))
    d = db(); r = d.execute("SELECT id FROM aset WHERE jenis=? AND kode=?", (jenis, kode)).fetchone(); aid = r["id"] if r else None
    data, err = validasi_trx(f, aid or 0, jenis != "Saham")
    if err: flash(err, "error"); return redirect(url_for("investasi_scan"))
    aid = aid or cari_atau_buat_aset(jenis, kode, (f.get("nama") or "").strip())
    d.execute("INSERT INTO trx_investasi(aset_id,tipe,tanggal,unit,harga,biaya,sumber_input,dibuat) VALUES(?,?,?,?,?,?,?,?)", (aid, data["tipe"], data["tanggal"], data["unit"], data["harga"], data["biaya"], "scan", now()))
    d.commit(); flash("Transaksi investasi dari scan sudah diterapkan.", "ok"); return redirect(url_for("investasi_detail", aid=aid))

# ---------------- Scan struk ----------------
@app.route("/scan", methods=["GET", "POST"])
def scan():
    mesin = ocr.tersedia() if ocr else None
    if request.method == "GET": return render_template("scan.html", mesin=mesin)
    if not mesin:
        flash("OCR belum terpasang di komputer ini. Lihat petunjuk di bawah, atau isi transaksi manual.", "error"); return render_template("scan.html", mesin=mesin)
    f = request.files.get("struk")
    try: h = ocr.baca_struk(f.read() if f else b"")
    except ValueError as e:
        flash(str(e), "error"); return render_template("scan.html", mesin=mesin)
    except Exception:
        app.logger.exception("OCR gagal"); flash("Struk tidak bisa diproses. Coba foto lain atau isi manual.", "error"); return render_template("scan.html", mesin=mesin)
    if not h["baris"] or (h["total"] is None and not h["merchant"]): return render_template("scan.html", mesin=mesin, gagal=True)
    kat = conf = None; top = []
    if h["deskripsi"]: kat, conf, top = predict(h["deskripsi"])
    aturan = h.get("kategori_aturan")
    if aturan:  # merchant dikenali dari daftar: kategori dari aturan, keyakinan yang ditampilkan tetap peluang model untuk kategori itu
        peluang = dict(zip(MODEL.classes_, MODEL.predict_proba([h["deskripsi"]])[0])) if h["deskripsi"] else {}
        kat, conf = aturan, float(peluang.get(aturan, 0.0)); top = [(aturan, conf)] + [t for t in top if t[0] != aturan]
    buf = io.BytesIO(); im = h["gambar"].copy(); im.thumbnail((520, 520)); im.save(buf, "JPEG", quality=70)
    foto = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    return render_template("scan_hasil.html", h=h, kat=kat, conf=conf, top=top, rendah=(not aturan and (conf is None or conf < CONF_MIN)), aturan=bool(aturan), foto=foto, rekening=accounts(), tanggal=h["tanggal"] or date.today().isoformat())


@app.errorhandler(413)
def terlalu_besar(_):
    flash("Ukuran foto maksimal 5 MB.", "error"); return render_template("scan.html", mesin=ocr.tersedia() if ocr else None), 413

# ---------------- Penelitian ----------------
@app.get("/penelitian")
def penelitian():
    d = db()
    s = d.execute("SELECT COUNT(*) n, AVG(sesuai) acc, AVG(durasi_ms) dur, AVG(keyakinan) conf FROM log_klasifikasi").fetchone()
    per = d.execute("SELECT kategori_final k, COUNT(*) n, SUM(1-sesuai) koreksi FROM log_klasifikasi GROUP BY kategori_final ORDER BY n DESC").fetchall()
    return render_template("penelitian.html", s=s, per=per, info=INFO)


@app.get("/penelitian/ekspor.csv")
def ekspor():
    cur = db().execute("SELECT * FROM log_klasifikasi ORDER BY id"); rows = cur.fetchall()
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow([c[0] for c in cur.description])
    for r in rows: w.writerow(list(r))
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=log_klasifikasi.csv"})



def get_set(k, default=None):
    r = db().execute("SELECT nilai FROM pengaturan WHERE kunci=?", (k,)).fetchone()
    return r["nilai"] if r and r["nilai"] else default


def bulan_ini(): return date.today().strftime("%Y-%m")


def status_anggaran():
    rows = db().execute("SELECT a.kategori, a.batas, COALESCE((SELECT SUM(nominal) FROM transaksi t WHERE t.jenis='pengeluaran' AND t.kategori=a.kategori AND substr(t.tanggal,1,7)=?),0) AS terpakai FROM anggaran a ORDER BY a.kategori", (bulan_ini(),)).fetchall()
    out = []
    for r in rows:
        p = round(r["terpakai"] * 100 / r["batas"])
        out.append(dict(kategori=r["kategori"], batas=r["batas"], terpakai=r["terpakai"], persen=p, status="terlampaui" if p > 100 else "mendekati" if p >= 80 else "aman"))
    return out


def status_target():
    rows = db().execute("SELECT t.*, COALESCE((SELECT SUM(jumlah) FROM kontribusi k WHERE k.target_id=t.id),0) AS terkumpul FROM target_tabungan t ORDER BY t.id").fetchall()
    return [dict(r, persen=min(round(r["terkumpul"] * 100 / r["target"]), 100), tercapai=r["terkumpul"] >= r["target"]) for r in rows]


def notifikasi_items():
    out = []
    for a in status_anggaran():
        if a["status"] == "terlampaui": out.append(("no", f"Anggaran {a['kategori']} terlampaui", f"Terpakai {a['persen']}% dari batas {rp(a['batas'])}.", "anggaran"))
        elif a["status"] == "mendekati": out.append(("am", f"Anggaran {a['kategori']} mendekati batas", f"{a['persen']}% anggaran sudah terpakai.", "anggaran"))
    for t in status_target():
        if t["tercapai"]: out.append(("ok", f"Target {t['nama']} tercapai", f"Terkumpul {rp(t['terkumpul'])} dari target {rp(t['target'])}.", "tabungan"))
    n = db().execute("SELECT COUNT(*) FROM log_klasifikasi WHERE keyakinan<? AND substr(waktu,1,10)>=date('now','-7 day')", (CONF_MIN,)).fetchone()[0]
    if n: out.append(("am", f"{n} transaksi berkeyakinan rendah", "Dalam 7 hari terakhir. Periksa kategorinya di Riwayat.", "riwayat"))
    return out


@app.context_processor
def inject_notif():
    try: return {"notif_count": len(notifikasi_items())}
    except sqlite3.Error: return {"notif_count": 0}


@app.route("/anggaran", methods=["GET", "POST"])
def anggaran():
    if request.method == "POST":
        kat, batas = request.form.get("kategori"), rupiah_int(request.form.get("batas"))
        if kat not in CATS or kat == "Pemasukan": flash("Pilih kategori pengeluaran.", "error")
        else:
            d = db()
            if batas > 0: d.execute("INSERT INTO anggaran(kategori,batas) VALUES(?,?) ON CONFLICT(kategori) DO UPDATE SET batas=excluded.batas", (kat, batas)); flash("Anggaran disimpan.", "ok")
            else: d.execute("DELETE FROM anggaran WHERE kategori=?", (kat,)); flash("Anggaran dihapus.", "ok")
            d.commit(); return redirect(url_for("anggaran"))
    st = status_anggaran()
    return render_template("anggaran.html", st=st, total_batas=sum(a["batas"] for a in st), total_pakai=sum(a["terpakai"] for a in st), bulan=bulan_ini())


@app.route("/tabungan", methods=["GET", "POST"])
def tabungan():
    d = db(); f = request.form
    if request.method == "POST":
        if f.get("aksi") == "target":
            nama, tgt = (f.get("nama") or "").strip()[:60], rupiah_int(f.get("target"))
            if not nama or tgt <= 0: flash("Nama dan target nominal wajib diisi.", "error")
            else: d.execute("INSERT INTO target_tabungan(nama,target,tenggat,dibuat) VALUES(?,?,?,?)", (nama, tgt, valid_date(f.get("tenggat")), now())); d.commit(); flash("Target dibuat.", "ok")
        elif f.get("aksi") == "dana":
            tid, jml = f.get("target_id", type=int), rupiah_int(f.get("jumlah"))
            if not d.execute("SELECT 1 FROM target_tabungan WHERE id=?", (tid,)).fetchone() or jml <= 0: flash("Pilih target dan isi jumlah lebih dari 0.", "error")
            else: d.execute("INSERT INTO kontribusi(target_id,tanggal,jumlah) VALUES(?,?,?)", (tid, date.today().isoformat(), jml)); d.commit(); flash("Dana ditambahkan.", "ok")
        return redirect(url_for("tabungan"))
    return render_template("tabungan.html", st=status_target())


@app.get("/notifikasi")
def notifikasi(): return render_template("notifikasi.html", notif=notifikasi_items())


@app.get("/lainnya")
def lainnya(): return render_template("lainnya.html")


@app.route("/pengaturan", methods=["GET", "POST"])
def pengaturan():
    if request.method == "POST":
        rid = (request.form.get("responden_id") or "").strip()
        if rid and not re.fullmatch(r"[A-Za-z0-9-]{1,20}", rid): flash("ID responden hanya huruf, angka, dan tanda hubung (maks. 20). Jangan pakai nama asli.", "error")
        else:
            d = db(); d.execute("INSERT INTO pengaturan(kunci,nilai) VALUES('responden_id',?) ON CONFLICT(kunci) DO UPDATE SET nilai=excluded.nilai", (rid,)); d.commit(); flash("ID responden disimpan.", "ok")
        return redirect(url_for("pengaturan"))
    return render_template("pengaturan.html", rid=get_set("responden_id", ""))


@app.post("/pengaturan/reset")
def reset():
    if request.form.get("konfirmasi") != "HAPUS": flash("Ketik HAPUS untuk mengonfirmasi.", "error"); return redirect(url_for("pengaturan"))
    d = db()
    for t in ("trx_investasi", "harga_aset", "aset", "kontribusi", "target_tabungan", "anggaran", "log_klasifikasi", "transfer", "transaksi", "rekening"): d.execute(f"DELETE FROM {t}")
    d.execute("INSERT INTO rekening(nama,jenis,saldo_awal,utama,dibuat) VALUES('Tunai','Tunai',0,1,?)", (now(),)); d.commit()
    flash("Semua data dikosongkan. Aplikasi siap untuk responden berikutnya.", "ok"); return redirect(url_for("pengaturan"))


@app.get("/pengaturan/backup")
def backup():
    from flask import send_file
    db().commit(); return send_file(app.config["DB_PATH"], as_attachment=True, download_name="keuangan-backup.db")


@app.errorhandler(404)
def nf(_): return render_template("404.html"), 404


init_db()
if __name__ == "__main__":
    import argparse, socket
    ap = argparse.ArgumentParser(); ap.add_argument("--wifi", action="store_true", help="izinkan akses dari perangkat lain di Wi-Fi yang sama"); a = ap.parse_args()
    if a.wifi:
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.connect(("8.8.8.8", 80)); ip = u.getsockname()[0]; u.close()
        except OSError: ip = "IP-laptopmu"
        print(f"\nBuka dari perangkat lain di Wi-Fi yang sama: http://{ip}:5000\nGunakan hanya di jaringan tepercaya (belum ada login).\n")
        app.run(host="0.0.0.0", port=5000, debug=False)
    else:
        app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
