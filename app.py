"""Keuanganku: aplikasi manajemen keuangan pribadi dengan kategorisasi transaksi otomatis (ML)."""
import calendar, csv, io, json, math, os, re, sqlite3, tempfile
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import joblib
from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.datastructures import MultiDict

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
CATS = list(INFO["labels"])
for _kategori_piutang in ("Piutang", "Pelunasan Piutang"):
    if _kategori_piutang not in CATS:
        CATS.append(_kategori_piutang)
JENIS_REK = ["Bank", "Tunai", "E-wallet", "Tabungan", "Lainnya"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS rekening(
  id INTEGER PRIMARY KEY AUTOINCREMENT, nama TEXT NOT NULL, jenis TEXT NOT NULL,
  saldo_awal INTEGER NOT NULL DEFAULT 0, utama INTEGER NOT NULL DEFAULT 0, dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transaksi(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tanggal TEXT NOT NULL,
  jenis TEXT NOT NULL CHECK(jenis IN ('pemasukan','pengeluaran')),
  nominal INTEGER NOT NULL CHECK(nominal > 0), kategori TEXT NOT NULL, deskripsi TEXT NOT NULL,
  rekening_id INTEGER NOT NULL REFERENCES rekening(id), sumber_input TEXT NOT NULL DEFAULT 'manual', dibuat TEXT NOT NULL,
  keyakinan REAL, sudah_dicek INTEGER NOT NULL DEFAULT 0, catatan TEXT);
CREATE TABLE IF NOT EXISTS transfer(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tanggal TEXT NOT NULL, dari_id INTEGER NOT NULL REFERENCES rekening(id),
  ke_id INTEGER NOT NULL REFERENCES rekening(id), nominal INTEGER NOT NULL CHECK(nominal > 0), catatan TEXT, dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS log_klasifikasi(
  id INTEGER PRIMARY KEY AUTOINCREMENT, waktu TEXT NOT NULL, deskripsi TEXT NOT NULL, prediksi TEXT NOT NULL,
  keyakinan REAL NOT NULL, kategori_final TEXT NOT NULL, sesuai INTEGER NOT NULL, durasi_ms INTEGER, sumber_input TEXT NOT NULL DEFAULT 'manual');
CREATE TABLE IF NOT EXISTS anggaran(
  bulan TEXT NOT NULL, kategori TEXT NOT NULL, batas INTEGER NOT NULL CHECK(batas > 0),
  catatan TEXT, PRIMARY KEY(bulan,kategori));
CREATE TABLE IF NOT EXISTS target_tabungan(id INTEGER PRIMARY KEY AUTOINCREMENT, nama TEXT NOT NULL, target INTEGER NOT NULL CHECK(target > 0), tenggat TEXT, dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kontribusi(id INTEGER PRIMARY KEY AUTOINCREMENT, target_id INTEGER NOT NULL REFERENCES target_tabungan(id) ON DELETE CASCADE, tanggal TEXT NOT NULL, jumlah INTEGER NOT NULL CHECK(jumlah > 0));
CREATE TABLE IF NOT EXISTS pengaturan(kunci TEXT PRIMARY KEY, nilai TEXT);
CREATE TABLE IF NOT EXISTS aset(id INTEGER PRIMARY KEY AUTOINCREMENT, jenis TEXT NOT NULL, kode TEXT NOT NULL, nama TEXT NOT NULL, satuan TEXT NOT NULL, UNIQUE(jenis,kode));
CREATE TABLE IF NOT EXISTS trx_investasi(id INTEGER PRIMARY KEY AUTOINCREMENT, aset_id INTEGER NOT NULL REFERENCES aset(id), tipe TEXT NOT NULL CHECK(tipe IN ('beli','jual')), tanggal TEXT NOT NULL,
  unit REAL NOT NULL CHECK(unit > 0), harga REAL NOT NULL CHECK(harga >= 0), biaya INTEGER NOT NULL DEFAULT 0, sumber_input TEXT NOT NULL DEFAULT 'manual', dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS harga_aset(aset_id INTEGER PRIMARY KEY REFERENCES aset(id) ON DELETE CASCADE, harga REAL, waktu TEXT, sumber TEXT, status TEXT, galat TEXT);
CREATE TABLE IF NOT EXISTS piutang(
  id INTEGER PRIMARY KEY AUTOINCREMENT, peminjam TEXT NOT NULL, nominal INTEGER NOT NULL CHECK(nominal > 0),
  tanggal TEXT NOT NULL, jatuh_tempo TEXT, rekening_id INTEGER NOT NULL REFERENCES rekening(id),
  catatan TEXT, transaksi_keluar_id INTEGER REFERENCES transaksi(id), dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pembayaran_piutang(
  id INTEGER PRIMARY KEY AUTOINCREMENT, piutang_id INTEGER NOT NULL REFERENCES piutang(id) ON DELETE CASCADE,
  tanggal TEXT NOT NULL, nominal INTEGER NOT NULL CHECK(nominal > 0),
  bunga INTEGER NOT NULL DEFAULT 0 CHECK(bunga >= 0), rekening_id INTEGER NOT NULL REFERENCES rekening(id),
  transaksi_bayar_id INTEGER REFERENCES transaksi(id), transaksi_bunga_id INTEGER REFERENCES transaksi(id),
  dibuat TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS undo_action(
  id INTEGER PRIMARY KEY CHECK(id=1), label TEXT NOT NULL, payload TEXT NOT NULL,
  expires_at TEXT NOT NULL, reset_data INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_trx_tgl ON transaksi(tanggal);
CREATE INDEX IF NOT EXISTS ix_trx_rek ON transaksi(rekening_id);
"""
UNDO_TABLES = (
    "rekening", "transaksi", "transfer", "log_klasifikasi", "anggaran",
    "target_tabungan", "kontribusi", "pengaturan", "aset", "trx_investasi",
    "harga_aset", "piutang", "pembayaran_piutang",
)
UNDO_RESTORE_ORDER = (
    "rekening", "transaksi", "transfer", "log_klasifikasi", "anggaran",
    "target_tabungan", "aset", "trx_investasi", "harga_aset", "pengaturan",
    "piutang", "kontribusi", "pembayaran_piutang",
)
RESET_DELETE_ORDER = (
    "pembayaran_piutang", "piutang", "trx_investasi", "harga_aset", "aset",
    "kontribusi", "target_tabungan", "anggaran", "log_klasifikasi", "transfer",
    "transaksi", "rekening", "pengaturan",
)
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
    kol = [r[1] for r in c.execute("PRAGMA table_info(transaksi)")]
    if "keyakinan" not in kol:
        c.execute("ALTER TABLE transaksi ADD COLUMN keyakinan REAL")
        c.execute(
            "UPDATE transaksi SET keyakinan=("
            "SELECT l.keyakinan FROM log_klasifikasi l "
            "WHERE l.deskripsi=transaksi.deskripsi AND l.kategori_final=transaksi.kategori "
            "AND l.sumber_input=transaksi.sumber_input "
            "AND ABS(strftime('%s',l.waktu)-strftime('%s',transaksi.dibuat))<=10 "
            "ORDER BY ABS(strftime('%s',l.waktu)-strftime('%s',transaksi.dibuat)), l.id DESC LIMIT 1) "
            "WHERE EXISTS (SELECT 1 FROM log_klasifikasi l "
            "WHERE l.deskripsi=transaksi.deskripsi AND l.kategori_final=transaksi.kategori "
            "AND l.sumber_input=transaksi.sumber_input "
            "AND ABS(strftime('%s',l.waktu)-strftime('%s',transaksi.dibuat))<=10)"
        )
    kol = [r[1] for r in c.execute("PRAGMA table_info(transaksi)")]
    if "sudah_dicek" not in kol:
        c.execute("ALTER TABLE transaksi ADD COLUMN sudah_dicek INTEGER NOT NULL DEFAULT 0")
    kol = [r[1] for r in c.execute("PRAGMA table_info(transaksi)")]
    if "catatan" not in kol:
        c.execute("ALTER TABLE transaksi ADD COLUMN catatan TEXT")
    kol = [r[1] for r in c.execute("PRAGMA table_info(anggaran)")]
    if "bulan" not in kol:
        bulan_migrasi = date.today().strftime("%Y-%m")
        c.execute("ALTER TABLE anggaran RENAME TO anggaran_lama")
        c.execute("""
            CREATE TABLE anggaran(
              bulan TEXT NOT NULL, kategori TEXT NOT NULL, batas INTEGER NOT NULL CHECK(batas > 0),
              catatan TEXT, PRIMARY KEY(bulan,kategori))
        """)
        c.execute(
            "INSERT INTO anggaran(bulan,kategori,batas) SELECT ?,kategori,batas FROM anggaran_lama",
            (bulan_migrasi,),
        )
        c.execute("DROP TABLE anggaran_lama")
    elif "catatan" not in kol:
        c.execute("ALTER TABLE anggaran ADD COLUMN catatan TEXT")
    c.commit(); c.close()


def now(): return datetime.now().isoformat(timespec="seconds")
def rupiah_int(s): d = re.sub(r"\D", "", str(s or "")); return int(d) if d else 0


def snapshot_rows(d, table, where="1=1", params=()):
    if table not in UNDO_TABLES:
        raise ValueError("Tabel tidak diizinkan untuk snapshot undo.")
    return [dict(row) for row in d.execute(f"SELECT * FROM {table} WHERE {where}", params)]


def save_undo(d, label, payload, reset_data=False):
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat(timespec="milliseconds")
    d.execute(
        "INSERT INTO undo_action(id,label,payload,expires_at,reset_data) VALUES(1,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET label=excluded.label,payload=excluded.payload,"
        "expires_at=excluded.expires_at,reset_data=excluded.reset_data",
        (label, json.dumps(payload), expires_at, int(reset_data)),
    )


def restore_rows(d, payload):
    for table in UNDO_RESTORE_ORDER:
        if table not in payload:
            continue
        if table not in UNDO_TABLES:
            raise ValueError("Tabel snapshot undo tidak dikenal.")
        for row in payload[table]:
            columns = list(row)
            if not columns:
                continue
            names = ", ".join(f'"{column}"' for column in columns)
            values = ", ".join("?" for _ in columns)
            d.execute(
                f'INSERT INTO "{table}" ({names}) VALUES ({values})',
                [row[column] for column in columns],
            )


def clear_application_data(d):
    for table in RESET_DELETE_ORDER:
        d.execute(f'DELETE FROM "{table}"')


def pending_undo():
    d = db()
    row = d.execute("SELECT label, expires_at FROM undo_action WHERE id=1").fetchone()
    if not row:
        return None
    expires_at = datetime.fromisoformat(row["expires_at"])
    seconds_left = math.ceil((expires_at - datetime.now(timezone.utc)).total_seconds())
    if seconds_left <= 0:
        d.execute("DELETE FROM undo_action WHERE id=1")
        d.commit()
        return None
    return dict(row, seconds_left=seconds_left)


_KATA_ANGKA = {
    "nol": 0, "kosong": 0, "satu": 1, "se": 1, "dua": 2, "tiga": 3, "empat": 4,
    "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9, "sepuluh": 10,
    "sebelas": 11, "seratus": 100, "seribu": 1000, "sejuta": 1000000,
    "semiliar": 1000000000,
}
_SKALA_ANGKA = {"ribu": 1000, "juta": 1000000, "miliar": 1000000000}
_TOKEN_ANGKA = sorted((*_KATA_ANGKA, "belas", "puluh", "ratus", *_SKALA_ANGKA), key=len, reverse=True)
_JUMLAH_ANGKA = re.compile(r"(?<!\w)(?:rp\s*)?(\d[\d.,]*\d|\d)\s*(rb|ribu|jt|juta|miliar|rupiah)?\b", re.I)
_JUMLAH_KATA = re.compile(
    r"\b((?:" + "|".join(map(re.escape, _TOKEN_ANGKA)) + r")(?:[\s-]+(?:" +
    "|".join(map(re.escape, _TOKEN_ANGKA)) + r"))*)\s+(ribu|juta|miliar|rupiah)\b",
    re.I,
)


def _angka_terbilang(teks):
    total = bagian = 0
    for kata in re.sub(r"-+", " ", teks.lower()).split():
        if kata in _KATA_ANGKA:
            bagian += _KATA_ANGKA[kata]
        elif kata == "belas":
            bagian = max(bagian, 1) + 10
        elif kata == "puluh":
            bagian = max(bagian, 1) * 10
        elif kata == "ratus":
            bagian = max(bagian, 1) * 100
        elif kata in _SKALA_ANGKA:
            total += max(bagian, 1) * _SKALA_ANGKA[kata]
            bagian = 0
    return total + bagian


def _nominal_ucapan(teks, skala):
    if skala in ("rb", "ribu", "jt", "juta", "miliar"):
        pengali = {"rb": 1000, "ribu": 1000, "jt": 1000000, "juta": 1000000, "miliar": 1000000000}[skala]
    else:
        pengali = 1
    angka = teks.replace(" ", "")
    if "," in angka and "." in angka:
        angka = angka.replace(".", "").replace(",", ".") if angka.rfind(",") > angka.rfind(".") else angka.replace(",", "")
    elif "," in angka or "." in angka:
        pemisah = "," if "," in angka else "."
        bagian = angka.split(pemisah)
        if len(bagian) > 2 or (len(bagian[-1]) == 3 and not skala):
            angka = "".join(bagian)
        else:
            angka = angka.replace(pemisah, ".")
    try:
        return int(round(float(angka) * pengali))
    except ValueError:
        return 0


def parse_ucapan_transaksi(teks, tanggal_lokal=None):
    """Ubah ucapan sederhana menjadi draf; transaksi tetap harus ditinjau sebelum disimpan."""
    ucapan = re.sub(r"\s+", " ", str(teks or "").strip().lower())
    if not ucapan:
        return None, "Ucapan belum terbaca. Coba bicara lagi."

    hari_ini = valid_date(tanggal_lokal) or date.today().isoformat()
    tanggal = date.fromisoformat(hari_ini)
    m_tanggal = re.search(r"\b(kemarin\s+lusa|hari\s+ini|kemarin|lusa)\b", ucapan)
    if m_tanggal:
        tanggal = tanggal + timedelta(days={"kemarin lusa": -2, "kemarin": -1, "lusa": 2}.get(m_tanggal.group(1), 0))
        ucapan = ucapan[:m_tanggal.start()] + " " + ucapan[m_tanggal.end():]

    nominal = 0
    m_jumlah = _JUMLAH_ANGKA.search(ucapan)
    if m_jumlah:
        nominal = _nominal_ucapan(m_jumlah.group(1), (m_jumlah.group(2) or "").lower())
        ucapan = ucapan[:m_jumlah.start()] + " " + ucapan[m_jumlah.end():]
    else:
        m_jumlah = _JUMLAH_KATA.search(ucapan)
        if m_jumlah:
            nominal = _angka_terbilang(m_jumlah.group(1) + " " + m_jumlah.group(2).lower())
            ucapan = ucapan[:m_jumlah.start()] + " " + ucapan[m_jumlah.end():]

    if nominal <= 0:
        return None, "Nominal belum terbaca. Ucapkan, misalnya, “10 ribu” atau “sepuluh ribu”."

    jenis = "otomatis"
    if re.search(r"\b(pemasukan|gaji|gajian|uang masuk|menerima)\b", ucapan):
        jenis = "pemasukan"
    elif re.search(r"\b(pengeluaran|uang keluar)\b", ucapan):
        jenis = "pengeluaran"
    deskripsi = re.sub(
        r"\b(?:pemasukan|pengeluaran|uang masuk|uang keluar|catat(?:kan)?|transaksi|"
        r"hari ini|kemarin lusa|kemarin|lusa|rp|rupiah)\b",
        " ",
        ucapan,
    )
    deskripsi = re.sub(r"\s+", " ", deskripsi).strip(" ,.-")
    if not deskripsi:
        return None, "Deskripsi belum terbaca. Sebutkan transaksi, misalnya “makan nasi padang”."
    return dict(deskripsi=deskripsi[:200], nominal=nominal, tanggal=tanggal.isoformat(), jenis=jenis), None


def _alias_rekening(nama):
    nama = re.sub(r"[^a-z0-9]+", " ", str(nama).lower()).strip()
    if not nama:
        return []
    kata = nama.split()
    alias = {nama: 2}
    if kata[0] in ("bank", "rekening") and len(kata) > 1:
        nama_pendek = " ".join(kata[1:])
        alias[nama_pendek] = max(alias.get(nama_pendek, 0), 1)
        kata = kata[1:]
    if len(kata) > 1 and len(kata[0]) > 1:
        alias[kata[0]] = max(alias.get(kata[0], 0), 1)
    return list(alias.items())


def _hapus_alias_rekening(teks, alias):
    if not alias:
        return teks
    pola = r"\b(?:pakai|pake|gunakan|menggunakan|lewat|via|dengan|rekening|dari)(?:\s+rekening)?\s+" + re.escape(alias) + r"\b"
    return re.sub(r"\s+", " ", re.sub(pola, " ", teks, flags=re.IGNORECASE)).strip(" ,.-")


def cari_rekening_ucapan(teks, daftar_rekening):
    ucapan = " " + re.sub(r"[^a-z0-9]+", " ", str(teks or "").lower()).strip() + " "
    pemicu = re.compile(r"\b(?:pakai|pake|gunakan|menggunakan|lewat|via|dengan|rekening|dari)(?:\s+rekening)?$")
    skor_per_rekening = {}
    for rekening in daftar_rekening:
        for variasi, tingkat in _alias_rekening(rekening["nama"]):
            pola = re.compile(r"(?<!\w)" + re.escape(variasi) + r"(?!\w)")
            for cocok in pola.finditer(ucapan):
                if not pemicu.search(ucapan[:cocok.start()].rstrip()):
                    continue
                skor = tingkat * 1000 + len(variasi.split()) * 100 + len(variasi)
                sebelumnya = skor_per_rekening.get(rekening["id"])
                if sebelumnya is None or skor > sebelumnya[0]:
                    skor_per_rekening[rekening["id"]] = (skor, rekening, variasi)

    if not skor_per_rekening:
        return None, [], None
    skor_tertinggi = max(skor for skor, _, _ in skor_per_rekening.values())
    teratas = [cocok for cocok in skor_per_rekening.values() if cocok[0] == skor_tertinggi]
    if len(teratas) == 1:
        _, rekening, alias = teratas[0]
        return rekening, [], alias
    alias_cocok = {alias for _, _, alias in teratas}
    return None, [rekening["nama"] for _, rekening, _ in teratas], next(iter(alias_cocok)) if len(alias_cocok) == 1 else None


def cari_rekening_struk(lines, daftar_rekening):
    """Pilih rekening hanya jika baris struk menyebutnya dalam konteks pembayaran."""
    penanda_bayar = re.compile(r"\b(?:metode\s+pembayaran|pembayaran|payment|dibayar|debit|kredit|kartu|transfer|qris|tunai|cash)\b", re.I)
    skor_per_rekening = {}
    for line in lines:
        if not penanda_bayar.search(line):
            continue
        teks = " " + re.sub(r"[^a-z0-9]+", " ", line.lower()).strip() + " "
        for rekening in daftar_rekening:
            for alias, tingkat in _alias_rekening(rekening["nama"]):
                if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", teks):
                    skor = tingkat * 1000 + len(alias.split()) * 100 + len(alias)
                    lama = skor_per_rekening.get(rekening["id"])
                    if lama is None or skor > lama[0]:
                        skor_per_rekening[rekening["id"]] = (skor, rekening)
    if not skor_per_rekening:
        return None
    skor_tertinggi = max(skor for skor, _ in skor_per_rekening.values())
    teratas = [rekening for skor, rekening in skor_per_rekening.values() if skor == skor_tertinggi]
    return teratas[0] if len(teratas) == 1 else None


@app.template_filter("rp")
def rp(v):
    v = int(round(v or 0))
    return ("− " if v < 0 else "") + "Rp " + f"{abs(v):,}".replace(",", ".")


def _format_axis_amount(value):
    value = int(round(value))
    if value >= 1_000_000_000:
        divisor, suffix = 1_000_000_000, "M"
    elif value >= 1_000_000:
        divisor, suffix = 1_000_000, "jt"
    elif value >= 1_000:
        divisor, suffix = 1_000, "rb"
    else:
        return str(value)
    amount = f"{value / divisor:.1f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{amount} {suffix}"


def _nice_axis(maximum):
    if maximum <= 0:
        return 1, [{"label": "0", "pos": 100}]
    if maximum <= 4:
        return 4, [{"label": str(4 - index), "pos": index * 25} for index in range(5)]
    rough_step = maximum / 4
    magnitude = 10 ** math.floor(math.log10(rough_step))
    scaled_step = rough_step / magnitude
    step = next(candidate for candidate in (1, 2, 2.5, 5, 10) if candidate >= scaled_step) * magnitude
    axis_maximum = int(step * 4)
    ticks = [
        {"label": _format_axis_amount(axis_maximum - step * index), "pos": index * 25}
        for index in range(5)
    ]
    return axis_maximum, ticks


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
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", bulan):
        bulan = date.today().strftime("%Y-%m")
    try:
        periode = date.fromisoformat(bulan + "-01")
    except ValueError:
        bulan = date.today().strftime("%Y-%m")
        periode = date.fromisoformat(bulan + "-01")
    q = lambda sql, *a: d.execute(sql, a).fetchone()[0] or 0
    masuk = q("SELECT SUM(nominal) FROM transaksi WHERE jenis='pemasukan' AND kategori!='Pelunasan Piutang' AND substr(tanggal,1,7)=?", bulan)
    keluar = q("SELECT SUM(nominal) FROM transaksi WHERE jenis='pengeluaran' AND kategori!='Piutang' AND substr(tanggal,1,7)=?", bulan)
    kat = d.execute("SELECT kategori, SUM(nominal) total FROM transaksi WHERE jenis='pengeluaran' AND kategori!='Piutang' AND substr(tanggal,1,7)=? GROUP BY kategori ORDER BY total DESC", (bulan,)).fetchall()
    recent = d.execute("SELECT t.*, r.nama rekening FROM transaksi t JOIN rekening r ON r.id=t.rekening_id ORDER BY tanggal DESC, t.id DESC LIMIT 5").fetchall()
    bulan_list = sorted({r[0] for r in d.execute("SELECT DISTINCT substr(tanggal,1,7) FROM transaksi")} | {date.today().strftime("%Y-%m")}, reverse=True)

    nama_bulan = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
    nama_bulan_lengkap = ("Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember")
    bulan_grafik = []
    for offset in range(5, -1, -1):
        indeks_bulan = (periode.year - 1) * 12 + periode.month - 1 - offset
        if indeks_bulan >= 0:
            tahun, indeks_dalam_tahun = divmod(indeks_bulan, 12)
            bulan_grafik.append((f"{tahun + 1:04d}-{indeks_dalam_tahun + 1:02d}", tahun + 1, indeks_dalam_tahun))
    hasil_grafik = d.execute(
        "SELECT substr(tanggal,1,7) bulan,jenis,SUM(nominal) total FROM transaksi "
        "WHERE substr(tanggal,1,7) IN (" + ",".join("?" for _ in bulan_grafik) + ") "
        "AND NOT (jenis='pengeluaran' AND kategori='Piutang') "
        "AND NOT (jenis='pemasukan' AND kategori='Pelunasan Piutang') "
        "GROUP BY bulan,jenis",
        [item[0] for item in bulan_grafik],
    ).fetchall()
    nilai_grafik = {item[0]: {"masuk": 0, "keluar": 0} for item in bulan_grafik}
    for row in hasil_grafik:
        nilai_grafik[row["bulan"]]["masuk" if row["jenis"] == "pemasukan" else "keluar"] = row["total"]
    nilai_maks_grafik = max((max(nilai.values()) for nilai in nilai_grafik.values()), default=0)
    batas_grafik, trend_ticks = _nice_axis(nilai_maks_grafik)
    tren = []
    for indeks, (kunci_bulan, tahun, indeks_bulan) in enumerate(bulan_grafik):
        nilai = nilai_grafik[kunci_bulan]
        tren.append({
            "bulan": kunci_bulan,
            "label": nama_bulan[indeks_bulan],
            "nama": nama_bulan_lengkap[indeks_bulan],
            "tahun": tahun if indeks == 0 or indeks_bulan == 0 else "",
            "masuk": nilai["masuk"],
            "keluar": nilai["keluar"],
            "tinggi_masuk": max(4, round(nilai["masuk"] * 100 / batas_grafik)) if nilai["masuk"] else 0,
            "tinggi_keluar": max(4, round(nilai["keluar"] * 100 / batas_grafik)) if nilai["keluar"] else 0,
        })
    total = sum(a["saldo"] for a in accounts())
    return render_template("dashboard.html", bulan=bulan, bulan_list=bulan_list, masuk=masuk, keluar=keluar, total=total, kat=kat, recent=recent, maxk=(kat[0]["total"] if kat else 1), tren=tren, trend_ticks=trend_ticks, ada_tren=bool(hasil_grafik))


# ---------------- Transaksi ----------------
@app.post("/api/prediksi")
def api_prediksi():
    teks = ((request.get_json(silent=True) or {}).get("deskripsi") or "").strip()[:200]
    if not teks: return jsonify(error="Deskripsi kosong"), 400
    kat, conf, top = predict(teks)
    return jsonify(kategori=kat, keyakinan=round(conf, 4), top=[{"kategori": k, "keyakinan": round(p, 4)} for k, p in top], rendah=conf < CONF_MIN)


@app.post("/api/voice-parse")
def api_voice_parse():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("teks"), str):
        return jsonify(error="Ucapan harus dikirim sebagai teks."), 400
    teks = payload["teks"].strip()[:500]
    draf, err = parse_ucapan_transaksi(teks, payload.get("tanggal_lokal"))
    if err: return jsonify(error=err), 400
    rekening, rekening_ambigu, alias_rekening = cari_rekening_ucapan(teks, accounts())
    if rekening:
        deskripsi = _hapus_alias_rekening(draf["deskripsi"], alias_rekening)
        if deskripsi: draf["deskripsi"] = deskripsi
        draf["rekening_id"] = rekening["id"]
        draf["rekening_nama"] = rekening["nama"]
    elif rekening_ambigu:
        deskripsi = _hapus_alias_rekening(draf["deskripsi"], alias_rekening)
        if deskripsi: draf["deskripsi"] = deskripsi
        draf["rekening_ambigu"] = True
        draf["rekening_kandidat"] = rekening_ambigu
    elif re.search(r"\b(?:pakai|pake|gunakan|menggunakan|lewat|via|rekening)\b", teks, re.IGNORECASE):
        draf["rekening_tidak_ditemukan"] = True
    return jsonify(draf)


def baca_form(f):
    """Validasi input transaksi. Mengembalikan (data, error)."""
    desk = (f.get("deskripsi") or "").strip()[:200]
    nom = rupiah_int(f.get("nominal"))
    tgl = valid_date(f.get("tanggal"))
    kat = f.get("kategori")
    rek = f.get("rekening_id", type=int)
    catatan = (f.get("catatan") or "").strip()[:500]
    if not desk: return None, "Deskripsi wajib diisi."
    if nom <= 0: return None, "Nominal harus lebih dari 0."
    if not tgl: return None, "Tanggal tidak valid."
    if kat not in CATS: return None, "Pilih kategori yang benar."
    if not db().execute("SELECT 1 FROM rekening WHERE id=?", (rek,)).fetchone(): return None, "Pilih rekening."
    jenis = f.get("jenis", "otomatis")
    if jenis not in ("pemasukan", "pengeluaran"): jenis = "pemasukan" if kat == "Pemasukan" else "pengeluaran"
    return dict(deskripsi=desk, nominal=nom, tanggal=tgl, kategori=kat, rekening_id=rek, jenis=jenis, catatan=catatan), None


@app.route("/tambah", methods=["GET", "POST"])
def tambah():
    if request.method == "POST":
        data, err = baca_form(request.form)
        if err:
            flash(err, "error")
        else:
            d = db(); pred = request.form.get("prediksi", ""); conf = request.form.get("keyakinan", type=float)
            sumber = "scan" if request.form.get("sumber_input") == "scan" else "manual"
            d.execute("INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,sumber_input,dibuat,keyakinan,catatan) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (data["tanggal"], data["jenis"], data["nominal"], data["kategori"], data["deskripsi"], data["rekening_id"], sumber, now(), conf if pred in CATS else None, data["catatan"]))
            if pred in CATS and conf is not None:  # log hanya jika ada prediksi model
                d.execute("INSERT INTO log_klasifikasi(waktu,deskripsi,prediksi,keyakinan,kategori_final,sesuai,durasi_ms,responden,sumber_input,metode) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (now(), data["deskripsi"], pred, conf, data["kategori"], int(pred == data["kategori"]), request.form.get("durasi_ms", type=int), get_set("responden_id"), sumber, "aturan" if request.form.get("metode") == "aturan" else "model"))
            d.commit(); flash("Transaksi tersimpan.", "ok")
            return redirect(url_for("riwayat"))
    return render_template("tambah.html", rekening=accounts(), form=request.form)


@app.get("/riwayat")
def riwayat():
    q, kat, rek, page = request.args.get("q", "").strip(), request.args.get("kategori", ""), request.args.get("rekening", type=int), max(request.args.get("hal", 1, type=int), 1)
    bulan = request.args.get("bulan", "").strip()
    if bulan:
        mulai, akhir = rentang_bulan(bulan)
    w, a = ["1=1"], []
    if q: w.append("t.deskripsi LIKE ?"); a.append(f"%{q}%")
    if kat in CATS: w.append("t.kategori=?"); a.append(kat)
    if rek: w.append("t.rekening_id=?"); a.append(rek)
    if bulan: w.append("t.tanggal>=? AND t.tanggal<=?"); a.extend((mulai.isoformat(), akhir.isoformat()))
    d = db(); cond = " AND ".join(w)
    total = d.execute(f"SELECT COUNT(*) FROM transaksi t WHERE {cond}", a).fetchone()[0]
    rows = d.execute(f"SELECT t.*, r.nama rekening FROM transaksi t JOIN rekening r ON r.id=t.rekening_id WHERE {cond} ORDER BY t.tanggal DESC, t.id DESC LIMIT ? OFFSET ?", a + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
    hari_ini = date.today()
    return render_template(
        "riwayat.html", rows=rows, rekening=accounts(), q=q, kat=kat, rek=rek, bulan=bulan,
        page=page, total=total, pages=max(-(-total // PER_PAGE), 1),
        ekspor_dari=hari_ini.replace(day=1).isoformat(), ekspor_sampai=hari_ini.isoformat(),
    )


def rentang_bulan(bulan):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", bulan):
        abort(400, description="Bulan harus berformat YYYY-MM.")
    try:
        mulai = date.fromisoformat(bulan + "-01")
        akhir = date(mulai.year, mulai.month, calendar.monthrange(mulai.year, mulai.month)[1])
    except ValueError:
        abort(400, description="Bulan di luar rentang tanggal yang didukung.")
    return mulai, akhir


@app.get("/riwayat/ekspor")
def riwayat_ekspor():
    format_file = request.args.get("format", "csv")
    if format_file not in ("csv", "xlsx"):
        abort(400, description="Format ekspor harus CSV atau Excel.")

    dari, sampai = request.args.get("dari", "").strip(), request.args.get("sampai", "").strip()
    bulan = request.args.get("bulan", "").strip()
    if dari or sampai:
        if not dari or not sampai:
            abort(400, description="Tanggal awal dan akhir wajib diisi bersama.")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dari) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sampai):
            abort(400, description="Tanggal harus berformat YYYY-MM-DD.")
        try:
            mulai, akhir = date.fromisoformat(dari), date.fromisoformat(sampai)
        except ValueError:
            abort(400, description="Tanggal ekspor tidak valid.")
        if mulai > akhir:
            abort(400, description="Tanggal awal tidak boleh melewati tanggal akhir.")
        nama_periode = f"{dari}_sampai_{sampai}"
    else:
        bulan = bulan or date.today().strftime("%Y-%m")
        mulai, akhir = rentang_bulan(bulan)
        nama_periode = bulan

    d = db()
    transaksi = d.execute(
        "SELECT t.id,t.tanggal,t.jenis,t.nominal,t.kategori,t.deskripsi,r.nama rekening,t.sumber_input "
        "FROM transaksi t JOIN rekening r ON r.id=t.rekening_id "
        "WHERE t.tanggal>=? AND t.tanggal<=? ORDER BY t.tanggal,t.id",
        (mulai.isoformat(), akhir.isoformat()),
    ).fetchall()
    transfer = d.execute(
        "SELECT f.id,f.tanggal,f.nominal,f.catatan,d.nama dari_rekening,k.nama ke_rekening "
        "FROM transfer f JOIN rekening d ON d.id=f.dari_id JOIN rekening k ON k.id=f.ke_id "
        "WHERE f.tanggal>=? AND f.tanggal<=? ORDER BY f.tanggal,f.id",
        (mulai.isoformat(), akhir.isoformat()),
    ).fetchall()
    investasi = d.execute(
        "SELECT t.id,t.tanggal,t.tipe,t.unit,t.harga,t.biaya,t.sumber_input,a.jenis jenis_aset,a.kode,a.nama,a.satuan "
        "FROM trx_investasi t JOIN aset a ON a.id=t.aset_id "
        "WHERE t.tanggal>=? AND t.tanggal<=? ORDER BY t.tanggal,t.id",
        (mulai.isoformat(), akhir.isoformat()),
    ).fetchall()

    if format_file == "csv":
        kolom = [
            "ID", "Tanggal", "Jenis data", "Jenis transaksi", "Deskripsi", "Nominal (Rp)",
            "Kategori", "Rekening", "Rekening asal", "Rekening tujuan", "Jenis aset",
            "Kode aset", "Nama aset", "Jumlah unit", "Satuan", "Harga per unit (Rp)", "Biaya (Rp)", "Sumber",
        ]
        keluaran = io.StringIO(newline="")
        writer = csv.writer(keluaran)
        writer.writerow(kolom)

        def aman(nilai):
            return "'" + nilai if isinstance(nilai, str) and nilai.startswith(("=", "+", "-", "@", "\t", "\r")) else nilai

        for row in transaksi:
            writer.writerow(aman(v) for v in (
                row["id"], row["tanggal"], "Transaksi", row["jenis"], row["deskripsi"], row["nominal"],
                row["kategori"], row["rekening"], "", "", "", "", "", "", "", "", "", row["sumber_input"],
            ))
        for row in transfer:
            writer.writerow(aman(v) for v in (
                row["id"], row["tanggal"], "Transfer", "Transfer", row["catatan"] or "Transfer antar rekening",
                row["nominal"], "", "", row["dari_rekening"], row["ke_rekening"], "", "", "", "", "", "", "", "",
            ))
        for row in investasi:
            writer.writerow(aman(v) for v in (
                row["id"], row["tanggal"], "Investasi", row["tipe"], f'{row["nama"]} ({row["kode"]})', "",
                "", "", "", "", row["jenis_aset"], row["kode"], row["nama"], row["unit"], row["satuan"],
                row["harga"], row["biaya"], row["sumber_input"],
            ))
        return Response(
            "\ufeff" + keluaran.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="keuanganku_{nama_periode}.csv"'},
        )

    from openpyxl import Workbook
    from openpyxl.styles import Font

    buku = Workbook()
    lembar = {
        "Transaksi": (
            ["ID", "Tanggal", "Jenis", "Nominal (Rp)", "Kategori", "Deskripsi", "Rekening", "Sumber"],
            [[r["id"], r["tanggal"], r["jenis"], r["nominal"], r["kategori"], r["deskripsi"], r["rekening"], r["sumber_input"]] for r in transaksi],
        ),
        "Transfer": (
            ["ID", "Tanggal", "Nominal (Rp)", "Rekening asal", "Rekening tujuan", "Catatan"],
            [[r["id"], r["tanggal"], r["nominal"], r["dari_rekening"], r["ke_rekening"], r["catatan"]] for r in transfer],
        ),
        "Investasi": (
            ["ID", "Tanggal", "Jenis transaksi", "Jenis aset", "Kode", "Nama", "Jumlah unit", "Satuan", "Harga per unit (Rp)", "Biaya (Rp)", "Sumber"],
            [[r["id"], r["tanggal"], r["tipe"], r["jenis_aset"], r["kode"], r["nama"], r["unit"], r["satuan"], r["harga"], r["biaya"], r["sumber_input"]] for r in investasi],
        ),
    }
    buku.remove(buku.active)
    for nama, (header, rows) in lembar.items():
        sheet = buku.create_sheet(nama)
        sheet.append(header)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append([("'" + v) if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v for v in row])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            lebar = min(max(len(str(cell.value or "")) for cell in column) + 2, 45)
            sheet.column_dimensions[column[0].column_letter].width = lebar

    keluaran = io.BytesIO()
    buku.save(keluaran)
    return Response(
        keluaran.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="keuanganku_{nama_periode}.xlsx"'},
    )


@app.route("/transaksi/<int:tid>/edit", methods=["GET", "POST"])
def edit(tid):
    d = db(); t = d.execute("SELECT * FROM transaksi WHERE id=?", (tid,)).fetchone() or abort(404)
    terkait_piutang = d.execute(
        "SELECT 1 FROM piutang WHERE transaksi_keluar_id=? "
        "UNION ALL SELECT 1 FROM pembayaran_piutang WHERE transaksi_bayar_id=? OR transaksi_bunga_id=? LIMIT 1",
        (tid, tid, tid),
    ).fetchone()
    if terkait_piutang:
        flash("Transaksi piutang dikelola dari menu Piutang agar saldo tetap sinkron.", "error")
        return redirect(url_for("piutang"))
    if request.method == "POST":
        data, err = baca_form(request.form)
        if err: flash(err, "error")
        else:
            d.execute("UPDATE transaksi SET tanggal=?,jenis=?,nominal=?,kategori=?,deskripsi=?,rekening_id=?,catatan=? WHERE id=?",
                      (data["tanggal"], data["jenis"], data["nominal"], data["kategori"], data["deskripsi"], data["rekening_id"], data["catatan"], tid))
            d.commit(); flash("Perubahan tersimpan.", "ok"); return redirect(url_for("riwayat"))
    return render_template("edit.html", t=t, rekening=accounts())


@app.post("/transaksi/<int:tid>/tandai-dicek")
def tandai_dicek(tid):
    d = db()
    if not d.execute("SELECT 1 FROM transaksi WHERE id=?", (tid,)).fetchone():
        abort(404)
    d.execute(
        "UPDATE transaksi SET sudah_dicek=1 WHERE id=? AND keyakinan<?",
        (tid, CONF_MIN),
    )
    d.commit()
    filter_riwayat = {
        k: request.args[k]
        for k in ("q", "bulan", "kategori", "rekening", "hal")
        if request.args.get(k)
    }
    return redirect(url_for("riwayat", **filter_riwayat))


@app.post("/transaksi/<int:tid>/hapus")
def hapus(tid):
    d = db()
    row = d.execute("SELECT * FROM transaksi WHERE id=?", (tid,)).fetchone() or abort(404)
    terkait_piutang = d.execute(
        "SELECT 1 FROM piutang WHERE transaksi_keluar_id=? "
        "UNION ALL SELECT 1 FROM pembayaran_piutang WHERE transaksi_bayar_id=? OR transaksi_bunga_id=? LIMIT 1",
        (tid, tid, tid),
    ).fetchone()
    if terkait_piutang:
        flash("Transaksi piutang dikelola dari menu Piutang agar saldo tetap sinkron.", "error")
        return redirect(url_for("piutang"))
    save_undo(d, "Transaksi", {"transaksi": [dict(row)]})
    d.execute("DELETE FROM transaksi WHERE id=?", (tid,)); d.commit()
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
    row = d.execute("SELECT * FROM rekening WHERE id=?", (rid,)).fetchone() or abort(404)
    n = d.execute(
        "SELECT (SELECT COUNT(*) FROM transaksi WHERE rekening_id=?)"
        "+(SELECT COUNT(*) FROM transfer WHERE dari_id=? OR ke_id=?)"
        "+(SELECT COUNT(*) FROM piutang WHERE rekening_id=?)"
        "+(SELECT COUNT(*) FROM pembayaran_piutang WHERE rekening_id=?)",
        (rid, rid, rid, rid, rid),
    ).fetchone()[0]
    if d.execute("SELECT COUNT(*) FROM rekening").fetchone()[0] <= 1: flash("Minimal harus ada satu rekening.", "error")
    elif n: flash(f"Rekening memiliki {n} data terkait (transaksi, transfer, atau piutang). Kelola data terkait terlebih dahulu.", "error"); return redirect(url_for("rekening_detail", rid=rid))
    else:
        save_undo(d, "Rekening", {"rekening": [dict(row)]})
        d.execute("DELETE FROM rekening WHERE id=?", (rid,)); d.commit(); flash("Rekening dihapus.", "ok")
    return redirect(url_for("rekening"))




# ---------------- Piutang ----------------
@app.route("/piutang", methods=["GET", "POST"])
def piutang():
    d = db()
    if request.method == "POST":
        aksi = request.form.get("aksi")
        if aksi == "pinjamkan":
            peminjam = (request.form.get("peminjam") or "").strip()[:60]
            nominal = rupiah_int(request.form.get("nominal"))
            tanggal = valid_date(request.form.get("tanggal")) or date.today().isoformat()
            jatuh_tempo = valid_date(request.form.get("jatuh_tempo"))
            rekening_id = request.form.get("rekening_id", type=int)
            catatan = (request.form.get("catatan") or "").strip()[:200]
            if not peminjam or nominal <= 0 or not d.execute("SELECT 1 FROM rekening WHERE id=?", (rekening_id,)).fetchone():
                flash("Nama peminjam, nominal, dan rekening wajib diisi dengan benar.", "error")
            elif jatuh_tempo and jatuh_tempo < tanggal:
                flash("Jatuh tempo tidak boleh sebelum tanggal pinjaman.", "error")
            else:
                trx_id = d.execute(
                    "INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,sumber_input,dibuat) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (tanggal, "pengeluaran", nominal, "Piutang", f"Pinjamkan kepada {peminjam}", rekening_id, "piutang", now()),
                ).lastrowid
                d.execute(
                    "INSERT INTO piutang(peminjam,nominal,tanggal,jatuh_tempo,rekening_id,catatan,transaksi_keluar_id,dibuat) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (peminjam, nominal, tanggal, jatuh_tempo, rekening_id, catatan, trx_id, now()),
                )
                d.commit()
                flash("Pinjaman dicatat. Kas berkurang dan piutang bertambah.", "ok")
        elif aksi == "bayar":
            piutang_id = request.form.get("piutang_id", type=int)
            nominal = rupiah_int(request.form.get("nominal"))
            bunga = rupiah_int(request.form.get("bunga"))
            tanggal = valid_date(request.form.get("tanggal")) or date.today().isoformat()
            rekening_id = request.form.get("rekening_id", type=int)
            row = d.execute("SELECT * FROM piutang WHERE id=?", (piutang_id,)).fetchone()
            if not row:
                flash("Data piutang tidak ditemukan.", "error")
            elif nominal <= 0 or not d.execute("SELECT 1 FROM rekening WHERE id=?", (rekening_id,)).fetchone():
                flash("Nominal dan rekening wajib diisi dengan benar.", "error")
            else:
                dibayar = d.execute(
                    "SELECT COALESCE(SUM(nominal),0) FROM pembayaran_piutang WHERE piutang_id=?",
                    (piutang_id,),
                ).fetchone()[0]
                sisa = row["nominal"] - dibayar
                if nominal > sisa:
                    flash(f"Nominal pelunasan melebihi sisa piutang sebesar Rp {sisa:,}.".replace(",", "."), "error")
                else:
                    bayar_id = d.execute(
                        "INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,sumber_input,dibuat) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (tanggal, "pemasukan", nominal, "Pelunasan Piutang", f"Pelunasan piutang dari {row['peminjam']}", rekening_id, "piutang", now()),
                    ).lastrowid
                    bunga_id = None
                    if bunga > 0:
                        bunga_id = d.execute(
                            "INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,sumber_input,dibuat) "
                            "VALUES(?,?,?,?,?,?,?,?)",
                            (tanggal, "pemasukan", bunga, "Pemasukan", f"Bunga piutang dari {row['peminjam']}", rekening_id, "piutang", now()),
                        ).lastrowid
                    d.execute(
                        "INSERT INTO pembayaran_piutang(piutang_id,tanggal,nominal,bunga,rekening_id,"
                        "transaksi_bayar_id,transaksi_bunga_id,dibuat) VALUES(?,?,?,?,?,?,?,?)",
                        (piutang_id, tanggal, nominal, bunga, rekening_id, bayar_id, bunga_id, now()),
                    )
                    d.commit()
                    flash("Pembayaran piutang dicatat. Kas bertambah sesuai nominal dan bunga.", "ok")
        return redirect(url_for("piutang"))

    rows = d.execute("SELECT * FROM piutang ORDER BY CASE WHEN jatuh_tempo IS NULL THEN 1 ELSE 0 END, jatuh_tempo, id DESC").fetchall()
    data = []
    for row in rows:
        dibayar = d.execute(
            "SELECT COALESCE(SUM(nominal),0) FROM pembayaran_piutang WHERE piutang_id=?",
            (row["id"],),
        ).fetchone()[0]
        sisa = row["nominal"] - dibayar
        pembayaran = d.execute(
            "SELECT * FROM pembayaran_piutang WHERE piutang_id=? ORDER BY tanggal DESC, id DESC",
            (row["id"],),
        ).fetchall()
        data.append(dict(row=row, dibayar=dibayar, sisa=sisa, lunas=sisa == 0, pembayaran=pembayaran))
    total_sisa = sum(item["sisa"] for item in data)
    return render_template("piutang.html", piutang=data, total_sisa=total_sisa, rekening=accounts())


@app.post("/piutang/<int:pid>/hapus")
def piutang_hapus(pid):
    d = db()
    row = d.execute("SELECT * FROM piutang WHERE id=?", (pid,)).fetchone() or abort(404)
    pembayaran = snapshot_rows(d, "pembayaran_piutang", "piutang_id=?", (pid,))
    trx_ids = set()
    if row["transaksi_keluar_id"]:
        trx_ids.add(row["transaksi_keluar_id"])
    for bayar in pembayaran:
        if bayar["transaksi_bayar_id"]:
            trx_ids.add(bayar["transaksi_bayar_id"])
        if bayar["transaksi_bunga_id"]:
            trx_ids.add(bayar["transaksi_bunga_id"])
    payload = {
        "piutang": [dict(row)],
        "pembayaran_piutang": pembayaran,
    }
    if trx_ids:
        ids = tuple(trx_ids)
        payload["transaksi"] = snapshot_rows(
            d, "transaksi", f"id IN ({','.join('?' for _ in ids)})", ids,
        )
    save_undo(d, "Data piutang dan pembayaran", payload)
    d.execute("DELETE FROM piutang WHERE id=?", (pid,))
    if trx_ids:
        d.executemany("DELETE FROM transaksi WHERE id=?", [(trx_id,) for trx_id in trx_ids])
    d.commit()
    flash("Data piutang dan semua pembayaran terkait dihapus.", "ok")
    return redirect(url_for("piutang"))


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
    d = db()
    row = d.execute("SELECT * FROM trx_investasi WHERE id=?", (tid,)).fetchone() or abort(404)
    save_undo(d, "Transaksi investasi", {"trx_investasi": [dict(row)]})
    d.execute("DELETE FROM trx_investasi WHERE id=?", (tid,)); d.commit(); flash("Transaksi investasi dihapus.", "ok")
    return redirect(url_for("investasi_detail", aid=row["aset_id"]))


@app.post("/investasi/<int:aid>/hapus")
def investasi_aset_hapus(aid):
    d = db()
    row = d.execute("SELECT * FROM aset WHERE id=?", (aid,)).fetchone() or abort(404)
    if d.execute("SELECT COUNT(*) FROM trx_investasi WHERE aset_id=?", (aid,)).fetchone()[0]: flash("Aset masih punya transaksi. Hapus transaksinya dulu.", "error"); return redirect(url_for("investasi_detail", aid=aid))
    payload = {"aset": [dict(row)], "harga_aset": snapshot_rows(d, "harga_aset", "aset_id=?", (aid,))}
    save_undo(d, "Aset investasi", payload)
    d.execute("DELETE FROM aset WHERE id=?", (aid,)); d.commit(); flash("Aset dihapus.", "ok"); return redirect(url_for("investasi"))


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
    rincian = h.get("transaksi") or []
    if h.get("total") is not None and rincian and all(t["jenis"] == "pengeluaran" for t in rincian):
        h["total_rincian"] = sum(t["nominal"] for t in rincian)
        h["rincian_total_tidak_cocok"] = h["total_rincian"] != h["total"]
    rekening = accounts()
    rekening_otomatis = cari_rekening_struk(h["baris"], rekening)
    kat = conf = None; top = []
    if h["deskripsi"]: kat, conf, top = predict(h["deskripsi"])
    aturan = h.get("kategori_aturan")
    if aturan:  # merchant dikenali dari daftar: kategori dari aturan, keyakinan yang ditampilkan tetap peluang model untuk kategori itu
        peluang = dict(zip(MODEL.classes_, MODEL.predict_proba([h["deskripsi"]])[0])) if h["deskripsi"] else {}
        kat, conf = aturan, float(peluang.get(aturan, 0.0)); top = [(aturan, conf)] + [t for t in top if t[0] != aturan]
    buf = io.BytesIO(); im = h["gambar"].copy(); im.thumbnail((520, 520)); im.save(buf, "JPEG", quality=70)
    foto = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    for transaksi in h["transaksi"]:
        prediksi, _, _ = predict(transaksi["deskripsi"])
        transaksi["kategori"] = aturan or (prediksi if prediksi != "Pemasukan" else "Lainnya")
        if transaksi["jenis"] == "pemasukan":
            transaksi["kategori"] = "Pemasukan"
    return render_template("scan_hasil.html", h=h, kat=kat, conf=conf, top=top, rendah=(not aturan and (conf is None or conf < CONF_MIN)), aturan=bool(aturan), foto=foto, rekening=rekening, rekening_otomatis=rekening_otomatis, tanggal=h["tanggal"] or date.today().isoformat())


@app.post("/scan/simpan")
def scan_simpan():
    fields = {
        "deskripsi": request.form.getlist("baris_deskripsi"),
        "nominal": request.form.getlist("baris_nominal"),
        "tanggal": request.form.getlist("baris_tanggal"),
        "jenis": request.form.getlist("baris_jenis"),
        "kategori": request.form.getlist("baris_kategori"),
        "rekening_id": request.form.getlist("baris_rekening"),
    }
    count = len(fields["deskripsi"])
    if not count or count > 100 or any(len(values) != count for values in fields.values()):
        flash("Daftar transaksi scan tidak valid. Silakan scan ulang.", "error")
        return redirect(url_for("scan"))

    active = set(request.form.getlist("baris_aktif"))
    validated = []
    catatan = (request.form.get("catatan") or "").strip()[:500]
    for i in range(count):
        if str(i) not in active:
            continue
        form = MultiDict({key: values[i] for key, values in fields.items()})
        form.add("catatan", catatan)
        data, err = baca_form(form)
        if err:
            flash(f"Baris {i + 1}: {err}", "error")
            return redirect(url_for("scan"))
        validated.append(data)
    if not validated:
        flash("Pilih setidaknya satu transaksi untuk disimpan.", "error")
        return redirect(url_for("scan"))

    gabungkan = request.form.get("gabungkan") == "1"
    transaksi_simpan = validated
    if gabungkan and len(validated) > 1:
        acuan = validated[0]
        if any(
            item[kunci] != acuan[kunci]
            for item in validated[1:]
            for kunci in ("tanggal", "jenis", "kategori", "rekening_id")
        ):
            flash("Untuk menggabungkan, tanggal, jenis, kategori, dan rekening baris terpilih harus sama.", "error")
            return redirect(url_for("scan"))
        deskripsi = " + ".join(dict.fromkeys(item["deskripsi"] for item in validated))
        transaksi_simpan = [dict(acuan, deskripsi=deskripsi[:200], nominal=sum(item["nominal"] for item in validated))]

    d = db()
    with d:
        for data in transaksi_simpan:
            pred, conf, _ = predict(data["deskripsi"])
            d.execute(
                "INSERT INTO transaksi(tanggal,jenis,nominal,kategori,deskripsi,rekening_id,sumber_input,dibuat,keyakinan,catatan) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (data["tanggal"], data["jenis"], data["nominal"], data["kategori"], data["deskripsi"], data["rekening_id"], "scan", now(), conf, data["catatan"]),
            )
            d.execute(
                "INSERT INTO log_klasifikasi(waktu,deskripsi,prediksi,keyakinan,kategori_final,sesuai,durasi_ms,responden,sumber_input,metode) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (now(), data["deskripsi"], pred, conf, data["kategori"], int(pred == data["kategori"]), None, get_set("responden_id"), "scan", "model"),
            )
    flash(f"{len(transaksi_simpan)} transaksi hasil scan berhasil disimpan.", "ok")
    return redirect(url_for("riwayat"))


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


def valid_month(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value + "-01").strftime("%Y-%m")
    except ValueError:
        return None


def status_anggaran(bulan=None):
    bulan = valid_month(bulan) or bulan_ini()
    rows = db().execute(
        "SELECT a.kategori, a.batas, a.catatan, "
        "COALESCE((SELECT SUM(nominal) FROM transaksi t "
        "WHERE t.jenis='pengeluaran' AND t.kategori=a.kategori AND substr(t.tanggal,1,7)=?),0) AS terpakai "
        "FROM anggaran a WHERE a.bulan=? ORDER BY a.kategori",
        (bulan, bulan),
    ).fetchall()
    out = []
    for r in rows:
        p = round(r["terpakai"] * 100 / r["batas"])
        out.append(dict(kategori=r["kategori"], batas=r["batas"], catatan=r["catatan"], terpakai=r["terpakai"], persen=p, status="terlampaui" if p > 100 else "mendekati" if p >= 80 else "aman"))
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
    n = db().execute("SELECT COUNT(*) FROM transaksi WHERE keyakinan<? AND sudah_dicek=0", (CONF_MIN,)).fetchone()[0]
    if n: out.append(("am", f"{n} transaksi berkeyakinan rendah", "Periksa kategorinya di Riwayat.", "riwayat"))
    return out


@app.context_processor
def inject_notif():
    try: return {"notif_count": len(notifikasi_items())}
    except sqlite3.Error: return {"notif_count": 0}


@app.context_processor
def inject_undo():
    return {"undo_action": pending_undo()}


@app.post("/undo")
def undo():
    d = db()
    row = d.execute("SELECT * FROM undo_action WHERE id=1").fetchone()
    if not row:
        flash("Tidak ada penghapusan yang bisa dibatalkan.", "error")
    elif datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        d.execute("DELETE FROM undo_action WHERE id=1")
        d.commit()
        flash("Waktu untuk membatalkan penghapusan sudah habis.", "error")
    else:
        payload = json.loads(row["payload"])
        try:
            with d:
                if row["reset_data"]:
                    clear_application_data(d)
                restore_rows(d, payload)
                d.execute("DELETE FROM undo_action WHERE id=1")
        except sqlite3.IntegrityError:
            d.execute("DELETE FROM undo_action WHERE id=1")
            d.commit()
            flash("Undo gagal karena data terkait sudah berubah. Data yang ada tetap aman.", "error")
        else:
            flash(f"{row['label']} berhasil dipulihkan.", "ok")

    target = request.form.get("next", "")
    parsed = urlsplit(target)
    if not target.startswith("/") or target.startswith("//") or "\\" in target or parsed.scheme or parsed.netloc:
        target = url_for("dashboard")
    return redirect(target)


@app.route("/anggaran", methods=["GET", "POST"])
def anggaran():
    period_data = request.form if request.method == "POST" else request.args
    requested_bulan = period_data.get("bulan")
    bulan = valid_month(requested_bulan) or bulan_ini()
    if request.method == "POST":
        kat, batas = request.form.get("kategori"), rupiah_int(request.form.get("batas"))
        aksi = request.form.get("aksi")
        if requested_bulan is not None and not valid_month(requested_bulan):
            flash("Pilih bulan dan tahun anggaran yang valid.", "error")
        elif kat not in CATS or kat == "Pemasukan": flash("Pilih kategori pengeluaran.", "error")
        else:
            d = db()
            if aksi == "hapus" or batas <= 0:
                row = d.execute("SELECT * FROM anggaran WHERE bulan=? AND kategori=?", (bulan, kat)).fetchone()
                if row:
                    save_undo(d, "Anggaran", {"anggaran": [dict(row)]})
                    d.execute("DELETE FROM anggaran WHERE bulan=? AND kategori=?", (bulan, kat))
                    flash("Anggaran dihapus.", "ok")
                else:
                    flash("Anggaran tidak ditemukan.", "error")
            else:
                catatan = (request.form.get("catatan") or "").strip()[:500] or None
                d.execute(
                    "INSERT INTO anggaran(bulan,kategori,batas,catatan) VALUES(?,?,?,?) "
                    "ON CONFLICT(bulan,kategori) DO UPDATE SET batas=excluded.batas,catatan=excluded.catatan",
                    (bulan, kat, batas, catatan),
                )
                flash("Anggaran disimpan.", "ok")
            d.commit()
            return redirect(url_for("anggaran", bulan=bulan))
    st = status_anggaran(bulan)
    return render_template("anggaran.html", st=st, total_batas=sum(a["batas"] for a in st), total_pakai=sum(a["terpakai"] for a in st), bulan=bulan)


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
    payload = {table: snapshot_rows(d, table) for table in UNDO_TABLES}
    with d:
        save_undo(d, "Semua data", payload, reset_data=True)
        clear_application_data(d)
        d.execute("INSERT INTO rekening(nama,jenis,saldo_awal,utama,dibuat) VALUES('Tunai','Tunai',0,1,?)", (now(),))
    flash("Semua data dikosongkan. Aplikasi siap untuk responden berikutnya.", "ok"); return redirect(url_for("pengaturan"))


@app.get("/pengaturan/backup")
def backup():
    from flask import send_file
    db().commit(); return send_file(app.config["DB_PATH"], as_attachment=True, download_name="keuangan-backup.db")


@app.post("/pengaturan/backup/pulihkan")
def backup_restore():
    request.max_content_length = 50 * 1024 * 1024
    upload = request.files.get("backup_file")
    if not upload or not upload.filename:
        flash("Pilih file backup Keuanganku terlebih dahulu.", "error")
        return redirect(url_for("pengaturan"))

    required_columns = {
        "rekening": {"id", "nama", "jenis", "saldo_awal", "utama", "dibuat"},
        "transaksi": {"id", "tanggal", "jenis", "nominal", "kategori", "deskripsi", "rekening_id", "sumber_input", "dibuat"},
        "transfer": {"id", "tanggal", "dari_id", "ke_id", "nominal", "catatan", "dibuat"},
        "log_klasifikasi": {"id", "waktu", "deskripsi", "prediksi", "keyakinan", "kategori_final", "sesuai", "durasi_ms", "sumber_input", "responden", "metode"},
        "anggaran": {"kategori", "batas"},
        "target_tabungan": {"id", "nama", "target", "tenggat", "dibuat"},
        "kontribusi": {"id", "target_id", "tanggal", "jumlah"},
        "pengaturan": {"kunci", "nilai"},
        "aset": {"id", "jenis", "kode", "nama", "satuan"},
        "trx_investasi": {"id", "aset_id", "tipe", "tanggal", "unit", "harga", "biaya", "sumber_input", "dibuat"},
        "harga_aset": {"aset_id", "harga", "waktu", "sumber", "status", "galat"},
        "piutang": {"id", "peminjam", "nominal", "tanggal", "jatuh_tempo", "rekening_id", "catatan", "transaksi_keluar_id", "dibuat"},
        "pembayaran_piutang": {"id", "piutang_id", "tanggal", "nominal", "bunga", "rekening_id", "transaksi_bayar_id", "transaksi_bunga_id", "dibuat"},
    }

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            backup_path = Path(temp_dir) / "backup.db"
            upload.save(backup_path)
            with closing(sqlite3.connect(backup_path)) as source:
                integrity = source.execute("PRAGMA integrity_check").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise ValueError("integrity check failed")
                for table, expected_columns in required_columns.items():
                    columns = {row[1] for row in source.execute(f'PRAGMA table_info("{table}")')}
                    if not expected_columns.issubset(columns):
                        raise ValueError("missing expected database tables or columns")
                if source.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("foreign key check failed")
                if source.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view') LIMIT 1").fetchone():
                    raise ValueError("unexpected database objects")
                source.backup(db())
                db().commit()
            init_db()
    except (OSError, sqlite3.Error, ValueError):
        flash("File backup tidak valid atau tidak kompatibel. Data saat ini tidak diubah.", "error")
    else:
        flash("Backup berhasil dipulihkan. Data sebelumnya telah diganti.", "ok")
    return redirect(url_for("pengaturan"))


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
