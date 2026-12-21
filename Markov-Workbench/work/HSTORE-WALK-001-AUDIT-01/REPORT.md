# HSTORE-WALK-001 · аудит предметного контура TimeGraph

Дата: 21 декабря 2026 года. Автор: Kimi.

Авторитетная база: `obartunov/pg-timegraph`, ветка `work/markov-workbench`, commit `bd59a2648567d487af514e6db9f31bc730d0904b`.

Это аудит существующей реализации, а не MW-004 и не новый предметный движок. Код исследовательских движков не изменялся. PostgreSQL в этой сессии не запускался; новых наблюдений PostgreSQL нет. Проверенные вызовы и decisive response fields находятся в `TimeGraph-HSTORE-WALK-001-evidence-summary.json` рядом с отчётом; полные неурезанные ответы приложены к сессии отдельно.

## 1. Короткий вывод

Через восстановленный Research API и UI уже можно исследовать **узкий конечный срез HSTORE-WALK-001**: кандидатов, допустимые миры, недостаточность наблюдения, точный ответ при добавлении строк и обязательства передачи/перепроверки. Это живой вызов исходного Python-движка MW-001, а не чтение заранее записанного ответа.

Сквозного предметного цикла TimeGraph пока нет:

```text
SQL → возбуждение полного PGKG → guards и альтернативы → PredictionBundle
    → запуск PostgreSQL → наблюдаемая траектория → сравнение
    → пересмотр знания / ChangeSet
```

Из этой цепочки сейчас доступны только проверенный статический фрагмент PGKG отдельным скриптом и конечная модель MW-001 через общий API. Между ними нет автоматического перехода, а runtime и ChangeSet в Research API отсутствуют.

## 2. Что именно восстановлено и проверено

Восстановлены HANDOFF, STATE, HYPOTHESES, эссе «TimeGraph: траектории, обязательства и осознанное изменение PostgreSQL», HSTORE-WALK-001 и RESEARCH-WORKBENCH-01.

Проверки этой сессии:

- snapshot Workbench: SHA-256 `04d40748493cfa9f29de609ea7f646f2b5bbe19ee676f75bbb109fada84441e9`;
- `sha256sum -c SHA256SUMS` в HSTORE-WALK-001: PASS;
- повторный `python3 walk.py` и `cmp results.json rerun.json`: PASS;
- `npm ci`, `npm run lint`, `npm run check`, `npm run build`: PASS;
- production `/api/research/health`: HTTP 200, `VALID`;
- live conformance: 49/49 PASS;
- браузер: custom Query, Graph, Worlds, State, Source, Evidence, Timeline и Selection; 0 console errors;
- `npm test`: exit 1, `No test files found`; прежний долг автоматических тестов сохранён;
- MySQL в площадке отсутствует, поэтому SavedResearch в этой сессии не повторялся. `session.create` вернул HTTP 500; это ограничение текущей проверки, а не доказательство отсутствия реализации.

## 3. Статусы операций раздела 3

| Операция | Статус | Что доказано и где граница |
|---|---|---|
| A. Определить возможные пути без PostgreSQL | **PARTIAL** | `Markov-Workbench/reference/HSTORE-WALK-001/walk.py` выполняет настоящий обход фиксированного PGKG и проверяет выбранные рёбра. Research API возвращает только фиксированный семиузловой excerpt. Автоматического выбора пути из SQL и полного обхода через API нет. |
| A. Показать условия ветвления | **PARTIAL** | Guard косвенного вызова `IndexAmRoutine … GIN` есть в `MW-001/graph.py` и raw result. В canonical `GraphEdge` нет payload/guard, поэтому UI Selection показывает только `MANUAL`. Guards планировщика не построены. |
| A. Определить затрагиваемые структуры | **PARTIAL** | В excerpt есть функции, файлы и строки; семантический каталог содержит operator/opclass/strategy/recheck. Полного списка затрагиваемых структур запроса нет. |
| A. Определить ресурсы | **NO_CAPABILITY** | Buffers, pins, locks, latches, memory, WAL и другие ресурсы этим HSTORE API не вычисляются. |
| A. Показать возникающие и выполняемые обязательства | **PARTIAL** | Для конечной модели MW-001 проверено: transfer/recheck/result, OPEN/SATISFIED/VIOLATED/CEASED и сроки. Это не вывод обязательств обходом графа кода. |
| A. Построить предполагаемую траекторию | **PARTIAL** | Есть стадии formed → delivered → checked → emitted и их проекции. Нет предсказания исполнительной траектории PostgreSQL по PGKG. |
| A. Определить недостающее знание | **PARTIAL** | Недостаточность наблюдения проверена отлично: alternatives, два мира, next measurement, minimality/sufficiency. Структурный gap до `hstore_contains` сохраняется в raw, но не становится содержательным UNKNOWN представления. |
| B. Зарегистрировать предсказание до исполнения | **NO_CAPABILITY** | `predict` возвращает `UNKNOWN / NO_CAPABILITY`. Generic `research.snapshot` внутри SavedResearch не является предметным PredictionBundle и не связывает прогноз с RunID. |
| B. Выполнить PostgreSQL и получить наблюдаемую траекторию | **NO_CAPABILITY** | `run.start` отсутствует; каталог не содержит PostgreSQL runner. Сохранённые B02/TG evidence в Workbench не подключены как live observation. |
| B. Сравнить predicted/observed | **NO_CAPABILITY** | `first_divergence` и trajectory comparison для MW-001 отсутствуют. `MW-002.compare` сравнивает версии знания в другой конечной модели, не прогноз с запуском PostgreSQL. |
| B. Показать непроверенные обязательства и недостаточность наблюдения runtime | **NO_CAPABILITY** | Модель умеет UNKNOWN, но нет наблюдения PostgreSQL и observation coverage, к которым её применить. |
| C. Изменить вход и предсказать различие | **PARTIAL** | Ручная смена JSON в MW-001 проверена: исходные строки дают `{2}`, переставленные — `{1}`; postings и кандидаты остаются `{1,2}`. Автоматического intervention/counterfactual API нет. |
| C. Проверить различие исполнением | **NO_CAPABILITY** | Нет runner и связанного predicted/observed comparison. |
| D. ChangeSet, затронутый подграф и recheck obligations | **NO_CAPABILITY** | `code.apply`, `impact`, `recheck_set`, `knowledge.revise` отсутствуют в общем API. |
| D. Diff графов и траекторий до/после патча | **NO_CAPABILITY** | Diff view существует, но HSTORE не производит comparison. Существующий K-only/B02 материал не представлен как ChangeSet. |

## 4. Реальные вызовы API

Endpoint в проверке: `POST http://127.0.0.1:3102/api/research`.

### 4.1 Кандидаты без строк

Сокращённый вызов; полный `args.input` сохранён в evidence:

```json
{
  "op": "project",
  "args": {
    "experiment": "MW-001",
    "input": {"projection": "HSTORE-WALK-001 projection; rows=[]", "question": {"name": "expected"}}
  },
  "actor": "human"
}
```

Ответ:

```json
{
  "status": "VALID",
  "origin": "SIMULATED",
  "answer": [1, 2],
  "raw.world_count": 4,
  "hashes.result": "4aeef621dacdd53925133b91eab5732aacaabd1696b449370e9b1c4c3179cc09"
}
```

### 4.2 Окончательный ответ без строк

Тот же projection, вопрос заменён на `{"name":"matches"}`:

```json
{
  "status": "UNKNOWN",
  "reason": "INSUFFICIENT_OBSERVATION",
  "origin": "SIMULATED",
  "alternatives": [[], [1], [2], [1, 2]],
  "next": {"kind": "cell", "id": 1, "key": "a"},
  "world_count": 4
}
```

Два witness worlds действительно имеют одинаковые предъявленные postings и разные ответы: `[]` и `[2]`. Это содержательный UNKNOWN, а не отказ алгоритма.

### 4.3 Добавление строк и управляемое различие

```text
rows = [(1,a=1,b=2), (2,a=2,b=1)] → VALID [2]
rows = [(1,a=2,b=1), (2,a=1,b=2)] → VALID [1]
```

Оба результата получены отдельными живыми вызовами движка. Это конечная модель, не наблюдение PostgreSQL.

### 4.4 План и обязательство

```text
question = plan                  → UNKNOWN / NO_RULE
point=2, formed=delivered={1,2},
question = recheck(row 1, state) → VALID OPEN
```

Для recheck возвращены trigger, deadline=4, release и basis. Отрицательный предикат и нарушение обязательства не смешиваются.

### 4.5 Отсутствующие операции

Все вызовы вернули HTTP 200 и структурированный результат:

```text
activate         UNKNOWN / NO_CAPABILITY
graph.open       UNKNOWN / NO_CAPABILITY
predict          UNKNOWN / NO_CAPABILITY
run.start        UNKNOWN / NO_CAPABILITY
code.apply       UNKNOWN / NO_CAPABILITY
impact           UNKNOWN / NO_CAPABILITY
state_at         UNKNOWN / NO_CAPABILITY
obligations      UNKNOWN / NO_CAPABILITY
first_divergence UNKNOWN / NO_CAPABILITY
recheck_set      UNKNOWN / NO_CAPABILITY
knowledge.revise UNKNOWN / NO_CAPABILITY
```

`experiment: "HSTORE-WALK-001"` отклонён как MALFORMED: dispatcher принимает только MW-001, MW-002, MW-003, MW-003a.

### 4.6 Сохранение вида

```text
view.save → VALID, sha256 e8b522754ce48db715ba103a1a1656c0767d138a8c6261a5e319b2ce8852f2d3
view.open → VALID, answer [1,2], cursor 0
```

Это сохранение/повтор модельного view. Полный journal restore в пустой store по-прежнему не реализован.

## 5. API, UI и две траектории

| Возможность | Статус | Граница |
|---|---|---|
| Единый `{op,args,actor}` REST API | **IMPLEMENTED AND VERIFIED** | Browser и Python/CLI используют один dispatcher; проверено live для четырёх конечных моделей. |
| Graph, Timeline, Worlds, State, Diff, Source, Evidence, Raw | **IMPLEMENTED AND VERIFIED** | Представления порождаются из CanonicalResult; предметный HSTORE UI не рисовался. Diff для HSTORE пуст, потому что нет comparison. |
| Собственные входы пользователя | **PARTIAL** | Query принимает JSON внутри схемы MW-001; произвольные schema/SQL/GUC/state/workload не поддержаны. |
| Selection узла, ребра, мира, события, source и obligation | **PARTIAL** | Selection работает, но guard ребра и исходный текст недоступны; cursor не вычисляет state_at. |
| Сохранение и повторное открытие model view | **IMPLEMENTED AND VERIFIED** | `view.save/view.open` прошли live round-trip. |
| SavedResearch, human/Slonik actors и branches | **IMPLEMENTED BUT UNVERIFIED** | Реализация есть; прежний REPORT описывает MySQL-проверку, но в этой сессии MySQL отсутствует и round-trip не повторён. |
| Полный journal restore в пустой store | **PARTIAL** | Import открывает результат, но не восстанавливает commits, parents и branch heads. |
| Траектория системы и траектория исследователя | **PARTIAL** | CanonicalResult и append-only ResearchSession разделены в контракте; настоящей PostgreSQL system trajectory через API нет. |

Проверено в production без предметных изменений frontend:

- custom JSON Query проходит через тот же Research API;
- UNKNOWN и INSUFFICIENT_OBSERVATION видны;
- Worlds показывает два witness worlds;
- Evidence показывает EXHAUSTIVE_DERIVATION, правило, observations, next, minimality и counts;
- Graph поддерживает Selection узла и ребра;
- State показывает obligations, Selection раскрывает recheck-1 OPEN;
- Source показывает ссылку, revision и digest;
- Timeline двигает Selection/cursor;
- Canonical pack импортируется в те же универсальные представления.

Ограничения:

1. Selection ребра не содержит guard и call-site, хотя они есть в исходном raw graph.
2. Source не загружает исходный фрагмент по path/line.
3. Timeline не вызывает `state_at`: после перехода к более раннему событию State и obligations не меняются.
4. Семиузловой excerpt не является траекторией; изолированный `hstore_contains` и gap нельзя содержательно исследовать как UNKNOWN переход.
5. Пользователь может менять только JSON узкой модели, а не задавать произвольные schema, SQL, effective GUC, системное состояние и workload.

## 6. Происхождение результатов

| Слой | Что используется на самом деле |
|---|---|
| Настоящий структурный вывод | `walk.py`: BFS/пути/проверка рёбер фиксированного PGKG; `graph.py`: проверка digests, прямых рёбер, ручного indirect site и semantic catalog. Source snapshot `f03a0f8`, binary SHA-256 сохранён. |
| Конечная модель | `MW-001/model.py`: перебор совместимых документов, событий и окончаний; вывод обязательств и QREF. В текущем descriptor это названо SIMULATED. |
| Симуляция | Вход MW-001 с `projection.source="simulation"`; никакого процесса PostgreSQL нет. |
| SYMBOLIC / FINITE_MODEL | Другие descriptor MW-002…003a; не являются наблюдением HSTORE. |
| Наблюдение PostgreSQL | В этой сессии отсутствует. Старые B02/TG материалы лежат в репозитории, но audited API их не вызывал. |
| Replay / повтор | `walk.py` повторно вычислен и сравнён с results.json; conformance повторно вызывает engines и сверяет hashes. `view.open` пересчитывает сохранённый view. Canonical import только открывает сохранённый результат. |

### Два дефекта provenance

1. Тот же самый модельный вход с заменой `projection.source` на `"observation"` возвращает `origin: "OBSERVED"`. Это лишь декларация клиента. До runtime-этапа нужен ObservationEnvelope с RunID, build/loaded image, collector, coverage и evidence references; иначе UI будет показывать OBSERVED без наблюдения PostgreSQL.
2. `noCapability()` присваивает `origin: "REPLAY"` даже операциям `predict`, `run.start` и `code.apply`. У ошибки возможности нет траектории REPLAY. Origin должен быть отдельным от метода вывода и допускать NOT_APPLICABLE.

Дополнительно желательно разделить **происхождение входа/траектории** и **метод вывода**: exhaustive finite derivation не должно смешиваться с OBSERVED/SIMULATED как одной строкой.

## 7. Ссылки на реализацию

Исходники восстановлены из checkpoint snapshot; ниже пути от корня репозитория и строки этой ревизии:

- `Markov-Workbench/work/RESEARCH-WORKBENCH-01/api/research/service.ts:9-20,152-181` — whitelist экспериментов и dispatcher;
- `.../api/research/engine.ts:9-20,103-151` — live Python adapters и timeouts;
- `.../api/research/normalize.ts:203-245,264-329` — canonical graph/result и NO_CAPABILITY;
- `.../contracts/research.ts:115-120` — GraphEdge без guard/payload;
- `.../src/components/research/ResearchTimeline.tsx:18-33` — cursor меняет только Selection;
- `.../src/components/research/CanonicalViews.tsx:125-170` — Selection Inspector;
- `Markov-Workbench/work/MW-001/graph.py:1-49` — checked structural excerpt и gap;
- `Markov-Workbench/work/MW-001/model.py:58-115,145-194` — область модели и перебор миров;
- `Markov-Workbench/reference/HSTORE-WALK-001/walk.py` — исходный структурный анализ.

## 8. Минимальный план устранения пробелов

### Шаг 1 · соединить уже существующие предметные результаты

Не писать новый движок. Зарегистрировать `HSTORE-WALK-001` как descriptor над существующими `walk.py` и MW-001:

- `open`: immutable inputs, source revision, coverage и digests;
- `graph.walk`: существующий structural walk, с явными selected/manual/unknown edges;
- `project`: существующая конечная модель для вопросов о кандидатах, ответе и обязательствах;
- сохранить guards, call-site payload, source excerpts и structural gaps в canonical result.

Это адаптация и представление существующих данных, не новый искусственный пример.

### Шаг 2 · один узкий runtime vertical slice

Только для HSTORE-WALK-001-R01:

- `prediction.register`: immutable PredictionBundle до запуска;
- `run.start`: один воспроизводимый SQL scenario на зафиксированной сборке;
- ObservationEnvelope: RunID, source/build/loaded module, effective GUC, DB state, collector coverage;
- наблюдение SQL result и `EXPLAIN (ANALYZE, BUFFERS, SETTINGS)`;
- `compare`: только объявленные наблюдаемые категории; функции GIN и obligations без probes остаются UNVERIFIED/UNKNOWN.

Нельзя считать SQL result доказательством пути или исполнения обязательств.

### Шаг 3 · управляемый контраст

Выполнить два мира из раздела 9 и сохранить predicted/observed comparison. Только после этого решать, какой probe нужен для внутренней траектории GIN.

### Шаг 4 · ChangeSet позже

Взять существующий K-only patch в отдельной `temp/...` ветке. До исполнения зафиксировать affected subgraph и recheck obligations. Для B02 обязательны состояние базы, поколение индекса и loaded library identity; diff исходников сам по себе недостаточен.

Полный journal restore, blind-контроль, независимое ревью и отсутствующий unit-test suite остаются открытыми обязательствами Workbench, но не превращаются автоматически в следующий этап. Для добавляемого vertical slice нужны только его проверки.

## 9. Следующий конкретный эксперимент · HSTORE-WALK-001-R01

### Вопрос

Изменится ли наблюдаемый ответ при перестановке документов между id, если модельная проекция индексных признаков остаётся неизменной, и какая часть предсказанной траектории действительно наблюдается PostgreSQL?

### Два мира

Используются две независимо инициализированные базы, а не UPDATE существующего индекса:

```text
W0: id=1 → a=1,b=2; id=2 → a=2,b=1
W1: id=1 → a=2,b=1; id=2 → a=1,b=2
```

Запрос и DDL — из HSTORE-WALK-001. `fastupdate=off`, один snapshot, нет concurrency и LIMIT. Effective GUC и loaded hstore module фиксируются наблюдением, а не предполагаются.

### PredictionBundle до исполнения

| Утверждение | W0 | W1 | Происхождение |
|---|---|---|---|
| Модельные postings | одинаковые | одинаковые | FINITE_MODEL / assumption до независимой проверки |
| Ожидаемые кандидаты | `{1,2}` | `{1,2}` | FINITE_MODEL |
| Точный SQL answer | `{2}` | `{1}` | FINITE_MODEL |
| Выбор плана | UNKNOWN | UNKNOWN | NO_RULE |
| Bitmap branch | две recheck obligations | две recheck obligations | conditional model, не runtime prediction |
| Внутренние вызовы GIN | UNKNOWN без probes | UNKNOWN без probes | UNVERIFIED_COVERAGE |

Row labels не отождествляются с физическими TID. Совпадение логической token projection не утверждает побайтовое или физическое совпадение индексов.

### Исполнение и oracle

Для каждого мира:

1. Проверить source/build/loaded module identity. Несовпадение с baseline — VERSION_MISMATCH, а не отрицательный результат модели.
2. Сохранить effective GUC и начальное состояние.
3. Выполнить `EXPLAIN (ANALYZE, BUFFERS, SETTINGS)` и SELECT.
4. Независимо установить точный ответ на heap rows и подтвердить, что oracle-run действительно не использовал исследуемый GIN path. `enable_seqscan=off` или другое GUC само по себе не доказывает выбранный план.
5. Сравнить результат и только реально наблюденные plan nodes/rows/recheck counters.

### Критерии вывода

- Ответ W0 `{2}`, W1 `{1}` подтверждает чувствительность модели к heap values в этом scope.
- Одинаковый правильный ответ не подтверждает предсказанный путь.
- Если выбран Seq Scan, bitmap-ветвь остаётся UNVERIFIED, а не опровергнутой.
- Если выбран Bitmap Heap Scan, совпадение ограничено наблюдённым планом и recheck counters; внутренние вызовы и судьба каждого obligation без probes остаются UNKNOWN.
- Несовпадение ответа при подтверждённых guards опровергает модель в этом scope и требует пересмотра знания.
- Отсутствие события в неполном observation не считается отсутствием события.

## 10. Запрос Teodor · статус OPEN

В этом контуре нет канала вызова отдельного независимого агента Teodor. Собственный разбор Kimi не подписывается его именем. Независимая экспертиза остаётся OPEN.

Teodor предлагается искать контрпримеры к следующим утверждениям:

1. SQL answer и EXPLAIN якобы подтверждают внутреннюю GIN trajectory — это неверно без probes.
2. Per-row `formed/delivered/checked` конечной модели якобы имеют однозначные runtime объекты — нужна идентичность call-site, scan, candidate и row version.
3. `enable_seqscan=off` якобы создаёт отрицательный контроль плана — GUC не запрещает Seq Scan категорически, нужен observed plan.
4. Перестановка документов якобы сохраняет физический индекс — проверять только логическую token projection либо измерять реальные postings; TID не отождествлять с id.
5. `source="observation"` якобы доказывает наблюдение — требуется независимый ObservationEnvelope.
6. Успешная перепроверка всех доставленных кандидатов якобы доказывает полноту — пропущенный кандидат остаётся контрпримером.

## 11. Неизменённые ограничения

MW-004 не начат. Исходные движки не переписаны. Новых искусственных примеров нет. UNKNOWN не скрыт. OBSERVED/SIMULATED/SYMBOLIC/FINITE_MODEL/REPLAY в отчёте разделены по фактическому происхождению. Git merge в main не выполнялся. Открытые обязательства Workbench сохранены.
