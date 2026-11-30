
import json
import joblib
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support
)

# Memuat model yang benar-benar digunakan website
model = joblib.load("models/model_terbaik.joblib")

# Memuat dataset 550 responden
df = pd.read_csv("dataset_sesuai_kategori_aplikasi_550.csv")

X = df["deskripsi"].fillna("").astype(str)
y = df["kategori"].astype(str)

# Prediksi menggunakan model tersimpan
pred = model.predict(X)

# Menghitung metrik
p, r, f1, _ = precision_recall_fscore_support(
    y, pred, average="macro", zero_division=0
)

print("MODEL TERSIMPAN")
print(json.load(open("models/model_info.json", encoding="utf-8")))

print("\nHASIL PENGUJIAN DATASET 550 RESPONDEN")
print("Jumlah data:", len(df))
print("Accuracy:", round(accuracy_score(y, pred), 4))
print("Macro Precision:", round(p, 4))
print("Macro Recall:", round(r, 4))
print("Macro F1:", round(f1, 4))

print("\nLAPORAN PER KATEGORI")
print(classification_report(y, pred, zero_division=0))

print("\nCONFUSION MATRIX")
labels = sorted(y.unique())
print(confusion_matrix(y, pred, labels=labels))

# Menyimpan hasil prediksi
hasil = df.copy()
hasil["prediksi"] = pred
hasil["benar"] = hasil["kategori"] == hasil["prediksi"]
hasil.to_csv("results/uji_model_tersimpan_550.csv", index=False)

print("\nHasil tersimpan di results/uji_model_tersimpan_550.csv")
