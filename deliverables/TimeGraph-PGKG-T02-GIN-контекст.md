# PGKG-T02: контекст GIN callback и отзыв per-TID интерпретации

**17 декабря 2026 · продолжение PGKG-T01**

## 1. Вердикт

Замечание внешнего ревью подтвердилось полностью для проверенных пяти случаев.

T01 ошибочно:

1. преобразовывал каждый ненулевой байт `entryRes` в `true`;
2. смешивал `GIN_TRUE=1` и `GIN_MAYBE=2`;
3. приписывал вызов `startScanKey` потерянному документу, хотя у этого вызова нет TID;
4. считал отсутствие документа в candidate-phase его per-document `GIN_FALSE`.

Правильная формулировка сильнее и точнее:

> Во всех пяти проверенных случаях потерянный документ вообще не достигает candidate-phase `gin_trgm_triconsistent`. Первый `GIN_FALSE` относится к организации будущего скана и выбору required/additional entries, а не к heap tuple.

SQL-результаты T01, stored/query trigram sets, историческая граница `fb1a188…`, CF 6454 и REINDEX остаются в силе. Отозвана именно GIN-часть per-TID траекторий. GiST в T02 не переоценивался.

## 2. Почему исходные четыре `true` были артефактом observer

T01 содержал:

```javascript
for (let i = 0; i < nkeys; i++)
  values.push(check.add(i).readU8() !== 0);
```

При домене GIN:

```text
GIN_FALSE = 0
GIN_TRUE  = 1
GIN_MAYBE = 2
```

такая проекция теряет самое важное различие. Для nondeterministic equality T01 записал:

```text
[false,true,true,true,true] → false
```

T02 на том же source revision и бинарно идентичных `postgres`/`pg_trgm.so` наблюдал:

```text
startScanKey: [0,2,2,2,2], tid=null → GIN_FALSE
keyGetItem:   [1,1,1,1,1], ctid=(0,2), id=16 → GIN_MAYBE
keyGetItem:   [1,1,1,1,1], ctid=(0,3), id=17 → GIN_MAYBE
```

Для ID 15 candidate-phase вызова нет.

## 3. Различие пяти траекторий

Первый столбец карт ниже — **статический вывод** из наблюденных stored и query key sets. Он показывает, как выглядела бы проверка документа, если бы документ был представлен callback. Это не runtime observation.

| Случай | Derived key presence потерянного документа | Наблюденный `startScanKey` | Required key | Candidate-phase IDs |
|---|---:|---:|---|---:|
| sigma LIKE, теряется ID 1 | `[1,0]` | `[2,0]`, без TID | `δος` | `0` |
| sigma regex, теряется ID 0 | `[0,1]` | `[0,2]`, без TID | `δοσ` | `1` |
| Turkish ILIKE, теряется ID 8 | `[1,1,0,1,1,1]` | `[2,2,0,2,2,2]`, без TID | ASCII `ist` | `9` |
| nondet equality, теряется ID 15 | `[0,0,0,0,1]` | `[0,2,2,2,2]`, без TID | `"  f"` | `16,17` |
| nondet LIKE, теряется ID 15 | `[0,0]` | `[0,2]`, без TID | `fil` | `16,17` |

Во всех пяти сканах `startScanKey` завершил разбиение с `nrequired=1`; остальные query entries стали additional. Размеры и pointer identity разбиения наблюдались после возврата `startScanKey` и совпадали при candidate calls.

Required entries задают posting streams, из которых GIN может получить TID. Additional entries нужны для окончательного consistent-решения, но сами по себе не обязаны порождать кандидата. Поэтому потерянная строка может отсутствовать из потока кандидатов ещё до проверки конкретного документа.

## 4. Strategy 11: одна общая триграмма, а не четыре присутствующих

Query entries для `file`:

```text
"  f" = 0x202066
" fi" = 0x206669
"fil" = 0x66696c
"ile" = 0x696c65
"le " = 0x6c6520
```

Stored key `ﬁle` содержит только последний из этих пяти query keys. Поэтому derived per-document map:

```text
[0,0,0,0,1]
```

Но `startScanKey` выбрал `"  f"` как required entry. ID 15 не имеет этого required key, следовательно его TID не поступает в candidate stream. Карта `[0,0,0,0,1]` никогда не передаётся в `gin_trgm_triconsistent`.

Наблюденные `[0,2,2,2,2]` означают другое действие: GIN проверяет, можно ли оставшуюся часть entries считать additional. Для equality хотя бы один `GIN_FALSE` делает всё условие невозможным, поэтому разбиение останавливается после первого required entry.

## 5. Как регистрировался контекст

T02 сохранял:

- исходные `check_codes` как целые `0/1/2`, без boolean alias;
- числовой `result_code`;
- return address через `directTriConsistentFn`, а не только через `FunctionCall7Coll`;
- source function и `addr2line` location;
- фазу `scan_organization` или `candidate_exact_or_page`;
- `GinScanKeyData.curItem` и отображение `ctid → id`;
- `scanEntry`, `requiredEntries`, `additionalEntries` и их packed query keys.

Фактические callsites:

```text
startScanKey  ginget.c:569
keyGetItem    ginget.c:1249  — exact candidate call
```

Offsets структур были получены компиляцией `offsetof` против этой же ревизии, а не предположены вручную.

Scope ограничен fresh non-lossy main-index scans. Pending list, lossy-page precheck и другие consistent implementations не обобщаются из этого прогона.

## 6. Извлечение ранее незарегистрированного обязательства

### 6.1. Что было зарегистрировано заранее

До T02 runtime были заморожены predictions и extractor `callback-context-contrast-v1`. Проверка pre-extraction graph подтвердила отсутствие:

```text
obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1
```

### 6.2. Отрицательный контроль на T01

Тот же extractor на bool-only T01 traces вернул:

```text
status = insufficient_evidence
reason = missing lossless raw ternary values
candidates = []
```

Caller/source context в T01 также отсутствовал. Следовательно, старое Evidence недостаточно ни для восстановления `GIN_MAYBE`, ни для контекстной атрибуции callback.

### 6.3. Контраст на T02

На T02 extractor нашёл у одной функции два различных контекста:

- `startScanKey`: raw `2`, `tid=null`;
- `keyGetItem`: другой source location, exact TID.

Только после этого было зарегистрировано ObligationCandidate:

> Интерпретация `gin_trgm_triconsistent.entryRes` и его verdict требует caller/source context. `GIN_MAYBE=2` не является присутствием ключа в документе; scan organization не имеет document identity и не может быть представлена как per-TID rejection.

### 6.4. Кто сформулировал обязательство

Это **не автономный open-world Discovery**:

1. человек во внешнем ревью дал semantic seed — подозрение на `GIN_MAYBE` и `startScanKey`;
2. Kimi до T02 runtime сформулировал проверяемый контракт extractor;
3. harness поставил raw ternary/caller/TID observations;
4. extractor формализовал кандидата;
5. TimeGraph сохранил candidate, provenance и последующую Assessment.

Исходное T01-обязательство `P(s,q,c)=TRUE ⇒ F(q,T(s))` также не было автоматически открыто анализатором: оно было сформулировано Kimi из поставленной задачи и зарегистрировано в `preregister.py` до runtime. T02 показывает более ограниченный результат: **guided extraction нового контекстного обязательства из зарегистрированного контраста**.

## 7. Следствие для частичного ослабления фильтров

Для TRGM-FILTER-01 недостаточно изменить только булеву функцию над `check`. Нужно заново оценивать, какие entries станут required:

- удаление небезопасного required key меняет candidate sourcing;
- сохранение доказанно необходимого ASCII-фрагмента может оставить полезный required stream;
- additional keys могут улучшать отсечение, но не обязаны порождать TID;
- полный fallback соответствует отсутствию доказанно необходимых ключей, а не просто возврату `GIN_MAYBE` из одного callback.

Это поддерживает разделение Correctness, Selectivity и Expressiveness из ревью, но уже с учётом двух фаз GIN.

## 8. Проверка и сохранённая история

- Все 7 preregistered T02 predictions: `supported_in` в точных scope.
- Старая T01 per-TID интерпретация: `refuted_in` в новой KnowledgeVersion; прежняя история не удалена.
- Independent verifier: `valid=true`.
- Hash chain: 28 commits; graph head `edc4bd9270ffbd1920a87140472e916489dca027a322529756f0a9c7031ad176`.
- Graph: 127 objects, 130 relations.
- Evidence: 91 artifact; четыре старые версии восстановлены в content-addressed archive после обнаруженного reuse путей при resume.
- Failed setup/observer/analysis/packaging attempts: 12, сохранены отдельно и не приняты как semantic refutation.
- Полный suite: **94/94 теста**.
- Письма и патчи в community не отправлялись.
