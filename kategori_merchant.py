"""Daftar merchant dan kata kunci struk -> kategori. Tambahkan baris baru sendiri; dicocokkan secara toleran terhadap salah baca OCR."""
import difflib
import re

# (nama tampilan, kategori, kata kunci/alias)
MERCHANT = [
    ("SPBU Pertamina", "Transportasi", ["spbu", "pertamina", "pertamax", "pertalite", "dexlite", "solar", "shell", "bp akr", "vivo energy", "harga/liter", "liter"]),
    ("Gojek", "Transportasi", ["gojek", "gocar", "goride"]), ("Grab", "Transportasi", ["grab", "grabcar", "grabbike"]), ("Maxim", "Transportasi", ["maxim", "indrive"]),
    ("KAI", "Transportasi", ["kereta api", "kai access", "krl", "commuter"]), ("Jalan tol", "Transportasi", ["jasa marga", "e-toll", "tol", "parkir", "parking", "secure parking"]),
    ("Indomaret", "Kebutuhan rumah", ["indomaret", "alfamart", "alfamidi", "lawson", "circle k"]), ("Supermarket", "Kebutuhan rumah", ["superindo", "hypermart", "carrefour", "lotte mart", "transmart", "giant", "farmers market"]),
    ("McDonald's", "Makanan dan minuman", ["mcdonald", "kfc", "burger king", "pizza hut", "hokben", "richeese", "domino", "wendy", "a&w", "solaria", "yoshinoya"]),
    ("Kopi", "Makanan dan minuman", ["starbucks", "kopi kenangan", "janji jiwa", "fore coffee", "tomoro", "chatime", "kopi", "coffee", "cafe", "warung", "warteg", "restoran", "resto", "bakso", "mie ayam", "bakery"]),
    ("PLN", "Tagihan", ["pln", "token listrik", "pdam", "telkomsel", "indosat", "xl axiata", "smartfren", "indihome", "biznet", "first media", "bpjs", "myrepublic"]),
    ("Apotek", "Kesehatan", ["apotek", "kimia farma", "k24", "guardian", "century", "halodoc", "klinik", "rumah sakit", "puskesmas", "laboratorium", "prodia"]),
    ("Gramedia", "Pendidikan", ["gramedia", "periplus", "fotokopi", "foto copy", "udemy", "coursera", "ruangguru", "ukt", "spp"]),
    ("Bioskop", "Hiburan", ["cgv", "xxi", "cinema", "steam", "playstation", "nintendo", "karaoke", "timezone", "tiket konser", "traveloka"]),
    ("ACE Hardware", "Kebutuhan rumah", ["ace hardware", "informa", "ikea", "mitra10", "depo bangunan", "gas elpiji", "galon"]),
    ("Belanja online", "Belanja", ["shopee", "tokopedia", "lazada", "zalora", "uniqlo", "h&m", "miniso", "erigo", "sociolla", "blibli", "bukalapak", "watsons", "sephora"]),
    ("Donasi", "Lainnya", ["kitabisa", "baznas", "dompet dhuafa", "donasi", "zakat", "infaq", "sedekah"]),
]
NOISE = re.compile(r"[^a-z0-9&'/\- ]")


def _norm(s): return re.sub(r"\s+", " ", NOISE.sub(" ", s.lower())).strip()


def cocok(lines):
    """Kembalikan (nama, kategori, kata_kunci) bila ada merchant yang dikenali, toleran terhadap salah baca OCR."""
    teks = _norm(" ".join(lines)); token = teks.split()
    terbaik = None
    for nama, kat, kunci in MERCHANT:
        for k in kunci:
            kk = _norm(k)
            hit = bool(re.search(r"(?<![a-z0-9])" + re.escape(kk) + r"(?![a-z0-9])", teks))
            if not hit and " " not in kk and len(kk) >= 4:  # toleransi salah baca satu huruf
                hit = any(len(t) == len(kk) and t[0] == kk[0] and difflib.SequenceMatcher(None, t, kk).ratio() >= 0.74 for t in token)
            if hit and (terbaik is None or len(kk) > len(terbaik[2])): terbaik = (nama, kat, k)
    return terbaik
