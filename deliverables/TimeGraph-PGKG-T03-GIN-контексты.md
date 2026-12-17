# PGKG-T03: полнота контекстов GIN

**Статус:** scoped pass для пяти зафиксированных workload и одной точной сборки. Все семь preregistered predictions получили `supported_in`. Это не whole-system proof и не слепой Discovery.

## 1. Что проверялось

T02 установил, что интерпретация `gin_trgm_triconsistent` зависит от caller/source/TID context. T03 проверил перенос этого знания на четыре ранее непокрытых механизма:

1. pending list через `fastupdate`;
2. page-level lossy precheck;
3. адаптацию `boolConsistent` ↔ `triConsistent` через GIN shims;
4. составные scan keys и их финальную AND-композицию.

До runtime observations были зафиксированы:

- `protocol.json` с семью predictions и machine-readable oracles;
- observer contract: raw values, caller, wrapper path, phase, TID, scan-entry flags;
- неизменный T02 extractor `callback-context-contrast-v1`, SHA-256 `1a0aaffacda9d0b25800047fd20f91fa374a2d2a2505a0be0f5446261c8c13e5`;
- отсутствие обоих ожидаемых candidate ID в pre-extraction graph;
- нулевое число T03 runtime observations.

Сборка воспроизведена точно:

- source commit `58aecdd064c5f156e04e96c3fa4074f4ae3e19ca`;
- tree `fda5de69a9ee760a2313489de4d15f39859de567`;
- `postgres`: `ad9cd070a49f496f60c5dc11a51c13a75e6a61603c9b22ab430518889355f56d`;
- `pg_trgm.so`: `791fef221410c1c44d1ff2c1e4eddd9cd5b48577ff90383cba628d1661f94b18`.

## 2. Pending list — отдельная heap-row траектория

Pending list сканируется до main index. Для каждой pending heap row сначала `collectMatchesForHeapRow` заполняет `entryRes`, затем `scanPendingInsert` вызывает `boolConsistentFn`.

В workload были:

- ID 0 в main index: `postgres`;
- pending ID 1: `postgresql`;
- pending ID 2: `post`;
- pending ID 3: `other`;
- predicate: `s LIKE '%postgres%'`.

Наблюдения на обычном `gin_trgm_ops`:

| ID | Путь | Результат |
|---|---|---|
| 0 | main-index `gin_trgm_triconsistent`, exact candidate | кандидат |
| 1 | pending `directBoolConsistentFn → gin_trgm_consistent` | boolean `true` |
| 2 | pending `directBoolConsistentFn → gin_trgm_consistent` | boolean `false` |
| 3 | `collectMatchesForHeapRow` | отсеян до consistency callback |

Следовательно, отсутствие consistency callback для ID 3 означает ранний prefilter, а не вызов с verdict `false`. Это ещё один случай, где нельзя восстанавливать semantic action только по отсутствию события.

## 3. `shimBoolConsistentFn`: MAYBE существует на границе wrapper

Для catalog-only custom opclass `t03_tri_only_ops` была убрана support function 4 (`boolConsistent`), а native `triConsistent` сохранён. Исходный код PostgreSQL и `pg_trgm` не менялся.

Pending observations:

| Pending ID | `gin_trgm_triconsistent` | `shimBoolConsistentFn` | `recheckCurItem` |
|---|---:|---:|---:|
| 1 | `GIN_MAYBE=2` | boolean `true` | `true` |
| 2 | `GIN_FALSE=0` | boolean `false` | `false` |

Это подтверждает source-level правило: `GIN_MAYBE` превращается в boolean inclusion именно в shim, с обязательным recheck. Сам extension callback не возвращает boolean `true` для ID 1. Raw callback и wrapper result должны храниться как разные уровни evidence.

## 4. `shimTriConsistentFn`: исходный MAYBE и подставленные комбинации

Для `t03_bool_only_ops` была оставлена boolean support function 4 и убрана native function 6. Main-index GIN поэтому использовал `shimTriConsistentFn`.

Observer зафиксировал:

- два scan-organization wrapper enter с исходным `GIN_MAYBE` и `tid=null`;
- два exact-candidate wrapper enter;
- 16 внутренних `gin_trgm_consistent` вызовов для одного wrapper — полный перебор четырёх MAYBE inputs;
- только `0/1` во внутренних boolean callbacks;
- wrapper path `shimTriConsistentFn → directBoolConsistentFn → gin_trgm_consistent`.

Здесь недостаточно записать только внутренний callback. Он видит уже подставленную комбинацию, а не исходный `entryRes`. Обратная подмена тоже неверна: исходный MAYBE wrapper нельзя приписать каждому внутреннему bool-вызову.

## 5. Lossy page: precheck относится к странице, не к документу

Обычный `pg_trgm` не запрашивает partial-match entries. Поэтому lossy был исследован на реальном встроенном `tsvector_ops`:

- 20 000 документов `post<id>`;
- prefix query `to_tsquery('simple','post:*')`;
- `work_mem=64kB`;
- bitmap index scan без parallel workers.

Результаты sequential и GIN scans совпали: 20 000 строк.

Runtime evidence:

- **519** `gin_tsquery_triconsistent` events в фазе `candidate_lossy_precheck`;
- callsite `ginget.c:1201`, отдельный от финального `keyGetItem` callsite `1249`;
- raw input `[2]`;
- TID вида `(block,65535)`, `lossy_page=true`, `exact=false`;
- **519** последующих lossy `keyGetItem` results с `curItemMatches=true` и `recheckCurItem=true`.

Пример: `(0,65535)`, `(3,65535)`, `(6,65535)`. Это page identity, а не exact row identity. Значение MAYBE здесь описывает неопределённость posting stream для страницы и ведёт к heap-page recheck.

### Negative control для `pg_trgm`

В стандартных `gin_trgm_ops` workloads наблюдены 10 scan entries, все с `isPartialMatch=false`; lossy-precheck events не возникли. Это узкое утверждение о наблюденном exact-entry механизме, а не доказательство невозможности lossy для любого `pg_trgm` scan или любого opclass.

## 6. Составной predicate: два scan keys, затем AND

Для:

```sql
s LIKE '%post%' AND s LIKE '%gres%'
```

наблюдены:

- два разных `GinScanKey` при `startScanKey`;
- те же два key pointer в candidate callbacks;
- отдельная финальная композиция в `scanGetItem`;
- итоговый exact item, соответствующий ID 0 (`postgres`).

Per-key consistency не является результатом всего SQL predicate. Финальная AND-композиция находится на следующем уровне траектории.

## 7. Перенос неизменного extractor

Один и тот же T02 extractor был применён без редактирования:

- T01 bool-only trace: `insufficient_evidence`;
- T03 enriched trace: ровно два candidate.

### Перенесённое обязательство

`obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1`

Интерпретация `entryRes` и verdict требует caller/source context; MAYBE не является document presence.

### Новое обязательство под тем же правилом

`obligation:pgkg-t02:callback-context:shimTriConsistentFn:v1`

Тот же контраст scan organization ↔ exact candidate обнаружен на wrapper boundary. Candidate отсутствовал в pre-extraction graph.

Negative controls сработали: `gin_trgm_consistent`, `gin_tsquery_triconsistent` и `shimBoolConsistentFn` не удовлетворили frozen rule. Это guided closed-world extraction, а не автономный open-world Discovery.

## 8. Failed attempts и repairs

Сохранены четыре failed attempt:

1. unprivileged `apt` не смог обновить системные lists; parser tools установлены в локальный root;
2. Bison не нашёл `m4sugar.m4`; исправлен `BISON_PKGDATADIR`, SHA сборки затем совпал;
3. summary-файл preregistration не сохранился на persistent mount; индекс восстановлен из проверенного graph и pre-export без semantic changes;
4. observer v1 прочитал полный return register через `toInt32()` и получил мусор в старших байтах C `bool=false`.

Четвёртый дефект первоначально создал ложный `refuted_in` для pending shim. Весь run объявлен invalid и сохранён, включая trace и erroneous evaluation. Observer v2 читает младший байт возврата. Predictions и extractor не менялись; полный runtime run повторён. Invalid observation не поддерживает ни один Assessment.

## 9. Machine verification

- frozen predictions: **7/7 `supported_in`**;
- SQL oracles: все совпали;
- valid runtime events: **56 025**;
- regression tests: **101/101**;
- independent verifier: **`valid=true`**;
- Evidence objects: **70**, все SHA-256 перепроверены;
- graph: **20 commits, 111 objects, 128 relations**;
- final head: `bcfb11be21bbf8aef16369e10412e92eec372a2804e6169dcecb72dd71bc2602`;
- KnowledgeVersion `knowledge:pgkg-t03:k2` superseding `k1`.

## 10. Следствие для TRGM-FILTER-01

Минимальный correctness contour для фильтра должен включать:

1. main-index required/additional organization и candidate sourcing;
2. pending `boolConsistentFn`, включая prefilter до callback;
3. native tri и boolean fallback semantics;
4. page-level recheck там, где opclass допускает lossy streams;
5. отдельные scan keys и финальную композицию;
6. heap recheck как исправление false positives, но не false negatives.

Практический вывод: менять только boolean `check` или только return одного `triConsistent` недостаточно. Доказательство `P(s,q,c) ⇒ F(q,T(s))` должно покрывать как происхождение candidate TID, так и все пути, по которым строка может быть отброшена до heap recheck.

Следующий шаг по принятому порядку — **TRGM-FILTER-01**. Слепой Discovery остаётся отдельным экспериментом на новом материале.
