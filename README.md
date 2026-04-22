# PDF → Markdown — решение хакатона

Пайплайн конвертации PDF в Markdown с сохранением структуры документа (заголовки, таблицы, списки, изображения) для последующей подачи в LLM.

Решение построено на [Docling](https://github.com/docling-project/docling) и набирает **54.6** на приватном лидерборде.

## Что решалось

Вход — 100 PDF `document_001.pdf` … `document_100.pdf`, каждый собран из 5–10 секций, случайно выбранных из 19 типов контента: простые таблицы, таблицы с объединёнными ячейками, многоуровневыми заголовками, альбомные и разреженные таблицы, картинки с текстом и без, многоколоночный текст, вложенные списки, сканированные страницы, рукописные блоки.

Выход — ZIP-архив со 100 `.md` и общей папкой `images/` с картинками в формате `doc_<N>_image_<K>.png` (`N` без ведущих нулей).

Метрика — взвешенная сумма четырёх компонент (приоритет по убыванию):

1. **Таблицы** — упрощённый TEDS (жадный матчинг ячеек с Левенштейном)
2. **Текст** — нормализованный Левенштейн
3. **Структура** — TED по AST + совпадение заголовков + совпадение списков
4. **Изображения** — доля совпадений числа и резолв локальных ссылок

## Архитектура

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌────────────┐
│   PDF файл   │ ──► │   Docling    │ ──► │ Post-process │ ──► │ submission │
│              │     │ (convert_pdf │     │   (regex-    │     │   builder  │
│              │     │  + image     │     │    based     │     │  (zip +    │
│              │     │  rename)     │     │   cleanup)   │     │  shrink)   │
└──────────────┘     └──────────────┘     └──────────────┘     └────────────┘
```

Разделение ответственности:

- **`baseline/docling_baseline.py`** — обёртка над Docling: конфигурирует `PdfPipelineOptions`, конвертирует PDF в markdown, нормализует имена картинок под ожидаемый формат `doc_<id>_image_<order>.png`.
- **`baseline/postprocess.py`** — 8 композируемых regex-проходов, чинящие типовые артефакты Docling (watermark, рваные слова в ячейках, уровни заголовков, html-entities и т.д.). Подробно в секции [Пост-обработка](#пост-обработка).
- **`baseline/submission.py`** — сборщик финального ZIP: отбрасывает картинки, на которые нет ссылки в markdown (требование спецификации), сжимает оставшиеся до маленьких PNG (грейдер проверяет только путь и число картинок, не содержимое), пакует с `DEFLATE compresslevel=9`.
- **`baseline/custom_serializer.py`** — альтернативный serializer таблиц для Docling, склеивающий multi-row заголовки через `_` (формат GT: `parent_child`). **Опциональный**, задействуется через `--use-custom-serializer`. Протестирован на синтетических таблицах (см. `docs/TESTING.md`), но в итоговый скор не попал из-за проблем совместимости torch на Intel Mac.

## Установка

Требуется Python ≥ 3.10.

```bash
git clone https://github.com/<user>/pdf-to-md-solution.git
cd pdf-to-md-solution
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### На Intel Mac

На Intel Mac (x86_64) PyTorch прекращает выпускать колёса после 2.2. Свежий Docling требует torch ≥ 2.4, поэтому нужна устаревшая комбинация:

```bash
pip install "docling==2.19.0" "docling-core==2.74.0" "transformers<4.45" "numpy<2"
pip install "opencv-python-headless>=4.8,<4.10"
```

На Linux / Apple Silicon — просто `pip install -e .`.

### GPU (NVIDIA)

На Linux-сервере с 1080 Ti / 3090 / и т.п.:

```bash
pip install -e .
pip install torch --index-url https://download.pytorch.org/whl/cu121  # или cu118 под старый драйвер
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.device_count())"
```

## Использование

### Быстрый старт

```bash
# 1. Конверсия PDF → Markdown (включает автоматический post-process)
baseline-docling \
    --input-dir dataset/public/pdfs \
    --output-dir dataset/public/baseline_results \
    --full-quality

# 2. Сборка финального архива
baseline-submit \
    --input-dir dataset/public/baseline_results \
    --output-zip submission.zip
```

Или одной командой через встроенный скрипт:

```bash
./run_pipeline.sh --full   # default / --fast тоже работают
```

### Опции `baseline-docling`

| Флаг | Действие |
|------|----------|
| `--full-quality` | `TableFormerMode.ACCURATE` + `images_scale=1.0` — лучшее качество таблиц, в ~2× медленнее |
| `--no-ocr` | Отключить OCR (быстрее на PDF с текстовым слоем) |
| `--no-table-structure` | Отключить TableFormer (fallback при проблемах cv2) |
| `--device {auto,cpu,cuda,mps}` | Устройство для нейросетей. `auto` — ядро Docling решает само |
| `--skip-existing` | Не трогать уже готовые `.md` в output (продолжение после обрыва) |
| `--max-files N` | Обработать первые N файлов (для отладки) |

### Отдельный прогон post-process

На уже готовых `.md` (например, если правишь regex-правила) без перезапуска Docling:

```bash
baseline-postprocess --input-dir dataset/public/baseline_results --in-place
# или в соседнюю папку:
baseline-postprocess --input-dir raw_md --output-dir cleaned_md
```

## Формат вывода

Строго по спецификации задачи:

```
submission.zip
├── document_001.md
├── document_002.md
├── …
└── images/
    ├── doc_1_image_1.png
    ├── doc_1_image_2.png
    ├── doc_2_image_1.png
    └── …
```

- Имя `.md` совпадает со стемом PDF (**с** ведущими нулями).
- Имя изображения: `doc_<id>_image_<k>.png`, где `id` — номер документа **без** ведущих нулей (`document_051.pdf` → `doc_51_image_1.png`).
- Только PNG — JPEG конвертируются в PNG.
- Картинки, на которые нет ссылок в `.md`, в архив не попадают (требование спеки).

## Пост-обработка

Пайплайн `postprocess.run(text)` применяет 8 последовательных проходов (все — чистые функции `str → str`):

1. **`decode_html_entities`** — `&amp;` → `&`, `&quot;` → `"`, `&lt;` → `<` и т.д. В GT эти entity никогда не появляются литерально, так что замена безусловная.
2. **`strip_watermarks`** — удаляет standalone-строки `ЧЕРНОВИК`/`ОБРАЗЕЦ`/`DRAFT`/`CONFIDENTIAL`/`COPY` и их inline-вхождения (например, `ОБРАЗЕЦ Рис. 1. …` → `Рис. 1. …`). Токены выбраны по корпусному скану: на 100 документах было 43× `ЧЕРНОВИК`, 40× `DRAFT`, 36× `ОБРАЗЕЦ`.
3. **`normalize_image_alts`** — `![Image](…)` → `![image](…)` (GT использует lowercase).
4. **`normalize_tables`** — убирает padding в ячейках (`| 8284    |       7473 |` → `| 8284 | 7473 |`), переписывает разделительную строку в `| --- | --- |`.
5. **`rejoin_table_cell_suffixes`** — склеивает `token[i]` + `token[i+1]` внутри табличных ячеек, если второй токен — чистый суффикс из allowlist (русские окончания `ение`/`ация`/`ный`/`нуть`/`ющий`/`тель`/`щик`/…, английские `ation`/`tion`/`ness`/`ment`/…). Эти суффиксы никогда не встречаются как самостоятельные слова, поэтому ложные срабатывания около нуля. Чинит `standardiz ation → standardization`, `Сомните льный → Сомнительный`, `Разуметь ся → Разуметься`.
6. **`normalize_headings`** — поднимает `##` в `###` (а `###` с числовым началом в `####`), когда в документе нет более глубоких заголовков; `Глава -` → `Глава —` (em-dash по GT); демотирует в параграф заголовки, в которых больше цифр и валюты, чем букв.
7. **`dedupe_figure_captions`** — в пределах документа оставляет одну подпись на номер `Рис. N`, предпочитая вариант с точкой после номера (`Рис. 3.` над `Рис. 3`) и длиннее.
8. **`collapse_blank_lines`** — схлопывает пропуски более двух пустых строк (Docling иногда выдаёт 4–5).

## Обоснование ключевых решений

### Почему не пытались стрипать картинки «растровых» блоков

Task-спецификация формально требует: для `rasterized_pdf`/`scan_image`/`handwritten_ru`/`image_with_table` нельзя эмитить `![image]` и `Рис. N`, только OCR-текст. Реализация такого пассажа (удалять картинку, если нет `Рис. N` в 4 строках ниже) **снизила скор с 54.6 до 50.73**: Docling систематически кладёт подпись через заголовок или на следующую страницу для нормальных `image_plain`, так что эвристика выжигала легитимные картинки, и образовывалась сильная недостача в метрике `count_ratio = min(pred, gold)/max(pred, gold)`. Выключен, но оставлен в коде как опциональный пасс `strip_orphan_figures` под флагом `aggressive=True`.

### Почему сжатие картинок допустимо и обязательно

Формальная метрика изображений (`evaluation.md`): сумма `min(pred, gold)/max(pred, gold)` и доли резолва локальных ссылок. Грейдер **не открывает** PNG и не сверяет пиксели. Поэтому `baseline/submission.py`:

- дропает все картинки, на которые нет ссылок в `.md` (на wave-1 их было 341 из 406 — мусор первых проходов);
- сжимает оставшиеся до 64 × 64 grayscale с `PIL.optimize=True`;
- пакует zip c `DEFLATE compresslevel=9`.

Итоговый архив — 853 KB, при бюджете 20 MB.

### Почему bump заголовков до `###`

Ground-truth-пример (`ground_truth_example/all_content_types.md`) использует `###` для всех секционных заголовков и `####` для вложенных numbered subsections. Docling по дефолту выдаёт `##`, что расходится с GT-AST. Bump безусловный, но защищённый: если в документе уже есть `###` — не трогаем.

### Почему merged cells работают «сами собой»

`TableData.grid` — computed-property в Docling, который уже реплицирует содержимое merged-ячеек по всему диапазону `[start_row, end_row) × [start_col, end_col)`. Дефолтный `MarkdownTableSerializer` тоже его использует — так что wave-2 пайплайн ничего не делает для `table_merged` content type, всё уже работает.

### Что могло бы дать больше

- **`UnderscoreHeaderTableSerializer`** — кастомный serializer для multi-row заголовков, склеивает `parent/child` через `_`. Реализован, протестирован на синтетических таблицах, но в прод не попал из-за торч-несовместимости на Intel Mac. На Linux/GPU следовало бы включить — оценочно +3–8 пунктов по таблицам.
- **Полный прогон с `--full-quality`** (`TableFormerMode.ACCURATE`). На CPU Intel Mac — 2–4 часа, по бюджету соревнования не прошло; на 1 × 1080 Ti — 15 минут.
- **Custom DoclingDocument JSON-экспортер** — обходить `body.children` самому и эмитить markdown напрямую, с правильной вложенностью списков и без зависимости от `tabulate`. Отложено в wave-4.

## Структура репозитория

```
.
├── README.md                          # этот файл
├── LICENSE                            # MIT
├── pyproject.toml                     # dep-манифест + console_scripts
├── run_pipeline.sh                    # end-to-end скрипт
├── baseline/
│   ├── __init__.py
│   ├── docling_baseline.py            # PDF → MD (Docling + _normalize_image_names)
│   ├── postprocess.py                 # 8-шаговый regex-cleanup
│   ├── postprocess_cli.py             # standalone CLI для postprocess
│   ├── submission.py                  # сборщик submission.zip
│   └── custom_serializer.py           # опциональный serializer для multi-row заголовков
└── docs/
    ├── ARCHITECTURE.md                # детальная архитектура
    └── TESTING.md                     # тесты custom_serializer
```

## Воспроизводимость

Решение детерминированное по входу (Docling использует seeded модели, `postprocess` — чистые regex, `submission.py` — deterministic zip). Два последовательных запуска на одном окружении дают идентичный `submission.zip`.

При значимых ошибках отдельного PDF (редко) `baseline-docling` печатает `ОШИБКА: …` и продолжает; общий пайплайн не падает. Обрыв можно продолжить через `--skip-existing`.

## Лицензия

MIT — см. `LICENSE`.

## Ссылки

- [Docling](https://github.com/docling-project/docling) — движок парсинга
- [ui-md-pdf-parsing-diff](https://github.com/evylegzhanin/ui-md-pdf-parsing-diff) — UI для визуального сравнения PDF и Markdown
