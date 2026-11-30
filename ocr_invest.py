"""Baca screenshot atau foto konfirmasi pembelian/penjualan aset investasi menjadi draf transaksi. Hasil selalu diperiksa pengguna sebelum diterapkan."""
import re

import ocr

CRYPTO = ["BTC", "ETH", "USDT", "USDC", "BNB", "SOL", "XRP", "DOGE", "ADA", "MATIC", "DOT", "TRX", "LTC", "SHIB", "AVAX", "LINK", "TON"]
STOP = {"BELI", "JUAL", "LOT", "TOTAL", "FEE", "SELL", "BUY", "DONE", "HARGA", "UNIT", "SAHAM", "ORDER", "OPEN", "BIAYA", "NILAI", "SUKSES", "PRICE", "DATE", "TIME",
        "STATUS", "BERHASIL", "LEMBAR", "AVG", "TIPE", "KODE", "JUMLAH", "MASUK", "BATAL", "PASAR", "LIMIT", "GOOD", "RATA", "NAMA", "DETAIL", "EMAS", "GRAM", "BANK", "INFO"}
SATUAN = {"lot": "lembar", "lembar": "lembar", "lbr": "lembar", "unit": "unit", "gram": "gram", "gr": "gram", "koin": "koin", "coin": "koin"}


def angka(s, desimal):
    """Ubah '1.234,56', '0.00123', atau '1,500' menjadi float. desimal=True: satu pemisah dianggap desimal (kripto, emas, reksa dana)."""
    s = s.strip().strip(".,")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."; b = s.split(sep)
        s = s.replace(sep, "") if (len(b) > 2 or (len(b[-1]) == 3 and not desimal)) else s.replace(sep, ".")
    try: return float(s)
    except ValueError: return None


def _jumlah_uang(lines, kunci):
    for l in lines:
        if re.search(kunci, l, re.I):
            a = ocr.angka_di_baris(ocr.perbaiki_angka(l), True)
            if a: return a[0]
            m = re.search(r"rp\.?\s*(\d{1,3})(?![\d.,])", l, re.I)
            if m: return int(m.group(1))
    return None


def parse_investasi(lines):
    low = " ".join(lines).lower(); st = {}
    pj = re.search(r"\b(jual|sell|penjualan|redeem|pencairan)\b", low); pb = re.search(r"\b(beli|buy|pembelian|bid|subscription)\b", low)
    tipe = None if not (pj or pb) else ("jual" if (pj and (not pb or pj.start() < pb.start())) else "beli")
    teks = " ".join(lines)
    ob = re.search(r"\b(ORI\d{2,3}[A-Z]?|SR\d{2,3}|FR\d{4}|SBR\d{2,3}|ST\d{2,3})\b", teks)
    sym = next((c for c in CRYPTO if re.search(r"(?<![A-Za-z])" + c + r"(?![A-Za-z])", teks)), None)
    if ob: jenis = "Obligasi"
    elif sym or re.search(r"crypto|kripto|bitcoin|indodax|tokocrypto|pintu", low): jenis = "Kripto"
    elif re.search(r"emas|gold|antam|logam mulia", low): jenis = "Emas"
    elif re.search(r"reksa\s*dana|reksadana|\bnab\b|unit penyertaan|pasar uang|bareksa|bibit", low): jenis = "Reksa dana"
    elif re.search(r"\blot\b|saham|ihsg|\bidx\b|stockbit|ajaib|ipot|\bemiten", low): jenis = "Saham"
    else: jenis = None
    kode = nama = None
    if jenis == "Kripto": kode = sym
    elif jenis == "Obligasi": kode = ob.group(1)
    elif jenis == "Emas": kode = "EMAS"; nama = "Emas"
    elif jenis == "Reksa dana":
        for l in lines:
            if re.search(r"reksa\s*dana|reksadana", l, re.I) and not re.search(r"pembelian|penjualan|konfirmasi", l, re.I): nama = re.sub(r"\s+", " ", l).strip()[:60]; break
        nama = nama or "Reksa dana"; kode = re.sub(r"[^A-Z0-9]", "", nama.upper())[:12] or "RD"
    elif jenis in ("Saham", None):
        for l in lines:
            m = re.findall(r"\b([A-Z]{4})(?:\.JK)?\b", l)
            m = [x for x in m if x not in STOP]
            if m: kode = m[0]; jenis = jenis or "Saham"; break
    if jenis and not nama: nama = kode or jenis
    des = jenis in ("Kripto", "Emas", "Reksa dana"); unit = satuan = None
    for l in lines:
        m = re.search(r"([\d][\d.,]*)\s*(lot|lembar|lbr|unit|gram|gr|koin|coin)\b", l, re.I) or (re.search(r"([\d][\d.,]*)\s*(" + "|".join(CRYPTO) + r")\b", l) if jenis == "Kripto" else None)
        if m:
            v = angka(m.group(1), des and m.group(2).lower() != "lot")
            if v: u = m.group(2).lower(); satuan = SATUAN.get(u, "koin"); unit = v * 100 if u == "lot" else v; break
    if unit is None:
        for l in lines:
            m = re.search(r"\b(?:lot|lembar|unit|jumlah unit|qty|quantity)\s*[:]?\s*([\d][\d.,]*)", l, re.I)
            if m and (v := angka(m.group(1), des)): unit = v * 100 if re.search(r"\blot\b", l, re.I) else v; break
            if jenis == "Kripto":
                m = re.search(r"\b(?:" + "|".join(CRYPTO) + r")\s*[:=]?\s*([\d][\d.,]*)\b", l, re.I)
                if m and (v := angka(m.group(1), True)):
                    unit = v
                    satuan = "koin"
                    break
    harga = _jumlah_uang([l for l in lines if not re.search(r"total", l, re.I)], r"harga|price|avg|rata|per\s*(?:gram|lembar|unit)")
    total = _jumlah_uang(lines, r"total|nilai\s*(?:transaksi|penjualan|pembelian)|jumlah bayar|nominal|dibayar|amount")
    biaya = _jumlah_uang(lines, r"\bfee\b|biaya|komisi|admin|brokerage")
    for k, v in dict(tipe=tipe, jenis=jenis, kode=kode, unit=unit, harga=harga, biaya=biaya, total=total).items(): st[k] = "terbaca" if v is not None else "kosong"
    b = biaya or 0
    if unit is None and total and harga: unit = round((total - b) / harga, 8) if tipe != "jual" else round((total + b) / harga, 8); st["unit"] = "perkiraan"
    if harga is None and unit and total: harga = round((total - b) / unit if tipe != "jual" else (total + b) / unit, 4); st["harga"] = "perkiraan"
    if total is None and unit and harga: total = round(unit * harga + (b if tipe != "jual" else -b)); st["total"] = "perkiraan"
    if biaya is None: biaya = 0; st["biaya"] = "kosong"
    return dict(tipe=tipe, jenis=jenis, kode=kode, nama=nama, tanggal=ocr.parse_tanggal(lines), unit=unit, satuan=satuan or (None if not jenis else {"Saham": "lembar", "Emas": "gram", "Kripto": "koin"}.get(jenis, "unit")), harga=harga, biaya=biaya, total=total, status=st, baris=lines)
