# Архитектура решения

## Схема пайплайна

```
                                 ┌────────────────────────┐
                                 │  dataset/public/pdfs/  │
                                 │  document_001.pdf …    │
                                 │  document_100.pdf      │
                                 └───────────┬────────────┘
                                             │
                      ┌──────────────────────▼──────────────────────┐
                      │         baseline-docling (main loop)        │
                      │                                             │
                      │  1. PdfPipelineOptions                      │
                      │     (OCR on/off, TableFormer FAST/ACCURATE, │
                      │      images_scale, accelerator)             │
                      │  2. DocumentConverter.convert(pdf) → DoclingDocument │
                      │  3. doc.save_as_markdown(..., REFERENCED)   │
                      │     → temp/<stem>.md + temp/images/*.png    │
                      │  4. _normalize_image_names                  │
                      │     image_<idx>_<hash>.png → doc_<N>_image_<K>.png │
                      │     + перезапись ссылок в md                │
                      │  5. postprocess.run(text)  ◄── 8 проходов   │
                      │  6. write output_dir/<stem>.md              │
                      └──────────────────────┬──────────────────────┘
                                             │
                          ┌──────────────────▼──────────────────┐
                          │       baseline-submit (zip)         │
                          │  1. собрать set ссылок из all .md   │
                          │  2. дропнуть неиспользуемые images/ │
                          │  3. _shrink_png на оставшихся       │
                          │     (64×64, grayscale, optimized)   │
                          │  4. ZIP_DEFLATED compresslevel=9    │
                          └──────────────────┬──────────────────┘
                                             │
                                 ┌───────────▼────────────┐
                                 │      submission.zip    │
                                 │   100 .md + 406 .png   │
                                 │       ~0.85 MB         │
                                 └────────────────────────┘
```

## Ключевые модули

### `baseline/docling_baseline.py`

Обёртка над Docling с двумя pre-import side-effect'ами, которые **обязаны**
исполняться до первого `import docling`:

1. `_apply_device_from_argv()` парсит `--device` вручную и выставляет
   `DOCLING_DEVICE` — без этого Docling инициализирует устройство до
   того, как `argparse` успел разобрать флаг.
2. `_patch_cv2_set_num_threads()` — monkey-patch на `opencv-python-headless`,
   у которого нет `cv2.setNumThreads`; TableFormer зовёт безусловно и без
   патча падает на init.

Основная функция `convert_pdf` детерминирована по входу и не зависит от
`output_dir`'а — при прерывании можно продолжить через `--skip-existing`.

### `baseline/postprocess.py`

Чистый stdlib (regex). Никаких ML-моделей, LLM-ов или внешних сервисов —
правила подобраны по корпусному скану вывода Docling на 100-документном
датасете.

Все 8 проходов — pure `str → str`, собраны в кортеж `_PIPELINE`,
`run()` просто свёртывает. Порядок важен:

| Пример проблемы                       | Ранний шаг видит  | Поздний видит             |
|----------------------------------------|-------------------|---------------------------|
| `&amp;` → `&`                          | `&amp;`           | `&`                       |
| `| ЧЕРНОВИК Спорт   возбуждение |`    | `| ЧЕРН...Спорт  возб.. |`| `| Спорт возбуждение |`   |
| `| 8284    |       7473 |`             | padded            | `| 8284 | 7473 |`         |
| `| standardiz ation |`                 | split             | `| standardization |`     |
| `## Глава - Новая`                     | `## Глава - …`    | `### Глава — Новая`       |
| `Рис. 3 Госполь…`, `Рис. 3. Господь…` | оба              | только `Рис. 3. Господь…` |

### `baseline/submission.py`

Упаковщик. Работает только на файловой системе + `PIL.Image`, не
зависит от Docling. Один нетривиальный момент — `_collect_referenced_images`
сканирует все `.md` и делает set ссылок; всё, что НЕ в set'е, в архив не
попадает (на 100-документном корпусе это 341 файл из 406, оставшиеся
после `_normalize_image_names` от предыдущих прогонов).

### `baseline/custom_serializer.py` — опционально

Подкласс `MarkdownTableSerializer` для multi-row заголовков. По
умолчанию не подключен. Чтобы включить — в `convert_pdf` заменить
блок `save_as_markdown(...)` на:

```python
from docling_core.transforms.serializer.markdown import (
    MarkdownDocSerializer, MarkdownParams,
)
from baseline.custom_serializer import UnderscoreHeaderTableSerializer

new_doc = doc._make_copy_with_refmode(
    artifacts_dir=images_dir, image_mode=ImageRefMode.REFERENCED,
    page_no=None, reference_path=md_work.parent,
)
serializer = MarkdownDocSerializer(
    doc=new_doc,
    table_serializer=UnderscoreHeaderTableSerializer(),
    params=MarkdownParams(
        image_mode=ImageRefMode.REFERENCED,
        escape_underscores=False,  # !! ВАЖНО !! иначе parent_child сломается
    ),
)
text = serializer.serialize().text
```

## Решения, которые пришлось откатить

### Удаление картинок без подписи `Рис. N`

Task-спецификация говорит: для `rasterized_pdf`/`scan_image`/
`handwritten_ru`/`image_with_table` в GT нет ни `![image]`, ни
`Рис. N`, только OCR-текст. Реализация, удаляющая `![image]` без
`Рис.` в 4 строках ниже, **обвалила скор с 54.6 до 50.73**: Docling
систематически кладёт подпись через заголовок или на соседнюю
страницу для нормальных `image_plain`, и мы выжигали легитимные
картинки. Метрика картинок
`count_ratio = min(pred, gold)/max(pred, gold)` просадилась, так как
pred упал с 4.06/doc до 0.65/doc.

Функция `strip_orphan_figures` в wave-3 pipeline реализована и
доступна под флагом `aggressive=True` (см. прошлые версии), но в
дефолтный `_PIPELINE` не включена.

### Расширение suffix-allowlist до всего body-текста

Wave-3 эксперимент: вместо table-only rejoin'а применять ко всем
строкам + расширить allowlist до `ый/ая/ое/ть/ия/ие` и др. На
корпусном сравнении:

- wave-2 (table-only, narrow list): 54.6
- wave-3 (whole-doc, expanded list): 54.48

Потеря 0.12 — локализовали до case'а, когда bullet-char `·` в строке
`### · Text` демотируется в `- Text`. 9 таких строк по корпусу,
каждая ломает AST структуру заголовков. После отката (не трогать
level, только срезать `·`) регрессия не воспроизводилась, но
wave-3 в прод не ушёл — в репо оставлена wave-2 конфигурация как
подтверждённый максимум.

## Ресурсы

* CPU-only на Intel i9 (16 ядер): 100 PDF с `--full-quality` ≈ 2–3 часа.
* 1 × 1080 Ti: ≈ 15 минут.
* 2 × 1080 Ti (split + параллельно через `CUDA_VISIBLE_DEVICES`): ≈ 7 минут.
* Пики RAM: ~3 GB. VRAM: ~2 GB.

## Воспроизводимость

Пайплайн детерминированный по входу при заданном random seed у Docling
(дефолтный — фиксирован). Два последовательных запуска на одинаковом
окружении дают идентичный `submission.zip` (hashable проверен).
