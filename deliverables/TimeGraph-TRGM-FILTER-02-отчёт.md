# TRGM-FILTER-02: collation guard, counterexample и ревизия certificate

## Итог

Corrective FILTER-02 завершён. Его задачей было не подтвердить FILTER-01 любой ценой, а проверить найденный Yoda counterexample, сузить область certificate и сохранить всю историю ошибок.

- Валидный run: **1182 runtime events**, observer errors отсутствуют.
- Preregistered predictions: **8 `supported_in`, 0 `refuted_in`** после зарегистрированного исправления evaluator representation.
- Общий FILTER-01 certificate: новый Assessment **`refuted_in`** для nondeterministic LIKE. Прежний `proved_under` в k2 не удалён и не переписан.
- Суженный FILTER-02 certificate: **`proved_under`** только для UTF8, deterministic collation, case-sensitive LIKE и зарегистрированных ограничений pattern/keys.
- Старые индексы: пути, размеры и SHA-256 всех четырёх relation files не изменились; `REINDEX` и inserts после построения не выполнялись.
- Loaded images: baseline/v1/v2 различены по `/proc/<backend>/maps`; получено шесть records для baseline/v1/v2 × двух баз.
- Независимый verifier: **`valid=true`**, 27 проверок, 195 Evidence, 46 commits; mismatched и missing files отсутствуют.
- Полный regression suite: **119/119 тестов**.
- Final graph head: `434436e48ae3b3b2220f523a2f2f9de892694804752dd350ccf053f1afe5eff1`.
- В новом этапе сохранены **4 failed attempts**: три acquisition failures и одна ошибка интерпретации Evidence. Invalid runs не поддерживают semantic Assessments.

Это known-counterexample correction и guided patch evaluation, не blind Discovery и не automatic open-world generalization. Письма и patch в community не отправлялись.

## 1. Центральный counterexample

В базе с ICU nondeterministic collation зарегистрированы три строки:

| ID | Значение |
|---:|---|
| 15 | `ﬁle` |
| 16 | `FILE` |
| 17 | `file` |

Для `s LIKE '%file%'` sequential scan возвращает `[15,16,17]`.

| Execution | Extracted entries | Exact GIN candidates | Returned IDs | Результат |
|---|---:|---|---|---|
| FILTER-01 v1 `safe_ascii` | 2: `fil`, `ile` | `[16,17]` | `[16,17]` | строка 15 потеряна до heap recheck |
| FILTER-02 v2 `safe_ascii` | 0, `GIN_SEARCH_MODE_ALL` | `[15,16,17]` | `[15,16,17]` | полный fallback восстанавливает результат |

У v1 candidate stream содержит только два TID; строка 15 не просто удаляется heap recheck — она вообще не становится candidate. Именно поэтому counterexample относится к candidate-generation obligation, а не к статистике callback-вызовов.

У v2 GiST callbacks имеют `result=true/recheck=true`, GIN использует ALL mode, а `Rows Removed by Index Recheck` для этой query равен нулю. Полнота здесь получена ценой полного candidate stream, а не утверждением о хорошей selectivity.

## 2. Что именно отозвано и что доказано заново

FILTER-01 опирался на импликацию:

`true case-sensitive LIKE ⇒ literal fragment присутствует в исходных байтах`.

Для nondeterministic collation она ложна: `ﬁle LIKE '%file%'` истинно, хотя stored trigram representation строки `ﬁle` не содержит ASCII keys `fil` и `ile`. Следовательно, общий selective certificate FILTER-01 получает новый `refuted_in`.

Новый KnowledgeVersion k3 не изменяет старые объекты. В графе одновременно доступны:

1. исторический Assessment FILTER-01 k2 со статусом `proved_under`;
2. новый Assessment того же general claim со статусом `refuted_in` в counterexample scope;
3. новый narrowed claim FILTER-02 со статусом `proved_under`.

Суженная selective область требует одновременно:

- case-sensitive LIKE;
- UTF8;
- deterministic collation;
- отсутствия uppercase ASCII, `_` и backslash в pattern;
- retained keys только из `[a-z0-9]`, полученные из mandatory literal fragments;
- неизменного stored transform и обязательного heap recheck.

Nondeterministic или unknown context использует full fallback. ILIKE, regex, regex-icase и equality не получают selective retention. Similarity и KNN не изменяются.

## 3. Deterministic selective path

Для старых main GIN/GiST indexes v2 сохраняет sequential SQL results:

| Query | Safe entries | Exact GIN candidates | Removed by recheck | Returned IDs |
|---|---:|---|---|---|
| `s LIKE '%postgres%'` | 6 | `[2,3,4,18]` | `[18]` | `[2,3,4]` |
| `s LIKE '%ΟΔΟΣ%'` | 0, ALL | все 9 IDs | `[2,5,7,18]` | `[0,1,3,4,6]` |
| `s LIKE '%ΟΔΟΣ%postgres%'` | 6 | `[2,3,4,18]` | `[2,18]` | `[3,4]` |

GIN и GiST final IDs совпадают с sequential IDs во всех трёх случаях. Candidate stream, returned rows и heap removals измерены раздельно; совпадение final IDs не подменяет проверку механизма.

Full fallback на expanded rows также подтверждён: для трёх main queries GIN candidates содержат все девять IDs, для nondeterministic query — `[15,16,17]`, а removals совпадают с `Rows Removed by Index Recheck`.

## 4. `res-postgre`: настоящий false-positive control

Строка 18 содержит `res-postgre`, но не substring `postgres`. Её `show_trgm` representation содержит все шесть internal query keys:

`pos`, `ost`, `stg`, `tgr`, `gre`, `res`.

Поэтому строка проходит ASCII index filter, входит в exact candidates `[2,3,4,18]` и удаляется heap recheck как `[18]`. Для mixed query она также входит в candidates и удаляется вместе со строкой 2.

Этот control различает потерю order/word-boundary information и ошибочное предположение о присутствии отдельного trigram. В отличие от `postgrres`, здесь все шесть keys действительно присутствуют.

## 5. Sigma-условие в index space

Для трёх fragments `%οδο%`, `%δος%`, `%δοσ%` base `gin_extract_query_trgm` возвращает по одному key. Их packed values переведены в форму `0x%06x` и сопоставлены с `show_trgm(s)` arrays.

Условие:

`οδο ∈ T(s) AND (δος ∈ T(s) OR δοσ ∈ T(s))`

выбирает ровно `[0,1,3,4,6]`, то есть sequential IDs для `s LIKE '%ΟΔΟΣ%'` на зарегистрированном workload.

Case-sensitive SQL LIKE conjunction над исходным текстом не использовался. Результат является index-space witness, а не универсальным Unicode closure algorithm и не новой index path. Unknown OR-branch по-прежнему нельзя просто удалить.

## 6. LoadedImage и PhysicalIndexState

Все indexes построены unmodified baseline `pg_trgm.so`. После clean fast shutdown relation files захешированы, затем запущен тот же `postgres` executable на том же data directory.

Baseline, v1 и v2 загружаются в отдельных persistent backends через `dynamic_library_path`; фактический library path подтверждён через `/proc/<backend>/maps`. Между v1 и v2 нет restart/recovery, REINDEX или post-build inserts.

Binary identities:

- `postgres`: `ad9cd070a49f496f60c5dc11a51c13a75e6a61603c9b22ab430518889355f56d`;
- baseline `pg_trgm.so`: `791fef221410c1c44d1ff2c1e4eddd9cd5b48577ff90383cba628d1661f94b18`;
- v1 `pg_trgm.so`: `7d6cdf045a01e60f6e63bf5b3e9617b1e333fcaa7402c0c35d7d1a5a5848e9ff`;
- v2 `pg_trgm.so`: `1ec13a5582bfd66ab2851737ba370c2373aeccc4e5fc888a9587ca1517495d18`;
- v2 patch: `03ccfe32a2c455866d938d9e8d5dc5785761362f6f4de5d4d0d2fd3d6135c906`.

PhysicalIndexState и DataDistribution зарегистрированы как dependencies оценок. Все четыре before/after snapshots совпадают по relative path, size и SHA-256.

## 7. Similarity control

Для `s % 'postgres'` final IDs остаются `[2,3,4,5,6,18]` во всех baseline/v1/v2 modes и совпадают с sequential IDs. Extracted GIN keys не меняются между patched base/fallback/safe_ascii и base reference.

Это только negative control на зарегистрированном workload. Никакого нового similarity/KNN correctness claim не добавлено.

## 8. Сохранённые failures

### Acquisition failures

1. **collect-v1:** Python environment не содержал Frida. До instrumented patched queries run остановлен; semantic use отсутствует.
2. **collect-v2:** persistent log reopen завершился `ENOENT`, а ранний cleanup обнаружил неинициализированный `close_sessions`.
3. **collect-v3:** postmaster успешно стартовал, но persistent log reopen повторно вернул `ENOENT`. Защита `postmaster.pid` сохранила live cluster; он был остановлен вручную. Рабочие run logs перенесены в локальный каталог с последующим Evidence archiving.

Все три run имеют `valid=false`, сохранены как invalid Observations и не входят в `supported_by` semantic Assessments.

### Ошибка интерпретации Evidence

Первый evaluator сравнивал packed ASCII key `0x677265` со строкой `gre` в `show_trgm`. Это дало ложный `refuted_in` для `res-postgre`, хотя candidates `[2,3,4,18]` и heap removal `[18]` уже были наблюдены правильно.

Первичная evaluation сохранена без переписывания. Evaluator v2 декодирует printable ASCII keys перед сравнением, сохраняя hexadecimal form в diagnostics. Predictions, oracles, protocol и observer не изменялись. Исправление зарегистрировано как EvaluatorRevision и отдельный post-hoc diagnostic, а не замаскировано под новое preregistered prediction.

## 9. Что это даёт TimeGraph

FILTER-02 различает пять разных объектов, которые нельзя свести к одному «тест прошёл»:

1. **BuildArtifact** — какие baseline/v1/v2 binaries существуют.
2. **LoadedImage** — какой library реально загружен в конкретный backend.
3. **PhysicalIndexState/DataDistribution** — на каком старом состоянии проверяется trajectory.
4. **Observation/StateEstimate/Assessment** — что наблюдено, какая локальная оценка выведена и каков epistemic status claim.
5. **KnowledgeVersion** — как новый counterexample отзывает старый вывод без удаления истории.

Отдельно сохранены failure planes: acquisition failure, ошибка evaluator representation и ошибка области proof certificate. Это позволяет не принимать failed instrumentation за semantic refutation и не принимать исправленную интерпретацию за изменение prediction после observation.

## 10. Границы результата

- Trace ограничен зарегистрированными symbols, backends и workloads; это не whole-system tracing.
- Fixed small tables не являются production selectivity benchmark.
- `supported_in` относится к exact loaded images, old-index state и frozen workload.
- `proved_under` относится к source-level algebra при явных assumptions, а не к arbitrary Unicode/collation coverage.
- Sigma witness не является общим Unicode refinement algorithm.
- Similarity/KNN остаются вне change.
- `automatic_open_world_discovery=false`.
- Слепой Discovery и frequency-switch experiment в этом этапе не начинались.
