import re

# Normalisasi singkatan/slang umum pada deskripsi transaksi berbahasa Indonesia
SLANG = {
    "gaji": "gaji", "bln": "bulan", "bulanan": "bulan", "yg": "yang", "utk": "untuk",
    "bgt": "banget", "ortu": "orang tua", "mkn": "makan", "mkan": "makan",
    "krm": "kirim", "trf": "transfer", "tf": "transfer", "byr": "bayar",
    "pln": "listrik", "kos": "kost", "ngopi": "kopi",
}


_OCR = str.maketrans("015843", "oisbae")


def _perbaiki_token(t: str) -> str:
    """Token campuran huruf dan angka yang angkanya hanya 0,1,5,8,4,3 dianggap salah baca OCR (sp8u -> spbu)."""
    if sum(c.isalpha() for c in t) >= 3 and any(c.isdigit() for c in t) and all(c in "015843" for c in t if c.isdigit()):
        return t.translate(_OCR)
    return t


def clean_text(text: str) -> str:
    """Case folding, hapus angka/simbol, normalisasi slang. Makna kata dipertahankan."""
    text = str(text).lower()
    text = re.sub(r"rp\.?\s*\d[\d\.,]*", " ", text)   # hapus nominal
    text = " ".join(_perbaiki_token(t) for t in text.split())
    text = re.sub(r"[^a-z\s]", " ", text)              # hapus simbol & angka
    tokens = [SLANG.get(t, t) for t in text.split()]
    return " ".join(tokens)
