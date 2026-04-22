#!/usr/bin/env bash
# End-to-end пайплайн: PDF → очищенный Markdown → submission.zip.
# Запускать из корня репо с активной venv (``pip install -e .``).
#
# Флаги:
#   --fast  : отключает OCR и TableFormer (дебаг-скорость)
#   (default): balanced (TableFormer FAST, images_scale=0.88)
#   --full  : TableFormer ACCURATE + images_scale=1.0 (медленнее, точнее)

set -euo pipefail

cd "$(dirname "$0")"

INPUT_PDFS="${INPUT_PDFS:-dataset/public/pdfs}"
OUT_DIR="${OUT_DIR:-dataset/public/baseline_results}"
ZIP_OUT="${ZIP_OUT:-submission.zip}"

QUALITY="${1:-default}"
DOCLING_ARGS=(--input-dir "$INPUT_PDFS" --output-dir "$OUT_DIR")
case "$QUALITY" in
    --fast)     DOCLING_ARGS+=(--no-ocr --no-table-structure) ;;
    --full)     DOCLING_ARGS+=(--full-quality) ;;
    default|"") ;;
    *)          echo "Неизвестный аргумент: $QUALITY (use --fast / --full)"; exit 1 ;;
esac

if ! command -v baseline-docling >/dev/null 2>&1; then
    echo "ОШИБКА: baseline-docling не в PATH — выполни 'pip install -e .'" >&2
    exit 1
fi

mkdir -p "$OUT_DIR"

echo "=== [1/2] PDF → Markdown (Docling) ==="
echo "Args: ${DOCLING_ARGS[*]}"
time baseline-docling "${DOCLING_ARGS[@]}"

echo ""
echo "=== [2/2] Сборка submission.zip ==="
rm -f "$ZIP_OUT"
baseline-submit --input-dir "$OUT_DIR" --output-zip "$ZIP_OUT"

echo ""
echo "=== Итог ==="
ls -lh "$ZIP_OUT"
unzip -l "$ZIP_OUT" | tail -1
python3 - <<PY
import re, zipfile
z = zipfile.ZipFile("$ZIP_OUT")
names = set(z.namelist())
mds = [n for n in names if n.endswith(".md") and "/" not in n]
imgs = [n for n in names if n.startswith("images/")]
refs = unresolved = 0
for n in mds:
    for m in re.finditer(r"!\[[^\]]*\]\(images/([^)\s]+)\)", z.read(n).decode("utf-8")):
        refs += 1
        if f"images/{m.group(1)}" not in names:
            unresolved += 1
print(f"md={len(mds)} images={len(imgs)} refs={refs} unresolved={unresolved}")
PY

echo ""
echo "Готово: $ZIP_OUT"
