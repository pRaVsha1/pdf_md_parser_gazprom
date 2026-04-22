"""Автономный прогон post-process-правил на уже готовой папке с ``.md``.

Использование — когда правила редактируются и не хочется тратить часы
на повторную конверсию через Docling:

.. code-block:: shell

    baseline-postprocess --input-dir raw_md --output-dir cleaned_md
    baseline-postprocess --input-dir raw_md --in-place

Images не трогаются: в режиме ``--output-dir`` подпапка ``images/``
переносится через hardlink (или copy при fallback'е).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from baseline import postprocess


def _link_images(src: Path, dst: Path) -> None:
    if not src.is_dir() or src.resolve() == dst.resolve():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for img in src.iterdir():
        target = dst / img.name
        if target.exists():
            continue
        try:
            target.hardlink_to(img)
        except OSError:
            shutil.copy2(img, target)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Прогнать post-process-правила на готовых .md",
    )
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Куда писать очищенные .md (обязательно, если не --in-place)",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Перезаписывать .md в --input-dir (images не трогаем)",
    )
    args = parser.parse_args()

    if not args.input_dir.is_dir():
        print(f"ОШИБКА: {args.input_dir} не директория", file=sys.stderr)
        sys.exit(1)
    if args.in_place and args.output_dir is not None:
        print("ОШИБКА: нужно одно из --in-place или --output-dir", file=sys.stderr)
        sys.exit(1)
    if not args.in_place and args.output_dir is None:
        print("ОШИБКА: --output-dir обязателен без --in-place", file=sys.stderr)
        sys.exit(1)

    out_dir = args.input_dir if args.in_place else args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if not args.in_place:
        _link_images(args.input_dir / "images", out_dir / "images")

    md_files = sorted(args.input_dir.glob("*.md"))
    if not md_files:
        print(f"ОШИБКА: нет .md в {args.input_dir}", file=sys.stderr)
        sys.exit(1)

    for i, src in enumerate(md_files, 1):
        text = src.read_text(encoding="utf-8")
        cleaned = postprocess.run(text)
        (out_dir / src.name).write_text(cleaned, encoding="utf-8")
        print(f"[{i}/{len(md_files)}] {src.name}")

    print(f"\nГотово. Результаты: {out_dir}")


if __name__ == "__main__":
    main()
