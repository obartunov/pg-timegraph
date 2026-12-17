# TRGM-FILTER-01: conservative query-only pg_trgm filter

## Итог

Эксперимент завершён как **немонотонная ревизия знания**, а не как демонстрация заранее желаемого результата.

- Валидный run: **846 runtime events**, observer errors отсутствуют.
- Предсказания: **6 `supported_in`, 2 `refuted_in`** из восьми зарегистрированных до runtime.
- Proof certificate: **`proved_under`** при явно записанных assumptions; это не универсальное доказательство Unicode correctness.
- Старые индексы: пути, размеры и SHA-256 всех шести relation files не изменились; `REINDEX` и inserts после построения не выполнялись.
- Независимый verifier: **`valid=true`**, 23 проверки, 124 Evidence, 27 commits.
- Полный regression suite: **109/109 тестов**.
- Final graph head: `a69614667874c17b80c34cddd4489a1e0b0024f4a25688ed15f8f95615bfb873`.
- В графе сохранены **10 failed attempts** и все ревизии harness/observer/evaluator. Invalid observations не поддерживают semantic Assessments.

Это guided patch evaluation на известных baseline failures, не blind Discovery и не open-world generalization.

## 1. Что изменяет patch

Patch добавляет session GUC `pg_trgm.experimental_filter_mode`:

- `base` — прежнее поведение patched extension;
- `fallback` — для LIKE, ILIKE, regex, regex-icase и equality удаляет query-only trigram filter;
- `safe_ascii` — только для case-sensitive LIKE сохраняет trigrams, полностью состоящие из `[a-z0-9]`; остальные covered strategies и недоказанный syntax переводит в full fallback.

GIN fallback возвращает `nentries=0` и `GIN_SEARCH_MODE_ALL`. GiST fallback возвращает `true` с `recheck=true`. Stored transform, index format и существующие index bytes не меняются.

Similarity, word similarity, strict word similarity и KNN не изменяются и не получают новых correctness claims.

Build identity:

- baseline `postgres`: `ad9cd070a49f496f60c5dc11a51c13a75e6a61603c9b22ab430518889355f56d`;
- patched `postgres`: тот же SHA-256;
- baseline `pg_trgm.so`: `791fef221410c1c44d1ff2c1e4eddd9cd5b48577ff90383cba628d1661f94b18`;
- patched `pg_trgm.so`: `7d6cdf045a01e60f6e63bf5b3e9617b1e333fcaa7402c0c35d7d1a5a5848e9ff`;
- frozen patch: `36d2096324b452b53dbf7848a552b498bf7729d2f13b9b08cf7bcbffe332a073`.

## 2. Correctness на старом индексе

Sequential scan служит внешним SQL oracle. Candidate stream измерен отдельно через exact `scanGetItem` TIDs, а heap recheck — через `Rows Removed by Index Recheck`.

| Предикат | Sequential | Baseline GIN/GiST | Fallback GIN/GiST |
|---|---:|---:|---:|
| `s LIKE '%postgres%'` | `[2,3,4]` | `[2,3,4]` | `[2,3,4]` |
| `s LIKE '%ΟΔΟΣ%'` | `[0,1,3,4,6]` | `[0]` | `[0,1,3,4,6]` |
| `s LIKE '%ΟΔΟΣ%postgres%'` | `[3,4]` | `[]` | `[3,4]` |
| `s ~ 'ΟΔΟΣ'` | `[0,1,3,4,6]` | `[1,3,4,6]` | `[0,1,3,4,6]` |
| Turkish `s ILIKE '%istanbul%'` | `[8,9]` | `[9]` | `[8,9]` |
| Nondeterministic `s = 'file'` | `[15,16,17]` | `[16,17]` | `[15,16,17]` |

Таким образом, full fallback устраняет зарегистрированные false negatives для всех covered strategies на обоих старых индексах. Его цена — полный candidate stream, а не улучшенная selectivity.

## 3. Candidate stream и heap recheck

### Full fallback

Для каждого из трёх LIKE-запросов GIN fallback дал все восемь exact candidate TIDs.

| Запрос | Candidates | Returned | Heap-recheck removed |
|---|---:|---:|---:|
| `%postgres%` | `[0,1,2,3,4,5,6,7]` | `[2,3,4]` | `[0,1,5,6,7]` |
| `%ΟΔΟΣ%` | `[0,1,2,3,4,5,6,7]` | `[0,1,3,4,6]` | `[2,5,7]` |
| `%ΟΔΟΣ%postgres%` | `[0,1,2,3,4,5,6,7]` | `[3,4]` | `[0,1,2,5,6,7]` |

Количество removed IDs совпало с `Rows Removed by Index Recheck` в каждом зарегистрированном случае. Planner cost, buffers и execution time сохранены как descriptive observations, но восьмистрочный dataset не является performance benchmark.

### `safe_ascii`: фактические наблюдения

| Запрос | `nentries` | GIN candidates | Returned | Removed |
|---|---:|---:|---:|---:|
| `%postgres%` | 6 | `[2,3,4]` | `[2,3,4]` | `[]` |
| `%ΟΔΟΣ%` | 0 / ALL | все 8 | `[0,1,3,4,6]` | `[2,5,7]` |
| `%ΟΔΟΣ%postgres%` | 6 | `[2,3,4]` | `[3,4]` | `[2]` |

SQL correctness сохранена. Более того, candidate set оказался меньше ошибочно зарегистрированного ожидания; это не false negative, потому что final IDs совпали с sequential oracle.

## 4. Две сохранённые refutation

### 4.1. `safe-ascii-is-correct-and-selective` — `refuted_in`

Frozen oracle ожидал candidates `[2,3,4,5,6]` и heap-recheck removals `[5,6]` для `%postgres%`.

Но строка `postgrres` содержит только пять из шести retained trigrams:

- присутствуют `pos`, `ost`, `stg`, `tgr`, `res`;
- отсутствует `gre`.

Следовательно, строки 5 и 6 не обязаны попадать в candidate stream. Наблюденные candidates `[2,3,4]` согласуются с necessity proof, а зарегистрированный candidate oracle ошибочен. Prediction не переписано после наблюдения и остаётся `refuted_in`.

### 4.2. `boolean-alternative-is-a-valid-narrow-witness` — `refuted_in`

Witness был записан как case-sensitive conjunction:

```sql
s LIKE '%ΟΔΟΣ%'
AND s LIKE '%οδο%'
AND (s LIKE '%δος%' OR s LIKE '%δοσ%')
```

На зарегистрированных строках uppercase `ΟΔΟΣ` и lowercase `οδο` не могут одновременно удовлетворять такому case-sensitive predicate. Sequential результат сам равен `[]`; `BitmapOr` в плане отсутствует. Поэтому witness не проверяет intended conservative alternative.

Любой исправленный Boolean witness требует новой preregistration. Post-hoc diagnostics не заменяют исходное prediction.

## 5. Proof boundary

Certificate доказывает ограниченную импликацию:

`P(s,q,c)=TRUE ⇒ relaxed F′(q,T(s)) допускает строку к heap recheck`.

Для `safe_ascii` каждый retained trigram состоит из lowercase ASCII/digits и целиком находится внутри обязательного literal fragment. Удаление остальных keys ослабляет conjunction. Для GIN это верно и для main-index streams, и для pending-list boolean path; при нуле keys явно используется `GIN_SEARCH_MODE_ALL`. Для GiST пустой filter становится `true/recheck=true`.

Не доказываются:

- necessity исходного полного Unicode filter;
- arbitrary collations, Unicode versions и pattern syntax;
- uppercase ASCII, `_` и escape — они специально падают в full fallback;
- similarity/KNN correctness;
- universal open-world correctness будущих revisions.

## 6. Syntax и similarity controls

`%POSTGRES%`, `%post_res%` и `%post\_res%` в `safe_ascii` дали `nentries=0` и `GIN_SEARCH_MODE_ALL`.

Similarity `s % 'postgres'` вернула одинаковые sequential и GIN IDs во всех режимах. Extracted keys patched `base`, `fallback` и `safe_ascii` совпали. Patch inspection не обнаружил добавленных изменений similarity extraction или bounds. Это контроль незатронутости, не новое доказательство similarity semantics.

## 7. TimeGraph и failed history

Preregistration содержала ноль Observations и восемь frozen predictions. Final `KnowledgeVersion k2` включает:

- шесть `supported_in`;
- две `refuted_in`;
- один bounded `proved_under` для certificate;
- два явно post-hoc diagnostic Assessments, не замаскированных под predictions.

Сохранены build failure, setup/path failures, invalid summary projection, postmaster lifecycle failures, varlena decoder failure, repeated-attach failure и две evaluator projection failures. Полные invalid runs с observations не используются как semantic support.

Полный graph export, proof, patch и independent verification прилагаются отдельными файлами. Ничего не отправлялось в PostgreSQL community.
