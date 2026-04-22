# Тесты и проверки

## Smoke-тесты `postprocess.py`

Юнит-тестов нет (вся логика — regex над строками); верификация ведётся
точечными grep/python проверками на реальном корпусе вывода Docling.

### Критерии приёмки wave-2 пайплайна (100 PDF)

После прогона `baseline-postprocess --input-dir raw --output-dir clean`:

| Проверка                                 | Команда                                                   | Ожидание |
|------------------------------------------|-----------------------------------------------------------|----------|
| Standalone watermark-строк               | `grep -rcE "^(ЧЕРНОВИК|ОБРАЗЕЦ|DRAFT\|CONFIDENTIAL\|COPY)\s*$" clean/*.md`  | 0 |
| Inline watermark                         | `grep -rE "ЧЕРНОВИК\|ОБРАЗЕЦ" clean/*.md \| wc -l`            | 0 |
| Заголовки уровня 2                       | `grep -rE "^## [^#]" clean/*.md \| wc -l`                  | 0 |
| `![Image]` (должно быть lowercase)       | `grep -rc "!\[Image\]" clean/*.md`                         | 0 |
| HTML-entities                            | `grep -rE "&(amp\|quot\|lt\|gt\|nbsp);" clean/*.md \| wc -l` | 0 |
| Дубликаты `Рис. N` в одном документе     | python скрипт ниже                                        | 0 |
| Image link resolution                    | python скрипт ниже                                        | 100 % |

### Проверка дубликатов `Рис. N`

```python
import re, pathlib
dupes = 0
for p in sorted(pathlib.Path('clean').glob('document_*.md')):
    nums = [int(m.group(1)) for m in re.finditer(r'^Рис\.\s*(\d+)', p.read_text(encoding='utf-8'), re.M)]
    seen = set()
    for n in nums:
        if n in seen:
            print(p.name, 'dup', n); dupes += 1
        seen.add(n)
print('total:', dupes)   # ожидание: 0
```

### Проверка резолва ссылок на картинки

```python
import re, pathlib
root = pathlib.Path('clean')
total = missing = 0
for p in root.glob('*.md'):
    for m in re.finditer(r'!\[[^\]]*\]\(images/([^)\s]+)\)', p.read_text(encoding='utf-8')):
        total += 1
        if not (root / 'images' / m.group(1)).is_file():
            missing += 1
print(f'{total-missing}/{total} resolve')  # ожидание: 406/406
```

## Тесты `custom_serializer.py`

Юнит-тесты выполнялись на синтетических `DoclingDocument`; приводим три
ключевых сценария. Запустить можно через стандартный `python` в
окружении, где установлен `docling-core`:

### 1. Plain multi-row header

```python
from docling_core.types.doc import DoclingDocument
from docling_core.types.doc.document import TableCell, TableData
from docling_core.transforms.serializer.markdown import MarkdownDocSerializer, MarkdownParams
from baseline.custom_serializer import UnderscoreHeaderTableSerializer

doc = DoclingDocument(name="test")
cells = [
    TableCell(text="parent",  start_row_offset_idx=0, end_row_offset_idx=1,
              start_col_offset_idx=0, end_col_offset_idx=1, column_header=True),
    TableCell(text="parent",  start_row_offset_idx=0, end_row_offset_idx=1,
              start_col_offset_idx=1, end_col_offset_idx=2, column_header=True),
    TableCell(text="parent2", start_row_offset_idx=0, end_row_offset_idx=1,
              start_col_offset_idx=2, end_col_offset_idx=3, column_header=True),
    TableCell(text="a", start_row_offset_idx=1, end_row_offset_idx=2,
              start_col_offset_idx=0, end_col_offset_idx=1, column_header=True),
    TableCell(text="b", start_row_offset_idx=1, end_row_offset_idx=2,
              start_col_offset_idx=1, end_col_offset_idx=2, column_header=True),
    TableCell(text="c", start_row_offset_idx=1, end_row_offset_idx=2,
              start_col_offset_idx=2, end_col_offset_idx=3, column_header=True),
    TableCell(text="1", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=0, end_col_offset_idx=1),
    TableCell(text="2", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=1, end_col_offset_idx=2),
    TableCell(text="3", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=2, end_col_offset_idx=3),
]
doc.add_table(data=TableData(table_cells=cells, num_rows=3, num_cols=3))

ser = MarkdownDocSerializer(doc=doc, table_serializer=UnderscoreHeaderTableSerializer(),
                            params=MarkdownParams(escape_underscores=False))
print(ser.serialize().text)
```

Ожидаемый вывод:

```
| parent_a | parent_b | parent2_c |
| --- | --- | --- |
| 1 | 2 | 3 |
```

Дефолтный serializer вместо этого выдаст `| parent | parent | parent2 |` и
в теле `| a | b | c |` / `| 1 | 2 | 3 |`, т.е. второй header-ряд молча
станет data-row.

### 2. Col-spanning parent (формат GT)

```python
cells = [
    TableCell(text="health", start_row_offset_idx=0, end_row_offset_idx=1,
              start_col_offset_idx=0, end_col_offset_idx=2, col_span=2, column_header=True),
    TableCell(text="easy", start_row_offset_idx=0, end_row_offset_idx=1,
              start_col_offset_idx=2, end_col_offset_idx=3, column_header=True),
    TableCell(text="Q4α", start_row_offset_idx=1, end_row_offset_idx=2,
              start_col_offset_idx=0, end_col_offset_idx=1, column_header=True),
    TableCell(text="Q1α", start_row_offset_idx=1, end_row_offset_idx=2,
              start_col_offset_idx=1, end_col_offset_idx=2, column_header=True),
    TableCell(text="Q7",  start_row_offset_idx=1, end_row_offset_idx=2,
              start_col_offset_idx=2, end_col_offset_idx=3, column_header=True),
    TableCell(text="1", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=0, end_col_offset_idx=1),
    TableCell(text="2", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=1, end_col_offset_idx=2),
    TableCell(text="3", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=2, end_col_offset_idx=3),
]
```

Ожидаемый вывод — 1:1 формат GT:

```
| health_Q4α | health_Q1α | easy_Q7 |
| --- | --- | --- |
| 1 | 2 | 3 |
```

### 3. Merged-ячейка в теле (row_span=2)

```python
cells = [
    TableCell(text="H1", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1, column_header=True),
    TableCell(text="H2", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=1, end_col_offset_idx=2, column_header=True),
    TableCell(text="Multi-tiered firmware", start_row_offset_idx=1, end_row_offset_idx=3,
              start_col_offset_idx=0, end_col_offset_idx=1, row_span=2),
    TableCell(text="a", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=1, end_col_offset_idx=2),
    TableCell(text="b", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=1, end_col_offset_idx=2),
]
```

Ожидание — `Multi-tiered firmware` реплицируется:

```
| H1 | H2 |
| --- | --- |
| Multi-tiered firmware | a |
| Multi-tiered firmware | b |
```

(Это делает `TableData.grid` сам, мы просто используем готовую
матрицу.)
