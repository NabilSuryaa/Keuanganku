
"""
Eksperimen perbandingan 3 algoritma klasifikasi teks transaksi.
- Fitur: TF-IDF kata (1-2 gram) + TF-IDF karakter (2-5 gram)
- Split GRUP untuk mencegah kebocoran data.
- Cross-validation 5-fold bergrup.
- Model terbaik dipilih berdasarkan CV Macro-F1.
"""

import json
import joblib
import pandas as pd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    ConfusionMatrixDisplay,
    precision_recall_fscore_support
)
from sklearn.model_selection import StratifiedGroupKFold, cross_val_score
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from preprocess import clean_text


RS = 42

df = pd.read_csv("dataset/transaksi_sintetis.csv")

X, y, g = df["deskripsi"], df["kategori"], df["grup"]

# Split berdasarkan grup
tr, te = next(
    StratifiedGroupKFold(
        n_splits=5,
        shuffle=True,
        random_state=RS
    ).split(X, y, g)
)

X_train = X.iloc[tr]
X_test = X.iloc[te]
y_train = y.iloc[tr]
y_test = y.iloc[te]
g_train = g.iloc[tr]

assert not set(g.iloc[tr]) & set(g.iloc[te]), (
    "Kebocoran grup antara data latih dan uji"
)

print(
    f"Train: {len(X_train)} | Test: {len(X_test)} | "
    f"grup latih: {g_train.nunique()} | "
    f"grup uji: {g.iloc[te].nunique()}"
)


def fitur(char=True):
    w = (
        "w",
        TfidfVectorizer(
            preprocessor=clean_text,
            ngram_range=(1, 2),
            sublinear_tf=True
        )
    )

    c = (
        "c",
        TfidfVectorizer(
            preprocessor=clean_text,
            analyzer="char_wb",
            ngram_range=(2, 5),
            sublinear_tf=True,
            min_df=2
        )
    )

    return FeatureUnion([w, c] if char else [w])


def buat(clf, char=True):
    return Pipeline([
        ("feat", fitur(char)),
        ("clf", clf)
    ])


# Tiga algoritma klasifikasi
models = {
    "Multinomial Naive Bayes": buat(
        MultinomialNB(alpha=0.1)
    ),

    "Logistic Regression": buat(
        LogisticRegression(C=10, max_iter=2000)
    ),

    "SVM (LinearSVC, terkalibrasi)": buat(
        CalibratedClassifierCV(
            LinearSVC(C=1.0),
            cv=3
        )
    )
}


# Evaluasi cross-validation
cvs = StratifiedGroupKFold(
    n_splits=5,
    shuffle=True,
    random_state=RS
)

rows = []
preds = {}

for name, pipe in models.items():

    cv = cross_val_score(
        pipe,
        X_train,
        y_train,
        groups=g_train,
        cv=cvs,
        scoring="f1_macro"
    )

    pipe.fit(X_train, y_train)

    p = pipe.predict(X_test)
    preds[name] = p

    pr, rc, f1, _ = precision_recall_fscore_support(
        y_test,
        p,
        average="macro",
        zero_division=0
    )

    rows.append({
        "Model": name,
        "CV Macro-F1 (mean)": round(cv.mean(), 4),
        "CV Macro-F1 (std)": round(cv.std(), 4),
        "Test Accuracy": round(accuracy_score(y_test, p), 4),
        "Test Macro-Precision": round(pr, 4),
        "Test Macro-Recall": round(rc, 4),
        "Test Macro-F1": round(f1, 4)
    })

    print(
        f"\n=== {name} ===\n"
        + classification_report(
            y_test,
            p,
            zero_division=0
        )
    )

    with open(
        f"results/report_{name.split()[0].lower()}.txt",
        "w",
        encoding="utf-8"
    ) as f:
        f.write(
            classification_report(
                y_test,
                p,
                zero_division=0
            )
        )


# Menyimpan perbandingan model
res = pd.DataFrame(rows)

res.to_csv(
    "results/perbandingan_model.csv",
    index=False
)

print("\n", res.to_string(index=False))


# Memilih model terbaik berdasarkan CV Macro-F1
best_name = (
    res.sort_values(
        "CV Macro-F1 (mean)",
        ascending=False
    ).iloc[0]["Model"]
)

best = models[best_name]

print(
    "\nModel terbaik (berdasarkan CV Macro-F1):",
    best_name
)


# Ablation: membandingkan fitur kata saja dan kata + karakter
abl = []

for char in (False, True):

    # PERBAIKAN: menggunakan clone()
    clf = clone(best.named_steps["clf"])

    pp = buat(clf, char).fit(
        X_train,
        y_train
    )

    p = pp.predict(X_test)

    abl.append({
        "Fitur": (
            "kata + karakter"
            if char
            else "kata saja"
        ),
        "Test Accuracy": round(
            accuracy_score(y_test, p),
            4
        ),
        "Test Macro-F1": round(
            precision_recall_fscore_support(
                y_test,
                p,
                average="macro",
                zero_division=0
            )[2],
            4
        )
    })


abl_df = pd.DataFrame(abl)

abl_df.to_csv(
    "results/ablasi_fitur.csv",
    index=False
)

print(
    "\nAblasi fitur:\n",
    abl_df.to_string(index=False)
)


# Confusion matrix
labels = sorted(y.unique())

cm = confusion_matrix(
    y_test,
    preds[best_name],
    labels=labels
)

fig, ax = plt.subplots(figsize=(9, 8))

ConfusionMatrixDisplay(
    cm,
    display_labels=labels
).plot(
    ax=ax,
    xticks_rotation=45,
    colorbar=False
)

ax.set_title(f"Confusion Matrix - {best_name}")

plt.tight_layout()

plt.savefig(
    "results/confusion_matrix_terbaik.png",
    dpi=150
)

plt.close(fig)


# Menyimpan kesalahan klasifikasi
err = pd.DataFrame({
    "deskripsi": X_test.values,
    "aktual": y_test.values,
    "prediksi": preds[best_name]
})

err[
    err.aktual != err.prediksi
].to_csv(
    "results/kesalahan_klasifikasi.csv",
    index=False
)


# Menyimpan model terbaik
joblib.dump(
    best,
    "models/model_terbaik.joblib"
)


# Menyimpan informasi model
info = {
    "model": best_name,
    "labels": labels,
    "n_train": len(X_train),
    "n_test": len(X_test),
    "split": "grup (StratifiedGroupKFold)",
    "fitur": "TF-IDF kata 1-2 gram + karakter 2-5 gram"
}

with open(
    "models/model_info.json",
    "w",
    encoding="utf-8"
) as f:
    json.dump(
        info,
        f,
        ensure_ascii=False,
        indent=2
    )


print("\nTersimpan: models/model_terbaik.joblib")
print("Informasi model tersimpan: models/model_info.json")
print("Seluruh eksperimen selesai.")
