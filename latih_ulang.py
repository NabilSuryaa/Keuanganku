"""Latih ulang model dengan koreksi nyata dari pengguna (log_klasifikasi) dan evaluasi jujur sebelum mengganti model.
Pemakaian:  python latih_ulang.py                 (membaca keuangan.db)
            python latih_ulang.py data_nyata.csv  (kolom: deskripsi, kategori)
            python latih_ulang.py --paksa         (ganti model walau tidak lebih baik)
Cara menilai: validasi silang 5-lipat pada data nyata. Model baru dilatih dari data sintetis + data nyata (lipat latih), diuji pada lipat uji.
Pembanding: model lama (hanya data sintetis) diuji pada seluruh data nyata yang sama."""
import json, shutil, sqlite3, sys
from datetime import datetime
import joblib
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import KFold
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC
from preprocess import clean_text

args = [a for a in sys.argv[1:] if not a.startswith("--")]; paksa = "--paksa" in sys.argv
MIN_DATA, BOBOT, RS = 50, 3, 42
sint = pd.read_csv("dataset/transaksi_sintetis.csv")[["deskripsi", "kategori"]]; labels = sorted(sint["kategori"].unique())
if args:
    real = pd.read_csv(args[0])[["deskripsi", "kategori"]]
else:
    real = pd.read_sql("SELECT deskripsi, kategori_final AS kategori FROM log_klasifikasi", sqlite3.connect("keuangan.db"))
real = real.dropna(); real["deskripsi"] = real["deskripsi"].astype(str).str.strip()
real = real[real["kategori"].isin(labels)].drop_duplicates(["deskripsi", "kategori"]).reset_index(drop=True)
print(f"Data nyata valid: {len(real)} baris\n{real['kategori'].value_counts().to_string()}\n")
if len(real) < MIN_DATA and not paksa: sys.exit(f"Data nyata baru {len(real)} baris. Minimal {MIN_DATA} agar evaluasi bermakna. Kumpulkan dulu (atau pakai --paksa).")

def buat(nama):
    clf = {"Multinomial Naive Bayes": MultinomialNB(alpha=0.1), "Logistic Regression": LogisticRegression(C=10, max_iter=1000),
           "SVM (LinearSVC, terkalibrasi)": CalibratedClassifierCV(LinearSVC(C=1.0), cv=3)}[nama]
    return Pipeline([("tfidf", TfidfVectorizer(preprocessor=clean_text, ngram_range=(1, 2), sublinear_tf=True)), ("clf", clf)])
def gabung(r): return pd.concat([sint] + [r] * BOBOT, ignore_index=True)

hasil = []
for nama in ["Multinomial Naive Bayes", "Logistic Regression", "SVM (LinearSVC, terkalibrasi)"]:
    dasar = buat(nama).fit(sint["deskripsi"], sint["kategori"]).predict(real["deskripsi"])
    oof = pd.Series(index=real.index, dtype=object)
    for tr, te in KFold(n_splits=5, shuffle=True, random_state=RS).split(real):
        g = gabung(real.iloc[tr]); oof.iloc[te] = buat(nama).fit(g["deskripsi"], g["kategori"]).predict(real.iloc[te]["deskripsi"])
    hasil.append(dict(model=nama, lama_f1=f1_score(real.kategori, dasar, average="macro", zero_division=0), lama_acc=accuracy_score(real.kategori, dasar),
                      baru_f1=f1_score(real.kategori, oof, average="macro", zero_division=0), baru_acc=accuracy_score(real.kategori, oof)))
h = pd.DataFrame(hasil).round(4); print(h.to_string(index=False))
terbaik = h.sort_values("baru_f1", ascending=False).iloc[0]; lama = h.sort_values("lama_f1", ascending=False).iloc[0]
naik = terbaik.baru_f1 - lama.lama_f1
print(f"\nMacro-F1 pada data nyata: model lama {lama.lama_f1:.3f} -> model baru {terbaik.baru_f1:.3f} (selisih {naik:+.3f}) [{terbaik.model}]")
if naik < 0.01 and not paksa: sys.exit("Peningkatan kurang dari 0,01, model TIDAK diganti.")
g = gabung(real); final = buat(terbaik.model).fit(g["deskripsi"], g["kategori"])
cad = f"models/model_sebelumnya_{datetime.now():%Y%m%d_%H%M%S}.joblib"; shutil.copy("models/model_terbaik.joblib", cad)
joblib.dump(final, "models/model_terbaik.joblib")
info = json.load(open("models/model_info.json")); info.update(model=terbaik.model, n_nyata=int(len(real)), dilatih_ulang=datetime.now().isoformat(timespec="seconds"))
json.dump(info, open("models/model_info.json", "w"), ensure_ascii=False, indent=2)
print(f"Model baru disimpan. Model lama dicadangkan di {cad}.\nCatatan: nilai evaluasi memakai validasi silang pada data nyata yang sama, jadi untuk laporan akhir sebaiknya pakai set uji nyata terpisah.")
