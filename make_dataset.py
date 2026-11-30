"""
Pembuat dataset SINTETIS terkontrol (deskripsi transaksi bahasa Indonesia).
PENTING untuk artikel: data ini sintetis, dibuat dari templat + item + noise
(typo, singkatan, huruf kapital, kata tambahan). Tulis ini secara jelas di bagian
Metode dan Keterbatasan. Ganti/tambah dengan data nyata yang dianonimkan bila ada.
"""
import random
import pandas as pd

random.seed(42)

PREFIX_GENERIC = ["beli", "bayar", "", "buat", "jajan", "untuk", "ambil", "pesan"]

DATA = {
    "Makanan dan minuman": {
        "prefix": ["beli", "makan", "jajan", "pesan", "traktir", "bayar", ""],
        "items": ["nasi goreng", "ayam geprek", "kopi", "bakso", "mie ayam", "es teh", "makan siang",
                  "sarapan", "makan malam", "gofood", "grabfood", "soto", "nasi padang", "roti",
                  "boba", "martabak", "gado-gado", "pecel lele", "air mineral", "cemilan",
                  "burger", "seblak", "kopi susu", "jus alpukat", "warteg", "nasi uduk"],
    },
    "Transportasi": {
        "prefix": ["bayar", "isi", "beli", "naik", "", "ongkos"],
        "items": ["bensin motor", "bensin", "pertalite", "ojek online", "gojek", "grab", "parkir kampus",
                  "tiket kereta", "tiket bus", "e-toll", "tol", "servis motor", "ganti oli motor",
                  "angkot", "travel", "tiket pesawat", "krl", "transjakarta", "ongkos pulang kampung",
                  "tambal ban", "pajak motor", "maxim"],
    },
    "Belanja": {
        "prefix": ["beli", "belanja", "checkout", "order", "bayar"],
        "items": ["baju", "sepatu", "tas", "kaos", "celana", "jaket", "skincare", "sabun muka",
                  "parfum", "shopee", "tokopedia", "lazada", "hijab", "jam tangan", "earphone",
                  "casing hp", "kemeja", "sandal", "topi", "make up", "lipstik", "kacamata"],
    },
    "Tagihan": {
        "prefix": ["bayar", "tagihan", "top up", "isi", "bayar tagihan", "perpanjang"],
        "items": ["listrik", "token listrik", "wifi", "internet", "pulsa", "paket data", "air pdam",
                  "kost", "bayar kos", "cicilan", "indihome", "bpjs", "asuransi", "langganan netflix",
                  "spotify", "kontrakan", "sewa kamar", "pajak", "kuota"],
    },
    "Pendidikan": {
        "prefix": ["beli", "bayar", "fotokopi", "cetak", "daftar", ""],
        "items": ["buku kuliah", "ukt", "spp", "alat tulis", "print tugas", "fotokopi materi", "kursus online",
                  "bimbel", "seminar", "sertifikat", "buku", "jurnal", "bayar praktikum", "ujian",
                  "uang kas kelas", "laptop kuliah", "pena dan buku", "modul", "jilid skripsi", "udemy"],
    },
    "Kesehatan": {
        "prefix": ["beli", "bayar", "periksa", "berobat", "tebus", ""],
        "items": ["obat", "vitamin", "dokter", "klinik", "puskesmas", "rumah sakit", "obat flu",
                  "masker", "periksa gigi", "apotek", "obat batuk", "suplemen", "cek darah",
                  "konsultasi dokter", "obat maag", "p3k", "kacamata baca", "tes lab"],
    },
    "Hiburan": {
        "prefix": ["beli", "bayar", "nonton", "top up", "main", "langganan", ""],
        "items": ["tiket bioskop", "film", "game", "diamond ml", "voucher game", "konser", "karaoke",
                  "wisata", "tiket wisata", "steam", "playstation", "nongkrong", "liburan",
                  "tiket konser", "netflix", "youtube premium", "billiard", "camping", "pasar malam"],
    },
    "Kebutuhan rumah": {
        "prefix": ["beli", "bayar", "isi", "belanja", "ganti", ""],
        "items": ["gas elpiji", "galon", "sabun cuci", "deterjen", "sapu", "lampu", "peralatan dapur",
                  "beras", "minyak goreng", "telur", "gula", "perabot", "pel lantai", "tisu",
                  "sabun mandi", "pasta gigi", "sembako", "pengharum ruangan", "ember", "kasur", "kipas angin"],
    },
    "Pemasukan": {
        "prefix": ["terima", "dapat", "", "masuk", "transfer masuk"],
        "items": ["gaji bulanan", "gaji", "uang saku", "kiriman orang tua", "transfer dari ortu", "honor",
                  "bonus", "uang freelance", "proyek freelance", "beasiswa", "hasil jualan", "upah kerja",
                  "uang lembur", "komisi", "thr", "cashback", "jasa desain", "uang bulanan", "bagi hasil",
                  "uang magang", "fee project"],
    },
    "Lainnya": {
        "prefix": ["bayar", "beri", "kirim", "sumbang", "", "kasih"],
        "items": ["donasi", "sedekah", "infaq", "zakat", "sumbangan", "kado", "hadiah ulang tahun",
                  "amplop kondangan", "pinjaman teman", "uang kas", "denda", "biaya admin", "titipan",
                  "arisan", "patungan", "iuran rt", "sumbangan masjid", "tak terduga", "biaya lain-lain"],
    },
}

# Merchant dan istilah struk yang sering muncul pada transaksi nyata (sintetis, selaras dengan kategori_merchant.py)
EXTRA = {
    "Makanan dan minuman": ["mcdonalds", "kfc", "starbucks", "kopi kenangan", "janji jiwa", "burger king", "pizza hut", "hokben", "warung makan", "restoran", "cafe", "bakery", "chatime", "solaria"],
    "Transportasi": ["spbu", "pertamina", "pertamax", "pertalite", "bbm", "isi solar", "shell", "gojek", "grab", "maxim", "tiket kai", "krl commuter", "jasa marga", "parkir mall", "secure parking"],
    "Belanja": ["uniqlo", "zalora", "miniso", "erigo", "watsons", "sociolla", "blibli"],
    "Tagihan": ["pln", "token pln", "telkomsel", "indosat", "xl axiata", "smartfren", "indihome", "biznet", "pdam", "bpjs kesehatan"],
    "Pendidikan": ["gramedia", "fotokopi", "udemy", "coursera", "ruangguru"],
    "Kesehatan": ["kimia farma", "apotek k24", "guardian", "halodoc", "klinik", "laboratorium prodia"],
    "Hiburan": ["cgv", "xxi", "steam wallet", "tiket traveloka", "timezone", "karaoke keluarga"],
    "Kebutuhan rumah": ["indomaret", "alfamart", "superindo", "hypermart", "ace hardware", "informa", "mitra10"],
    "Lainnya": ["kitabisa", "baznas", "donasi masjid"],
}
for _k, _v in EXTRA.items(): DATA[_k]["items"] += _v

SUFFIX = ["", "", "", "", "hari ini", "tadi pagi", "kemarin", "bareng teman", "di kampus", "online",
          "lewat qris", "cash", "pakai gopay", "minggu ini", "di minimarket", "bulan ini"]


def noise(text: str) -> str:
    r = random.random()
    if r < 0.12 and len(text) > 5:  # typo: hapus 1 huruf
        i = random.randrange(1, len(text) - 1)
        text = text[:i] + text[i + 1:]
    elif r < 0.20:
        text = text.upper() if random.random() < 0.3 else text.capitalize()
    elif r < 0.28:
        text = text.replace("bayar", "byr").replace("transfer", "trf")
    if random.random() < 0.15:
        text += f" rp{random.choice([5,10,15,20,25,50,100,150])}000"
    return text.strip()



CITY = ["batang", "pekalongan", "semarang", "jakarta", "bandung", "tegal", "kendal", "pemalang", "solo", "jogja", "surabaya", "medan", "hargasem", "kajen"]
# Merek/merchant umum per kategori (aturan: minimarket mengikuti isi belanja pokok, jadi Kebutuhan rumah)
BRANDS = {
    "Transportasi": ["spbu", "pertamina", "shell", "vivo", "gojek", "grab", "maxim", "kai", "kereta api", "jasa marga", "tol", "bluebird", "transjakarta", "pertashop", "bengkel motor", "parkir"],
    "Makanan dan minuman": ["kfc", "mcdonalds", "starbucks", "kopi kenangan", "janji jiwa", "hokben", "pizza hut", "richeese", "warung makan", "rumah makan", "bakso", "geprek", "burger king", "dunkin", "chatime", "kantin", "depot", "mie gacoan"],
    "Kebutuhan rumah": ["indomaret", "alfamart", "alfamidi", "superindo", "hypermart", "giant", "lawson", "ace hardware", "informa", "depot air", "gas elpiji", "toko sembako"],
    "Belanja": ["tokopedia", "shopee", "lazada", "uniqlo", "miniso", "matahari", "zalora", "bukalapak", "blibli", "erigo", "toko baju", "toko sepatu"],
    "Tagihan": ["pln", "token listrik", "indihome", "telkomsel", "xl axiata", "indosat", "pdam", "bpjs", "first media", "biznet", "adira", "kos", "kontrakan", "smartfren", "tri"],
    "Pendidikan": ["gramedia", "fotokopi", "udemy", "coursera", "ruangguru", "kampus", "perpustakaan", "toko buku", "percetakan", "kursus"],
    "Kesehatan": ["apotek", "kimia farma", "k24", "klinik", "rumah sakit", "puskesmas", "halodoc", "laboratorium", "dokter", "optik"],
    "Hiburan": ["xxi", "cgv", "cinepolis", "steam", "playstation", "timezone", "bioskop", "karaoke", "wisata", "tiket konser"],
    "Pemasukan": ["gaji", "transfer masuk", "bonus", "honor", "uang saku", "cashback"],
    "Lainnya": ["donasi", "zakat", "kitabisa", "biaya admin", "sumbangan", "kado", "denda", "arisan"],
}
CONF = {"b": ["h", "6"], "u": ["v", "n"], "i": ["l", "1"], "o": ["0", "c"], "a": ["e", "o"], "s": ["5", "z"], "e": ["c", "o"], "l": ["1", "i"], "m": ["rn", "n"], "r": ["n"], "n": ["m", "h"], "g": ["q", "9"], "t": ["f", "l"], "p": ["r", "n"]}


def ocr_noise(t):
    """Meniru kesalahan baca OCR: huruf tertukar, hilang, atau berlebih."""
    ch = list(t)
    for _ in range(random.choice([1, 1, 2, 3])):
        if len(ch) < 4: break
        i = random.randrange(len(ch)); c = ch[i].lower(); op = random.random()
        if op < 0.6 and c in CONF: ch[i] = random.choice(CONF[c])
        elif op < 0.8: del ch[i]
        else: ch.insert(i, ch[i])
    s = "".join(ch)
    return s.upper() if random.random() < 0.4 else s


rows = []
for cat, d in DATA.items():
    for _ in range(170):
        p = random.choice(d["prefix"]); it = random.choice(d["items"]); s = random.choice(SUFFIX)
        text = noise(" ".join(x for x in [p, it, s] if x)); base = f"{cat}|{p}|{it}"
        rows.append((text, cat, base))
        if random.random() < 0.25: rows.append((ocr_noise(text), cat, base))
for cat, lst in BRANDS.items():
    items = DATA[cat]["items"]
    for b in lst:
        for _ in range(9):
            forms = [b, f"{b} {random.choice(CITY)}", f"{b} {random.randint(1000, 99999)}", f"{b} {random.choice(CITY)} {random.randint(10, 99)}",
                     f"bayar {b}", f"{b} {random.choice(items)}", f"{b} kab {random.choice(CITY)} jawa tengah"]
            text = random.choice(forms)
            rows.append((text, cat, f"{cat}|brand|{b}"))
            if random.random() < 0.45: rows.append((ocr_noise(text), cat, f"{cat}|brand|{b}"))

df = pd.DataFrame(rows, columns=["deskripsi", "kategori", "grup"])
df["_key"] = df["deskripsi"].str.lower().str.strip()
df = df.drop_duplicates("_key").drop(columns="_key").sample(frac=1, random_state=42).reset_index(drop=True)
df.insert(0, "id", range(1, len(df) + 1))
df["sumber_data"] = "sintetis"
df.to_csv("dataset/transaksi_sintetis.csv", index=False)
print("Jumlah data setelah dedup:", len(df), "| grup dasar:", df["grup"].nunique())
print(df["kategori"].value_counts())
