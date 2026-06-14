"""Matriz de confusion de percepcion (P3, observacion pura). Logica pura, offline.

La percepcion (VLM/YOLO/ArUco) es OBSERVACION, nunca decisor. Esta herramienta
mide su calidad: dada una lista de pares (predicho, real), construye la matriz de
confusion y metricas (accuracy, y precision/recall por clase) para reportar lo
fiable que es el reconocimiento. NO acciona nada; es solo un benchmark.

Credito (idea reimplementada, sin copiar codigo): matriz de confusion de objetos de
roy4222/PawAI.
"""

from __future__ import annotations

from typing import Iterable


def confusion_report(pairs: Iterable[tuple[str, str]]) -> dict[str, object]:
    """pairs: (predicho, real). Devuelve matriz + accuracy + precision/recall."""
    pairs = [(str(p), str(t)) for p, t in pairs]
    labels = sorted({lbl for pair in pairs for lbl in pair})
    matrix = {true: {pred: 0 for pred in labels} for true in labels}
    for pred, true in pairs:
        matrix[true][pred] += 1

    total = len(pairs)
    correct = sum(1 for pred, true in pairs if pred == true)
    accuracy = correct / total if total else 0.0

    per_class: dict[str, dict[str, float]] = {}
    for lbl in labels:
        tp = matrix[lbl][lbl]
        predicted_lbl = sum(matrix[t][lbl] for t in labels)  # columna
        actual_lbl = sum(matrix[lbl][p] for p in labels)  # fila
        precision = tp / predicted_lbl if predicted_lbl else 0.0
        recall = tp / actual_lbl if actual_lbl else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if (precision + recall)
            else 0.0
        )
        per_class[lbl] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": actual_lbl,
        }

    return {
        "labels": labels,
        "matrix": matrix,
        "samples": total,
        "accuracy": accuracy,
        "per_class": per_class,
    }
