"""Scan struk: OCR + penguraian merchant, tanggal, total. Foto tidak disimpan di server."""
import io
import re
from difflib import SequenceMatcher
from datetime import date, timedelta

import numpy as np
from PIL import Image, ImageFilter, ImageOps

import kategori_merchant

MAX_BYTES = 5 * 1024 * 1024
BULAN = {"jan": 1, "januari": 1, "feb": 2, "februari": 2, "mar": 3, "maret": 3, "apr": 4, "april": 4, "mei": 5, "may": 5,
         "jun": 6, "juni": 6, "jul": 7, "juli": 7, "agu": 8, "agt": 8, "agustus": 8, "aug": 8, "sep": 9, "sept": 9,
         "september": 9, "okt": 10, "oktober": 10, "oct": 10, "nov": 11, "november": 11, "des": 12, "desember": 12, "dec": 12}
SKIP_TOTAL = re.compile(r"sub\s*total|kembali|kembalian|tunai|cash|ppn|pajak|diskon|hemat|potongan|qty|item", re.I)
TIER_W = [(r"grand\s*total", 3), (r"total\s*(?:bayar|belanja|tagihan|harga|pembayaran)", 3), (r"\btotal\b", 3), (r"\bamount\b|\bsale\b", 2.5),
          (r"net\s*total|netto", 2), (r"jumlah(?:\s*bayar)?|tagihan|nominal|\bharga\b", 1.5)]
NON_MERCHANT = re.compile(r"\bjl\b|jalan|telp|tel\.|npwp|www|\.com|kasir|struk|nota|\bno\b|tgl|date|tanggal|terima kasih|alamat", re.I)
RINGKASAN_BARIS = re.compile(
    r"^\s*(?:grand\s*total|sub\s*total|total\b|saldo(?:\s+(?:awal|akhir))?\b|"
    r"kategori\b|ringkasan\b|rincian\s+(?:pengeluaran|pemasukan)\b|"
    r"tunai\b|cash\b|kembalian\b|change\b|pajak\b|ppn\b|diskon\b|hemat\b|potongan\b)",
    re.I,
)
RINGKASAN_BARIS_LAIN = re.compile(r"^\s*(?:pengeluaran|pemasukan)\s+lain", re.I)
METADATA_STRUK = re.compile(
    r"^\s*(?:id\b|id\s+trx\b|id\s+pelanggan\b|no\.?\s*(?:trx|transaksi|pelanggan|meter)\b|"
    r"kwh\b|nama\b|trf\s*daya\b|daya\b|kode\s+token\b|token\s+number\b)",
    re.I,
)
UANG_RE = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d{4,9})(?!\d)")
BARIS_TANGGAL = re.compile(r"^\W*(tgl|tanggal|date|time|waktu|jam)\b|\b\d{1,2}\s*[A-Za-z0]{3,9}\.?\s*(19|20)\d{2}\b|\b\d{1,2}:\d{2}\b", re.I)
DATE_RE = re.compile(r"\d{1,2}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{2,4}|\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2}")

_engine = None



def _get_engine():
    global _engine
    if _engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _engine = ("rapidocr", RapidOCR())
            print("[OCR] RapidOCR berhasil dimuat", flush=True)
        except Exception as e:
            print(f"[OCR] RapidOCR gagal: {type(e).__name__}: {e}", flush=True)
            try:
                import pytesseract
                pytesseract.get_tesseract_version()
                _engine = ("tesseract", None)
                print("[OCR] Tesseract berhasil dimuat", flush=True)
            except Exception as e2:
                print(f"[OCR] Tesseract gagal: {type(e2).__name__}: {e2}", flush=True)
                _engine = (None, None)
    return _engine


def tersedia():
    return _get_engine()[0]


def buka_gambar(data: bytes):
    """Validasi dan buka gambar. Melempar ValueError dengan pesan yang aman ditampilkan."""
    if not data: raise ValueError("Pilih foto struk dulu.")
    if len(data) > MAX_BYTES: raise ValueError("Ukuran foto maksimal 5 MB.")
    try:
        im = Image.open(io.BytesIO(data)); fmt = im.format; im.verify()
        im = Image.open(io.BytesIO(data))
    except Exception:
        raise ValueError("File bukan gambar yang valid. Gunakan JPG, PNG, atau WEBP.")
    if fmt not in ("JPEG", "PNG", "WEBP"): raise ValueError("Format gambar harus JPG, PNG, atau WEBP.")
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((1600, 1600))
    return im


def _group_rows(items):
    """items: [(cx, cy, tinggi, teks)] -> baris teks berurutan atas ke bawah, kiri ke kanan."""
    items = sorted(items, key=lambda t: t[1]); rows = []
    for it in items:
        if rows and abs(it[1] - rows[-1][-1][1]) <= 0.6 * max(it[2], rows[-1][-1][2]): rows[-1].append(it)
        else: rows.append([it])
    return [" ".join(t[3] for t in sorted(r, key=lambda t: t[0])).strip() for r in rows]


def ocr_lines(im):
    name, eng = _get_engine()
    if name == "rapidocr":
        res, _ = eng(np.array(im))
        items = []
        for box, teks, _s in (res or []):
            xs = [p[0] for p in box]; ys = [p[1] for p in box]
            items.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(ys) - min(ys), str(teks)))
        return [l for l in _group_rows(items) if l]
    if name == "tesseract":
        import pytesseract
        try: txt = pytesseract.image_to_string(im, lang="ind+eng")
        except Exception: txt = pytesseract.image_to_string(im)
        return [l.strip() for l in txt.splitlines() if l.strip()]
    raise RuntimeError("OCR belum terpasang")


# ---------------- Penguraian teks ----------------
def parse_tanggal(lines):
    hari_ini = date.today(); batas = hari_ini + timedelta(days=1)
    def ok(y, m, d):
        if y < 100: y += 2000
        try: v = date(y, m, d)
        except ValueError: return None
        return v.isoformat() if date(2000, 1, 1) <= v <= batas else None
    for l in lines:
        m = re.search(r"\b(20\d{2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})\b", l)
        if m and (r := ok(int(m[1]), int(m[2]), int(m[3]))): return r
        m = re.search(r"\b(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{2,4})\b", l)
        if m and (r := ok(int(m[3]), int(m[2]), int(m[1]))): return r
        m = re.search(r"(?<!\d)(\d{1,2})\s*([A-Za-z0]{3,9})\.?,?\s*(\d{4}|\d{2})(?!\d)", l)
        if m:
            t = m[2].lower().replace("0", "o"); bln = BULAN.get(t) or BULAN.get(t[:3])
            if bln and (r := ok(int(m[3]), bln, int(m[1]))): return r
    return None


def angka_di_baris(line, longgar=False):
    """Daftar nominal rupiah dalam satu baris. longgar=True menerima angka polos 4-9 digit (baris berkata kunci)."""
    out = []
    if BARIS_TANGGAL.search(line) and not re.search(r"rp|amount|total|sale|jumlah", line, re.I): return out
    sisa = DATE_RE.sub(" ", line)
    for t in re.findall(r"\d[\d.,]*\d|\d", sisa):
        m = re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+)(?:[.,]\d{1,2})?", t)
        if m: out.append(int(re.sub(r"\D", "", m.group(1)))); continue
        if (longgar or re.search(r"rp", line, re.I)) and t.isdigit() and 3 <= len(t) <= 9: out.append(int(t))
    return out


def perbaiki_angka(line):
    """Perbaiki salah baca OCR pada nominal bertanda Rp (mis. 'Bp5e.e0e' -> 'Rp50.000'). Hanya dipakai jika hasilnya berpola uang."""
    peta = {"O": "0", "o": "0", "e": "0", "S": "5", "s": "5", "I": "1", "l": "1", "B": "8"}
    def ganti(m):
        asli = m.group(2)
        if not re.search(r"\d", asli): return m.group(0)
        fix = "".join(peta.get(c, c) for c in asli)
        return "Rp " + fix if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+|\d{4,9}", fix) else m.group(0)
    return re.sub(r"(?<![A-Za-z])([RrBb8][Pp]\.?\s*)([0-9OoeSsIlB][0-9OoeSsIlB.,]{2,})", ganti, line)


def kandidat_total(lines):
    """{nominal: skor}. Kata kunci (total, amount, sale, jumlah) berbobot tinggi; baris ber-Rp berbobot kecil; angka terbesar hanya cadangan."""
    lines = [perbaiki_angka(l) for l in lines]; skor = {}
    def tambah(a, w): skor[a] = skor.get(a, 0) + w
    for w, pola in [(w, p) for p, w in TIER_W]:
        for i, l in enumerate(lines):
            if not re.search(pola, l, re.I) or SKIP_TOTAL.search(l): continue
            a = angka_di_baris(l, True) or (angka_di_baris(lines[i + 1], True) if i + 1 < len(lines) and not SKIP_TOTAL.search(lines[i + 1]) and not BARIS_TANGGAL.search(lines[i + 1]) else [])
            if a: tambah(max(a), w)
    for l in lines:
        if re.search(r"rp|idr", l, re.I) and not SKIP_TOTAL.search(l):
            for a in angka_di_baris(l): tambah(a, 0.7)
    if not skor:
        semua = [a for l in lines if not SKIP_TOTAL.search(l) for a in angka_di_baris(l)]
        if semua: tambah(max(semua), 0.5)
    return skor


def parse_total(lines):
    k = kandidat_total(lines)
    if not k: return None, None
    a = max(k, key=k.get)
    return a, ("kata kunci" if k[a] >= 1.5 else "terbesar")


def parse_merchant(lines):
    for l in lines[:6]:
        huruf = sum(c.isalpha() for c in l)
        if huruf >= 3 and huruf / max(len(l), 1) > 0.5 and len(l) <= 40 and not NON_MERCHANT.search(l) and not DATE_RE.search(l):
            return re.sub(r"\s+", " ", l).strip(" .-*#")
    return ""


def parse_item(lines, merchant):
    out = []
    for l in lines:
        if l.startswith(merchant) or NON_MERCHANT.search(l) or SKIP_TOTAL.search(l) or re.search(r"total|jumlah|tagihan|bayar", l, re.I): continue
        nama = re.sub(r"[^A-Za-z\s]", " ", l); nama = re.sub(r"\s+", " ", nama).strip()
        if len(nama) >= 4 and nama.count(" ") <= 5: out.append(nama.lower())
        if len(out) == 6: break
    return out


def parse_transaksi(lines):
    """Ambil rincian bernominal; abaikan ID dan data teknis yang bukan transaksi."""
    hasil = []
    jenis = "pengeluaran"
    ringkasan = False
    judul_pembelian = ""
    for baris in lines:
        match = re.search(r"\bpembelian\s+(.+)", baris, re.I)
        if match:
            judul_pembelian = match.group(1).strip(" :-")
            break
    if judul_pembelian:
        judul_pembelian = judul_pembelian.title()
        judul_pembelian = re.sub(r"\bPln\b", "PLN", judul_pembelian)

    for baris in lines:
        teks = perbaiki_angka(baris).strip()
        label = re.sub(r"^\s*(?:\d+[.)\-]\s*|\d+\s+)+", "", teks)
        if re.search(r"\bkateg\w*\s+(?:pengeluaran|pemasukan|nominal)\b", label, re.I):
            ringkasan = True
            continue
        if re.search(r"\brincian\s+pemasukan\b", label, re.I):
            jenis, ringkasan = "pemasukan", False
            continue
        if re.search(r"\brincian\s+pengeluaran\b", label, re.I):
            jenis, ringkasan = "pengeluaran", False
            continue
        if re.search(r"^\s*(?:pemasukan|income)\s*:?\s*$", label, re.I):
            jenis, ringkasan = "pemasukan", False
            continue
        if re.search(r"^\s*(?:pengeluaran|expense)\s*:?\s*$", label, re.I):
            jenis, ringkasan = "pengeluaran", False
            continue
        if ringkasan:
            continue
        if RINGKASAN_BARIS.search(label) or RINGKASAN_BARIS_LAIN.search(label) or METADATA_STRUK.search(label):
            continue

        nominal = angka_di_baris(teks)
        if len(nominal) != 1:
            continue
        deskripsi = UANG_RE.sub(" ", teks)
        deskripsi = re.sub(r"\b(?:Rp|IDR)\.?\s*", " ", deskripsi, flags=re.I)
        deskripsi = re.sub(r"^\s*(?:\d+[.)\-]\s*|\d+\s+)+", "", deskripsi)
        deskripsi = re.sub(r"\s+", " ", deskripsi).strip(" .,:-")
        if re.fullmatch(r"nominal", deskripsi, re.I):
            deskripsi = judul_pembelian or "Transaksi"
        if sum(c.isalpha() for c in deskripsi) < 2:
            continue
        hasil.append({"deskripsi": deskripsi[:200], "nominal": nominal[0], "jenis": jenis})
    return hasil


def parse_struk(lines):
    aturan = kategori_merchant.cocok(lines)
    merchant = aturan[0] if aturan else parse_merchant(lines); total, sumber = parse_total(lines); item = parse_item(lines, merchant)
    desk = merchant if not item else (f"{merchant} - " if merchant else "") + ", ".join(item[:3])
    return dict(baris=lines, merchant=merchant, tanggal=parse_tanggal(lines), total=total, total_sumber=sumber, item=item, deskripsi=desk[:200],
                kategori_aturan=aturan[1] if aturan else None, kunci_aturan=aturan[2] if aturan else None, kandidat=[], yakin_total=True,
                transaksi=parse_transaksi(lines))


def gabungkan_transaksi_ocr(varian_lines):
    """Gabungkan hasil OCR antargambar dengan menghapus baris yang terbaca berulang."""
    hasil = []
    for lines in varian_lines:
        for item in parse_transaksi(lines):
            nama = re.sub(r"\s+", " ", item["deskripsi"].lower()).strip()
            duplikat = next(
                (
                    lama for lama in hasil
                    if lama["jenis"] == item["jenis"]
                    and lama["nominal"] == item["nominal"]
                    and SequenceMatcher(
                        None,
                        re.sub(r"\s+", " ", lama["deskripsi"].lower()).strip(),
                        nama,
                    ).ratio() >= 0.82
                ),
                None,
            )
            if duplikat is None:
                hasil.append(item)
            elif len(item["deskripsi"]) > len(duplikat["deskripsi"]):
                duplikat["deskripsi"] = item["deskripsi"]
    return hasil


def varian(im):
    """Beberapa versi gambar untuk meningkatkan keterbacaan struk thermal yang pudar atau kecil."""
    yield "asli", im
    g = ImageOps.grayscale(im); k = ImageOps.autocontrast(g, cutoff=2).filter(ImageFilter.SHARPEN)
    if max(k.size) < 1400: k = k.resize((int(k.width * 1.5), int(k.height * 1.5)), Image.LANCZOS)
    yield "kontras", k.convert("RGB")
    b = k.resize((min(k.width * 2, 2400), int(k.height * min(k.width * 2, 2400) / k.width)), Image.LANCZOS)
    yield "besar", b.convert("RGB")
    h = b.histogram(); tot = sum(h); sm = sum(i * h[i] for i in range(256)); sb = wb = 0; mx = 0; thr = 128
    for t in range(256):  # ambang Otsu
        wb += h[t]
        if wb == 0 or wb == tot: continue
        sb += t * h[t]; mb = sb / wb; mf = (sm - sb) / (tot - wb); v = wb * (tot - wb) * (mb - mf) ** 2
        if v > mx: mx, thr = v, t
    yield "biner", b.point(lambda p: 255 if p > thr else 0).convert("RGB")


def baca_struk(data: bytes):
    """Baca semua varian gambar agar rincian yang terlewat pada satu versi dapat dipulihkan."""
    im = buka_gambar(data); per = []; skor = {}; dukung = {}
    for nama, v in varian(im):
        lines = ocr_lines(v); per.append(lines)
        for a, w in kandidat_total(lines).items():
            skor[a] = skor.get(a, 0) + w
            if w >= 1.5: dukung[a] = dukung.get(a, 0) + 1
    terbaik = max(per, key=lambda ls: sum(c.isalnum() for l in ls for c in l))
    semua = []
    for ls in per:
        for l in ls:
            if l not in semua: semua.append(l)
    h = parse_struk(terbaik)
    aturan = kategori_merchant.cocok(semua)
    if aturan: h.update(merchant=aturan[0], kategori_aturan=aturan[1], kunci_aturan=aturan[2])
    h["tanggal"] = h["tanggal"] or parse_tanggal(semua)
    h["transaksi"] = gabungkan_transaksi_ocr(per)
    urut = sorted(skor.items(), key=lambda t: -t[1])
    h["kandidat"] = [a for a, _ in urut[:3]]
    if urut:
        h["total"] = urut[0][0]; h["total_sumber"] = "kata kunci" if urut[0][1] >= 1.5 else "terbesar"
        # yakin hanya jika minimal dua pembacaan gambar menghasilkan angka yang sama dan tidak ada pesaing kuat
        h["yakin_total"] = dukung.get(urut[0][0], 0) >= 2 and (len(urut) == 1 or urut[0][1] >= 2 * urut[1][1])
    h["baris"] = terbaik; h["gambar"] = im
    return h


def baca_baris(data: bytes):
    """Baca teks gambar (screenshot atau foto) tanpa penguraian struk. Varian kedua dipakai hanya jika hasil pertama sedikit."""
    im = buka_gambar(data); hasil = []
    for nama, v in varian(im):
        hasil.append(ocr_lines(v))
        if nama == "asli" and len(hasil[0]) >= 8: break
        if nama == "kontras": break
    return max(hasil, key=lambda ls: sum(c.isalnum() for l in ls for c in l)), im
