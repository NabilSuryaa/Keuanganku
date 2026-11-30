"""Harga aset dari sumber publik. Tidak pernah mengarang harga: jika sumber gagal, harga lama dipertahankan dan ditandai gagal."""
import json
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 Keuanganku"}
COINGECKO = {"BTC": "bitcoin", "ETH": "ethereum", "USDT": "tether", "USDC": "usd-coin", "BNB": "binancecoin", "SOL": "solana", "XRP": "ripple",
             "DOGE": "dogecoin", "ADA": "cardano", "TRX": "tron", "DOT": "polkadot", "LTC": "litecoin", "SHIB": "shiba-inu", "AVAX": "avalanche-2",
             "LINK": "chainlink", "TON": "the-open-network", "MATIC": "matic-network"}


class HargaError(Exception): pass


def _json(url, timeout=6):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r: return json.load(r)
    except Exception as e:
        raise HargaError(f"Sumber tidak bisa dihubungi ({type(e).__name__})")


def harga_kripto(kode):
    cid = COINGECKO.get(kode.upper()) or (kode[3:] if kode.lower().startswith("cg:") else None)
    if not cid: raise HargaError("Kode kripto belum dikenal. Tulis 'cg:<id CoinGecko>' atau isi harga manual.")
    d = _json("https://api.coingecko.com/api/v3/simple/price?ids=" + urllib.parse.quote(cid) + "&vs_currencies=idr")
    try: return float(d[cid]["idr"]), "CoinGecko"
    except Exception: raise HargaError("Harga tidak ditemukan di CoinGecko")


def harga_saham(kode):
    sym = kode.upper(); sym = sym if "." in sym else sym + ".JK"
    d = _json("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym) + "?interval=1d&range=1d")
    try: return float(d["chart"]["result"][0]["meta"]["regularMarketPrice"]), "Yahoo Finance (bisa tertunda)"
    except Exception: raise HargaError("Harga tidak ditemukan di Yahoo Finance")


def harga_emas(_kode):
    d = _json("https://api.coingecko.com/api/v3/simple/price?ids=pax-gold&vs_currencies=idr")
    try: return float(d["pax-gold"]["idr"]) / 31.1035, "PAXG/CoinGecko: harga emas dunia per gram, indikatif, bukan harga Antam"
    except Exception: raise HargaError("Harga tidak ditemukan di CoinGecko")


PROVIDER = {"Kripto": harga_kripto, "Saham": harga_saham, "Emas": harga_emas}


def otomatis(jenis): return jenis in PROVIDER


def ambil(jenis, kode):
    fn = PROVIDER.get(jenis)
    if not fn: raise HargaError("Jenis ini tidak punya sumber harga otomatis. Isi harga manual.")
    return fn(kode)
