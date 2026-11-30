"""Uji 3 model (dilatih pada data sintetis) terhadap data transaksi NYATA dari responden.
Pemakaian:  python uji_data_nyata.py data_uji.csv
Kolom CSV: id_responden, deskripsi, kategori   (kategori = label dari responden / pedoman anotasi)
Jika ada id yang diawali DUMMY, hasil diberi tanda CONTOH dan TIDAK BOLEH dilaporkan sebagai hasil penelitian."""
import sys
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (ConfusionMatrixDisplay, accuracy_score, classification_report,
                             confusion_matrix, precision_recall_fscore_support)
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC
from preprocess import clean_text

path = sys.argv[1] if len(sys.argv) > 1 else "template/data_uji_template.csv"
real = pd.read_csv(path)
need = {"id_responden", "deskripsi", "kategori"}
if not need <= set(real.columns): sys.exit(f"Kolom wajib: {sorted(need)}. Kolom di file: {list(real.columns)}")
train = pd.read_csv("dataset/transaksi_sintetis.csv")
labels = sorted(train["kategori"].unique())
real = real.dropna(subset=["deskripsi", "kategori"]).copy()
real["deskripsi"] = real["deskripsi"].astype(str).str.strip(); real["kategori"] = real["kategori"].astype(str).str.strip()
salah = real[~real["kategori"].isin(labels)]
if len(salah): print(f"PERINGATAN: {len(salah)} baris dibuang, kategori tidak dikenal: {sorted(salah['kategori'].unique())}")
real = real[real["kategori"].isin(labels)]
dup = real.duplicated(["deskripsi", "kategori"]).sum()
if dup: print(f"Catatan: {dup} baris duplikat (deskripsi dan kategori sama).")
if real.empty: sys.exit("Tidak ada data valid. Isi template/data_uji_template.csv dengan data responden sungguhan.")
contoh = real["id_responden"].astype(str).str.upper().str.startswith("DUMMY").any()
tag = "_CONTOH" if contoh else ""
if contoh: print("\n*** DATA CONTOH (DUMMY). Hanya untuk menguji skrip. JANGAN dilaporkan sebagai hasil penelitian. ***\n")
print(f"Data uji: {len(real)} transaksi dari {real['id_responden'].nunique()} responden\n{real['kategori'].value_counts().to_string()}\n")

def tf(): return TfidfVectorizer(preprocessor=clean_text, ngram_range=(1, 2), sublinear_tf=True)
models = {"Multinomial Naive Bayes": MultinomialNB(alpha=0.1), "Logistic Regression": LogisticRegression(C=10, max_iter=1000),
          "SVM (LinearSVC, terkalibrasi)": CalibratedClassifierCV(LinearSVC(C=1.0), cv=3)}
rows, preds = [], {}
for n, clf in models.items():
    pipe = Pipeline([("tfidf", tf()), ("clf", clf)]).fit(train["deskripsi"], train["kategori"])
    p = pipe.predict(real["deskripsi"]); preds[n] = p
    pr, rc, f1, _ = precision_recall_fscore_support(real["kategori"], p, average="macro", zero_division=0)
    rows.append({"Model": n, "Accuracy": round(accuracy_score(real["kategori"], p), 4), "Macro-Precision": round(pr, 4), "Macro-Recall": round(rc, 4), "Macro-F1": round(f1, 4)})
res = pd.DataFrame(rows); print(res.to_string(index=False))
res.to_csv(f"results/uji_data_nyata{tag}.csv", index=False)
best = res.sort_values("Macro-F1", ascending=False).iloc[0]["Model"]
with open(f"results/uji_data_nyata_per_kategori{tag}.txt", "w") as f: f.write(classification_report(real["kategori"], preds[best], zero_division=0))
print(f"\nModel dengan Macro-F1 tertinggi: {best}\n"); print(classification_report(real["kategori"], preds[best], zero_division=0))
fig, ax = plt.subplots(figsize=(9, 8))
ConfusionMatrixDisplay(confusion_matrix(real["kategori"], preds[best], labels=labels), display_labels=labels).plot(ax=ax, xticks_rotation=45, colorbar=False)
ax.set_title(f"Confusion Matrix pada data nyata - {best}" + (" (CONTOH)" if contoh else "")); plt.tight_layout(); plt.savefig(f"results/uji_data_nyata_cm{tag}.png", dpi=150)
err = real.assign(prediksi=preds[best]); err[err.kategori != err.prediksi].to_csv(f"results/uji_data_nyata_kesalahan{tag}.csv", index=False)
print(f"Tersimpan di results/ (akhiran '{tag}')")
