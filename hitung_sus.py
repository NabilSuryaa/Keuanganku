"""Hitung skor SUS dari jawaban responden.  Pemakaian:  python hitung_sus.py sus.csv
Kolom CSV: id_responden, q1 ... q10 (skala 1-5). Rumus standar: item ganjil (skor-1), genap (5-skor), jumlah x 2,5."""
import sys
import pandas as pd
path = sys.argv[1] if len(sys.argv) > 1 else "template/sus_template.csv"
d = pd.read_csv(path); q = [f"q{i}" for i in range(1, 11)]
if not set(q) <= set(d.columns): sys.exit("Kolom wajib: id_responden, q1..q10")
d = d.dropna(subset=q)
if not d[q].isin([1, 2, 3, 4, 5]).all().all(): sys.exit("Semua jawaban harus bernilai 1-5.")
if d.empty: sys.exit("Belum ada jawaban. Isi template/sus_template.csv dari Google Form.")
contoh = d["id_responden"].astype(str).str.upper().str.startswith("DUMMY").any()
if contoh: print("*** DATA CONTOH (DUMMY). Hanya untuk menguji skrip. JANGAN dilaporkan sebagai hasil penelitian. ***\n")
d["skor_sus"] = sum((d[f"q{i}"] - 1) if i % 2 else (5 - d[f"q{i}"]) for i in range(1, 11)) * 2.5
print(d[["id_responden", "skor_sus"]].to_string(index=False))
print(f"\nn = {len(d)} | rata-rata = {d.skor_sus.mean():.1f} | SD = {d.skor_sus.std(ddof=1):.1f} | min = {d.skor_sus.min():.1f} | maks = {d.skor_sus.max():.1f}")
print("Patokan umum: rata-rata SUS sekitar 68; di atasnya dianggap di atas rata-rata. Dengan n kecil, laporkan sebagai gambaran kelompok ini.")
d.to_csv("results/skor_sus" + ("_CONTOH" if contoh else "") + ".csv", index=False)
