# PGKG-B02 Semantic obligations — hstore

## Статус

**STATIC PASS / RUNTIME UNKNOWN.**

Построен source-backed семантический слой, расширен TG-003 и реализован graph-driven анализ изменения `gin_extract_hstore`. Это не результат выполнения изменённого PostgreSQL: сборка, запуск сервера, чтение старого физического индекса и построение нового индекса не выполнялись.

- SourceRevision: `f03a0f879631d2e310f01d9bf0016d5298f4dbe0`.
- Tree: `79964f928d4cd217b96d90185543fd7f690691b3`.
- Патч: `gin-extract-hstore-k-only.patch`.
- `git apply --check`: успешно на точном archived source.
- Изменение: stored extraction сохраняет только `K`-entries и удаляет `V`/`N`.
- Runtime Evidence 000e–000h: недоступны; статус `unknown_in`.
- `automatic_open_world_discovery=false`.
- Новые точки инструментирования и изменения native recorder: отсутствуют.
- Письмо или патч в PostgreSQL community не отправлялись.

## 1. Что добавлено в PGKG

### Идентичности функций

| Функция | Роль |
|---|---|
| `gin_extract_hstore` | Создаёт baseline stored entries: `K` для ключа и `V` или `N` для значения каждой пары. |
| `gin_extract_hstore_query` | Для `@>` вызывает `gin_extract_hstore`; для `?`, `?|`, `?&` непосредственно создаёт только `K`-entries. |
| `gin_consistent_hstore` | Интерпретирует strategy-specific check array и устанавливает `recheck`. |
| `hs_contains` | Legacy C compatibility wrapper, созданный `HSTORE_POLLUTE`; вызывает `hstore_contains`. |
| `hstore_contains` | Точный heap oracle: ключ, NULL flag, длина и bytewise equality значения. |

`hs_contains` не заменяет `hstore_contains` в design history. Между ними записаны `alias_of` и `calls`, а не `supersedes`.

### Семантические отношения

Добавлены и сохранены в TimeGraph:

- `requires`;
- `guarantees`;
- `produces`;
- `interprets`;
- `preserves`;
- `justified_by`;
- `refuted_by`;
- `supersedes`.

Дополнительно используются `calls` и `alias_of`: без них shared producer и legacy wrapper были бы описаны неточно.

### Расширение TG-003

- Все 22 848 исходных nodes сохранены в прежних позициях.
- Все 121 172 исходных structural edges сохранены без переименования и добавления другого происхождения.
- `gingetbitmap` сохранил node index `473`.
- Добавлены пять hstore nodes с индексами 22 848–22 852.
- `gin_extract_hstore` получил node index `22848`.
- Добавлены три file identities и одна group identity.
- Итоговый граф содержит 22 853 nodes и 1 139 files.
- Два source-derived structural call edge хранятся в отдельном extension layer.
- Semantic relations не смешаны с исходными libclang edges.
- Runtime edges и runtime observations в расширении отсутствуют.

Исходный TG-003 binary hash остаётся provenance исходного графа. Он не используется как доказательство загрузки hstore в исполненный backend.

## 2. Ответы harness на изменение `gin_extract_hstore`

### 2.1. Какие операции затронуты

Затронуты все четыре операции, потому что все читают изменённую stored representation:

| Операция | Strategy | Характер влияния |
|---|---:|---|
| `@>` | 7 | Меняются stored и query representations. |
| `?` | 9 | Меняется только общая stored representation; query extraction остаётся K-only. |
| `?|` | 10 | Меняется только общая stored representation; query extraction остаётся K-only. |
| `?&` | 11 | Меняется только общая stored representation; query extraction остаётся K-only. |

Критический путь найден через relation `produces` с `via_function`:

```text
gin_extract_hstore_query
  -- strategy 7 / DirectFunctionCall2 -->
gin_extract_hstore
  -- produces -->
K/V/N -> K-only
```

Следовательно, утверждение «stored extraction стал K-only, а contains-query extraction остался K/V/N» противоречит точному исходному тексту.

### 2.2. Совместимы ли ранее построенные индексы

**Для чтения новым кодом — статически да, в узком смысле SQL completeness/correctness.**

Старый baseline GIN index содержит `K/V/N`. Новый `@>` query требует только `K`; key operations по-прежнему требуют только `K`. Все необходимые новые query entries уже присутствуют в старом stored representation. Дополнительные старые `V/N` не обязаны участвовать в новом query.

При этом:

- fresh K-only index также статически сохраняет SQL correctness;
- REINDEX не нужен для корректности чтения старого индекса новым кодом;
- SQL results старого и rebuilt index ожидаются эквивалентными по source semantics;
- entry multisets **не эквивалентны**;
- candidate sets для `@>` **не эквивалентны**;
- фактическая binary/on-disk совместимость и выполнение старого физического индекса остаются runtime-unknown.

Это не общее заявление о совместимости любых GIN indexes или любых версий PostgreSQL.

### 2.3. Какие гарантии полноты требуют повторной проверки

Повторно проверяются:

1. `obl:contains-completeness` — каждая TRUE-строка `@>` должна достичь heap recheck;
2. `obl:exists-completeness` — сохранение необходимого `K` для `?`;
3. `obl:exists-any-completeness` — OR-семантика и обработка NULL elements для `?|`;
4. `obl:exists-all-completeness` — AND-семантика и empty ALL-mode для `?&`;
5. `obl:contains-recheck` — точность восстанавливается исходным SQL predicate;
6. `obl:old-index-read` — полнота чтения baseline-built index;
7. `obl:rebuild-sql-equivalence` — одинаковые SQL results до и после rebuild.

Для зарегистрированного патча все эти статические reassessments имеют `supported_in`. Их runtime status остаётся `unknown_in`.

Selectivity вынесена отдельно. У `@>` удаление `V/N` ослабляет necessary index condition: baseline candidates являются подмножеством K-only candidates для той же логической модели. Это не гарантирует строгий рост на каждом запросе, но допускает дополнительные candidates и heap rechecks.

### 2.4. Где необходим recheck

| Операция | `recheck` после изменения | Причина |
|---|---|---|
| `@>` | **обязателен** | GIN не сохраняет key-value correspondence и pairing SQL NULL со значением. Точный oracle — `hstore_contains`. |
| `?` | не требуется | Default-mode K candidate гарантирует наличие ключа. |
| `?|` | не требуется | Достаточно одного соответствующего K posting stream. |
| `?&` | не требуется | Проверяются все K entries; пустой список сохраняет ALL-mode vacuous truth. |

Empty `@>` сохраняет `GIN_SEARCH_MODE_ALL`; `recheck=true` остаётся безусловным для strategy 7.

### 2.5. Какие контрпримеры и regression tests применимы

Зарегистрированы шесть controls:

1. **Cross-association:** `a=>x,b=>y @> a=>y` — candidate possible, SQL FALSE; обосновывает heap recheck.
2. **Same-pair TRUE:** `a=>x @> a=>x` — TRUE и в baseline, и в K-only; отклоняет ошибочный draft false-negative oracle.
3. **Wrong value:** `a=>x @> a=>y` — baseline может отклонить через отсутствие `V(y)`, K-only допускает через `K(a)`, heap обязан отклонить; демонстрирует потерю selectivity.
4. **NULL versus text:** `a=>"NULL" @> a=>NULL` — SQL FALSE; K-only теряет baseline `V/N` filter, но не heap semantics.
5. **Empty contains:** `''::hstore @> ''::hstore` — TRUE через ALL в обоих представлениях.
6. **Key-only boundaries:** `?`, `?|`, `?&`, empty exists-all и NULL-array controls.

Применимы существующие `hstore.sql`/`hstore.out` anchors:

- `@>`: строки 287–294, 299–301, 309–311, 320–322, 330–332;
- `?`: 302, 314, 327, 336;
- `?|`: 303, 314, 327, 337;
- `?&`: 304, 314, 327, 337.

Дополнительный `hstore-k-only-regression.sql` описывает old-index и fresh-index сценарии. Его статус — `designed_not_executed`; он не является runtime Evidence.

### 2.6. Каких знаний не хватает

`unknown_in`:

- сами файлы и результаты 000e, 000f, 000g, 000h;
- changed build artifact и LoadedImage;
- SQL results и candidates на baseline-built physical index под changed code;
- SQL results, candidates и rechecks на fresh K-only index;
- количественные index-size, candidate-count, recheck-count и performance effects.

Недоступность файлов не означает, что эксперименты не выполнялись. Файлы не заменены mocked evidence. Если они появятся, их следует импортировать как отдельные Evidence с новыми Observation/Assessment, не переписывая source-level analysis.

Новые точки инструментирования не оправданы: не показана пара неразличимых наблюдаемых PostgreSQL trajectories с разными семантическими ответами. Текущее противоречие разрешается source-level producer relation.

## 3. Три проекции истории

### Execution history

- PostgreSQL executions: отсутствуют.
- Harness execution: только статический graph/source analysis.
- Runtime observations созданы: 0.
- 000e–000h: `unknown_in`.

### Object history

- SourceRevision и пять SourceFunction identities.
- Baseline и changed RepresentationVersions.
- Baseline-built и fresh-K-only index states обозначены только как design states.
- Они не зарегистрированы как PhysicalIndexState.

### Design history

- Ошибочный catalog v1 сохранён как failed design attempt без semantic support.
- Corrected catalog v2 заменяет его только в design history через `supersedes`.
- K-only ChangeSet и patch applicability зафиксированы.
- Новый KnowledgeVersion `knowledge:pgkg-b02-semantic:k2` supersede-ит `k1`, не удаляя прежние assessments.
- Ошибочный K-only false-negative claim получил новый `refuted_in` assessment.

## 4. Сохранённые ошибки harness

Сохранены два failed analyzer runs:

1. `analyzer-v1-q5-keyerror` — неправильное поле при построении regression anchors;
2. `analyzer-v2-reindex-check-negation` — обратное условие в self-check REINDEX.

Для второго сбоя сохранены все записанные outputs. Оба run имеют `semantic_support=false` и не использованы как PostgreSQL runtime Evidence. Исправления не меняли protocol, patch, semantic catalog или preregistered claims.

## 5. Проверка

- Независимый verifier: **38/38 checks**, `valid=true`.
- Evidence rehash: **30/30**, missing и mismatched отсутствуют.
- TimeGraph hash chain: **16 commits**, valid.
- Graph head: `584d5adb6ef70419ebc37e4993846064851f3527db4656346c9a862803780a66`.
- TimeGraph: 92 objects, 99 relations, 2 KnowledgeVersions, 3 HistoryProjections.
- Regression suite: **130/130 tests**, включая 11 новых B02-Semantic tests.
- Negative control: удаление shared-producer relation в синтетической копии catalog действительно приводит к обнаружению fresh-index false negative. Это проверка непустоты analyzer, не Evidence о PostgreSQL.

## 6. Граница результата

Доказан не общий принцип совместимости GIN, а узкий вывод для точного source snapshot и зарегистрированного K-only patch:

> При совместном изменении stored и `@>` query extraction через общий producer K-only сохраняет необходимые entries и heap recheck. Старый K/V/N index является superset для новых queries. Основной ожидаемый дефект — более слабая `@>` фильтрация, а не false negative.

Все runtime обобщения остаются за пределами сертификата.
