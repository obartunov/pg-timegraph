# Query Timegraph — Query Workload Specification v1

3 декабря 2026 г. • TG-006 • Проект спецификации для проверки и развития

## 0. Цель и решение

Нам нужен инструмент массовой генерации, поиска и повторного использования проверенных наблюдений о PostgreSQL для обучения Slonik и работы Slonik Harness. Timegraph представляет конкретное исполнение в пространстве версионного PGKG. Обязательства ядра связывают наблюдения с архитектурной семантикой. Индексы выбираем по запросам потребителей этих знаний, с учётом их стоимости при непрерывном пополнении корпуса.

Существуют два разных workload: **W-exec** (SQL, исполняемый в экспериментальном PostgreSQL) и **W-knowledge** (поиск по графу, истории, событиям, экспериментам и свидетельствам). Настоящая спецификация описывает W-knowledge. W-exec определяет распределения данных для него; это отдельный эксперимент. Не оптимизируем только точечный поиск по `(version, feature)`.

TG-006 — specification + scoped correctness check. Новые индексы, новые трассы ядра, масштабный benchmark и обучение Slonik здесь не реализованы. Не менять существующие ветки JSONB/VR и протоколы R0–R8/RCP. Производственные патчи — вне задачи.

## 1. Установленная база

Источники: `AI_for_Open_Source_and_Back_v5_1.md` (§13–15), техническое приложение v5.2; `Query-Timegraph-STATE-TG-002.md`, `...TG-003.md`, `...TG-004.md`, `...TG-005.md`. Июньские документы определили общий trace identity, динамические рёбра, Timegraph, Heatgraph и append-only evidence. TG-002 подтвердил ценность семантических наблюдений при одинаковой форме графа вызовов. TG-003 связал их с точной версией исходного графа. TG-004 проверил раздельную идентичность версий и графов. TG-005 проверил компактные проекции структурного графа и простых postings.

В наличии два исходных графа: 19beta1 (`89eafad297a9b01ad77cfc1ab93a433e0af894b0`) и 20devel (`f03a0f8`, проверенный kit). Это beta и development snapshot, а не два финальных релиза. Runtime evidence есть только для второго. Между реальными снимками не установлен Git DAG; часть межверсионных соответствий — кандидаты. Полного графа семантических обязательств, всех путей ядра и всех вариантов сборок нет.

Реальный маленький корпус TG-004, проверенный заново в TG-006 (12 записей исполнения, из них 10 агрегатных случаев с module-level trace, 2 UPDATE-сценария):

| Показатель | Всего | На трассу: min / median / max |
|---|---:|---:|
| Уникальные typed postings | 111 | 1 / 10 / 11 |
| Позиционные postings | 244 | 1 / 22,5 / 30 |
| Joined events | 168 | 1 / 15,5 / 20 |

15 различных ключей `(graph_id, kind, feature)`. 36 наблюдавшихся indirect kernel→module вызовов, 36 module→body вызовов, 36 локальных проверок перехода, 56 ассоциаций с фазами, четыре выборочных окна ожидания. Десять агрегатных случаев содержат 180 сырых событий, в т.ч. ENTER/EXIT, которые не все представлены в joined projection. Не считать 168 полным числом событий или 10 типизированных postings представительной плотностью всего PostgreSQL.

TG-005 сравнивал 2 999 250 membership postings для 1 млн synthetic trace_id, 32 искусственных version buckets и 4096 признаков. Этот benchmark не моделирует события, порядок, зависимости, семантические состояния, различия релизов, смешанное чтение/запись и реальный skew. Результаты годятся как baseline для Q01/Q02-подобного membership, но не как основание выбора архитектуры. Native postings 6,75 МБ — размер проекции membership; SQL baseline включает heap и индексы, поэтому это разные уровни хранения.

## 2. Потребители и их рабочие циклы

**Harness (H).** На входе задача разработчика, точная ревизия, гипотеза. На выходе небольшой reviewable evidence package, противоположные примеры, границы применимости, возможный следующий эксперимент. Чаще всего нужен составной запрос: контекст функции → обязательства → подтверждающие/опровергающие наблюдения → пробелы. Требуется provenance, а не просто ранжированный список текста.

**Генератор экспериментов (G).** Сначала оценивает покрытие и распределение наблюдений, затем выбирает SQL family, fixture/config, версию и контролируемый вариант реализации. Новизна — новое свидетельство о поведении или обязательстве, а не новый timestamp/trace_id. Нельзя автоматически считать отсутствие события ошибкой или доказательством невозможности пути. Выбор кандидатов ограничен зарегистрированными, проверяемыми сценариями лаборатории.

**Learning / Evaluation (L).** Отбирает воспроизводимые контрастные пары, сбалансированные наборы по классам поведения и версии, holdout families. Разделяет наблюдения и labels; не обучает на синтетических benchmark rows. Не принимает утверждения LLM за oracle. Нужен streaming batch, а не только случайный point lookup.

**Explorer (E).** По идентификатору открывает трассу, выбирает интервал или срез графа, раскрывает причины ожидания, сравнивает два исполнения. Быстрый первый результат и ограниченный объём визуализации; выдача всего графа/миллионов postings не требуется.

## 3. Семантический контракт данных и запросов

### 3.1 Идентичность и координаты

- `source_revision`: точный снимок исходников; `version_ref`: label, major, stage и источник (может быть несколько labels); `source_parent`: подтверждённые рёбра Git DAG. Дата, номер версии и порядковый surrogate ID не устанавливают ancestry. Backport и ветвление исключают универсальный линейный интервал существования ребра.
- `graph_revision`: source identity + extraction configuration/manifest. `node_version`: version-local definition anchor; `entity_id`: гипотеза преемственности, не семантическая эквивалентность. Различать exact, reviewed lineage, candidate, ambiguous и unknown. Не переносить наблюдение автоматически по совпадению имени или USR.
- `build_id`: executable digest + compiler/build flags + relevant module/library identities + ordered patch/variant provenance. Мутация модуля TG-002 — отдельный вариант, не мутация native `int4_sum`. `experiment_id`: workload, fixture, seed, settings, schedule, oracle, pair/group definition. `execution_id`/`trace_id`: конкретный запуск, не queryid. `statement_id` внутри эксперимента; для multi-backend experiment — process incarnation, stream, local sequence.
- `event_id`: стабильная идентичность сырого наблюдения, отдельная от позиции в проекции. Время: clock domain, units, resolution/uncertainty; для span начало и конец, для sample окно измерения. `happens_before`, `call`, `waits_for`, `releases`, `derived_from`, `checks`, `static_possible` — типизированные отношения с origin и evidence. Сортировка timestamp не доказывает causality. Позиции joined projection не являются позициями всех raw events.
- `obligation_id` + `contract_revision`: предусловия, область, scope instance, mechanism anchors, необходимый набор свидетельств, oracle revision. `obligation_instance` может жить дольше отдельного запроса (например, до завершения транзакции). Много проверок на одну трассу. Local PASS, global divergence и SQL outcome — независимые величины.

### 3.2 Общий API-контракт

Каждый запрос выполняется по зафиксированной опубликованной версии корпуса (`corpus_snapshot`) и явному `scope` (релиз/точный граф/сборка, семейство, конфигурация, уровень наблюдения, вариант, при необходимости clock domain). `release=R` разрешается в явно заданное множество exact revisions; не выбираем произвольно latest. Для межверсионных запросов требуется допустимая политика lineage и сравнения. Exact-режим — по умолчанию. Приближённый поиск разрешён только там, где он явно заявлен (Q07, Q14, ranking Q18); для найденного свидетельства всё равно сохраняется точная проверяемая связь.

Результат включает `status`, `matches` (идентификаторы, positions, evidence refs, scope), `completeness`, `unresolved`, `snapshot`, а для ограниченного поиска — `next_cursor` и порядок. При необходимости отдельно `estimate` и фактический результат. Выдача деталей пачками, без молчаливого усечения. Отсутствие результата обозначать раздельно:

| Состояние | Смысл |
|---|---|
| MATCH | Найдены наблюдавшиеся/проверенные совпадения с указанным origin |
| NO_MATCH | В указанной индексной проекции совпадений нет |
| NO_OBSERVATIONS | Для выбранной версии/сборки/сценария ещё нет трасс |
| NOT_APPLICABLE | Предусловие обязательства проверено и не выполняется |
| UNKNOWN | Неполное наблюдение, потеря событий, неразрешённая identity/lineage, недостаток oracle |

`NO_MATCH` означает отрицание факта исполнения только при подтверждённой полноте инструментации именно этого факта. Отсутствующее статическое ребро — не доказательство отсутствия пути во всех конфигурациях. `PASS` — положительное свидетельство для конкретной области проверки, не доказательство всей корректности реализации. Для поиска отрицаний необходимо сначала проверить область наблюдаемости.

### 3.3 Канонические данные и вычисляемые проекции

```
source / build / experiment / contract manifests
                     ↓
raw event batches + exact typed evidence + oracle outcomes
                     ↓
validated per-version graph / trace projections
                     ↓
retrieval / exploration / generation / learning selection
```

События immutable. Новая версия интерпретации, oracle или lineage не переписывает старое наблюдение, а публикует отдельную версию производного факта. Индекс — ускоряющая проекция, которую можно перестроить. Полнота и атомарная публикация индекса относительно snapshot обязательны; частично построенный posting block не выдаётся как полный. Удаление/retention обязано синхронно менять видимость references. Сохранить первичные свидетельства и возможность повторной проверки результата; агрегаты не заменяют Timegraph.

## 4. Каталог запросов W-knowledge

Нумерация Q01–Q15 сохранена из первоначального обсуждения; Q16–Q20 добавляют извлечение данных, составные фильтры, выбор следующего эксперимента, навигацию и batch selection. Это спецификация интерфейсов, не привязка к SQL/CSR/GIN. Приоритет P0 означает основной потребитель первых массовых экспериментов; P1 — после подтверждения P0. Частоты — гипотезы о режиме (I: интерактивный/harness, A: цикл генерации, B: пакетный); измеренных долей запросов ещё нет. Бюджеты ниже — проектные цели, не достигнутые SLA.

| ID | Приоритет / потребитель / режим | Вход и смысл запроса | Результат и необходимый контроль |
|---|---|---|---|
| Q01 | P0 H/E/G I/A | `observations_of(F, scope, role)` — функция/сущность в версии, с фильтром observed caller, callee, phase association и т.д. | distinct trace IDs + counts/positions + exact anchors; не смешивать происхождение и вызовы |
| Q02 | P0 H/G I/A | `observed_edges(A,B,scope,kind,site?)` — конкретное динамическое или статическое ребро; тип обязателен | trace IDs, occurrence IDs для observed, version memberships для static; indirect dispatch допускается без static edge |
| Q03 | P0 H/E I | `match_sequence(pattern,scope,stream,max_gap,mode)` — точное соседство или подпоследовательность, повторы, при необходимости time window | все/первые witnesses с позициями; различать A,B,C и A,C,B; определить raw/projected stream; sequence≠causality |
| Q04 | P0 H/G A/I | `obligation_instances(I,contract,scope,state)` — где и при каких условиях возникло обязательство | instances, preconditions, lifecycle state, evidence coverage; проверка и activation — отдельные события |
| Q05 | P0 H/L I/B | `evidence_for(I,contract,scope,verdict)` — поддержка, контрпример, mixed, unknown | группы проверок с oracle version, scope и ссылками; FAIL и PASS могут сосуществовать в одной трассе |
| Q06 | P0 G A/B | `coverage_gap(slice,scope,required_evidence,denominator)` — что не наблюдалось/не проверялось | множество eligible, observed, not_yet_observed, unobservable, unknown; denominator определяется capture policy и версией |
| Q07 | P1 H/L I/B | `nearest(trace,k,feature_projection,metric,scope)` — сходные траектории | top-k с distance, tie-break и exact/approx; старт: Jaccard по typed feature sets, отдельно order/semantic divergence; не смешивать метрики |
| Q08 | P0 H/L I/B | `compare_versions(R1,R2,experiment_family,controls,lineage_policy)` — одинаковая задача в разных ревизиях | matched groups, added/removed/changed/unknown observed events, state/outcome deltas, сравнимые timing stats; отсутствие одной стороны — NO_OBSERVATIONS |
| Q09 | P0 G/L A/B | `mutation_effects(experiment_family,scope)` — какие варианты затронули исследуемое поведение | executed variant, reached site, local semantic effect, final effect, completeness по каждому run; разделять exposure и effect |
| Q10 | P0 G/L A/B | `tests_for_variant(variant_id,contract,scope)` — какие эксперименты различают варианты | test families/fixtures, matched runs и класс различия; эквивалентность мутанта не доказывается недетектированием |
| Q11 | P0 H/L I/B | `first_violation(trace,I,contract,order)` — найти первый зафиксированный FAIL | событие, минимальное причинное окружение, before/after, expected, raw refs; в многопоточном случае несколько причинно минимальных событий, не ложный total order |
| Q12 | P0 L/H B/I | `masked_divergence(matched_group,scope)` — одинаковый конечный результат, различное внутреннее поведение | пары с outcome comparator, differing obligations, first witness; корректная смена реализации не маркируется ошибкой |
| Q13 | P0 E/H I | `why_wait(trace,event_id,depth,scope)` — ресурс, владелец, причинная цепочка | observed edges и неполные звенья, evidence windows, known durations/bounds; sample не непрерывный interval; не приписывать EPQ по совпадению времени |
| Q14 | P1 L/G B | `select_cover(targets,budget,scope,cost_model)` — компактный набор экспериментов, покрывающий цели | feasible set, covered/missing targets, cost, approximation gap/unknown; взвешенный set cover, exact только для малых контрольных случаев |
| Q15 | P0 H/G A/B | `revalidate_evidence(old_scope,new_scope,change_set)` — что перестало быть применимым после изменений | exact valid, needs revalidation, invalidated, unknown + reasons; изменение зависимости не доказывает автоматически изменение контракта |
| Q16 | P0 E/H/L I/B | `fetch_trace(trace,stream,window,limit)` и `fetch_evidence(refs)` — открыть первичные данные | упорядоченные события, provenance, scope, payload с проверяемой идентичностью; paging и loss markers |
| Q17 | P0 H/G I/A | `filter(AND/OR/NOT typed predicates,scope)` — сочетание версии, функции, контракта, wait class, состояния и результата | exact distinct IDs/limited evidence; NOT требует явно определённого universe и completeness; не терять повторения при проверке условий |
| Q18 | P1 G A | `rank_next(candidates,budget,coverage_snapshot,policy)` — что исследовать следующим | кандидаты из зарегистрированного набора сценариев, оценка полезности, стоимость и неопределённость; индекс возвращает признаки, политика выбирает эксперимент |
| Q19 | P0 H/E I | `graph_slice(seed,graph_revision,direction,kinds,depth,budget)` — зависимости и обратные зависимости | typed nodes/edges, version-local anchors, frontier, truncation status; BFS/DFS с ограничениями, циклы не уничтожают идентичность |
| Q20 | P0 L B | `sample_corpus(scope,strata,split,seed,budget)` — набор для обучения/оценки | воспроизводимый manifest trace/pair IDs, strata, provenance и separation rule; исключить benchmark records и leakage |

### 4.1 Примеры составных запросов

**H-01: исследование `heap_update` в ревизии C.** Q19 извлекает срез точного графа; Q04/Q05 связывают версии обязательств с наблюдениями; Q17 ограничивает их нужным сценарием/конфигурацией; Q13 раскрывает причины ожидания; Q15 проверяет применимость более ранних свидетельств; Q16 возвращает небольшой пакет первичных данных. Срез PGKG сам не является наблюдением; сейчас полноценный ответ для `heap_update` не получен, native semantic coverage открыто.

**G-01: полезность следующего наблюдения.** Q06 находит непроверенные клетки `(contract revision, applicable preconditions, source/build family, scenario class)`. Q09/Q10 различают вариант, достигнутую область и установленный эффект; Q18 выбирает следующий из конечного набора допустимых и воспроизводимых экспериментов. Начать можно с greedily uncovered weighted targets per estimated cost, но это гипотеза политики, не доказанная мера знания. Отдельно измерять долю новых проверенных фактов, повторяемость и цену oracle. Функции, которые не могут быть достигнуты данным workload, не считать обещанием покрытия.

**L-01: контрастная обучающая пара.** Q12 находит исходный и экспериментальный вариант с одинаковой fixture/SQL и одинаковым конечным результатом; Q11 возвращает различающий переход, Q16 — raw evidence; Q20 фиксирует train/eval принадлежность всей группы до выдачи labels. В TG-002 это `good_masked` / `mutant_masked`, сумма 7, внутренние состояния расходятся. Область свидетельства — скопированная в модуль функция, не нативный `int4_sum`. При этом `mutant_same_state` — site reached but no semantic effect, `mutant_non_null` — site not reached. Они нужны как разные отрицательные примеры.

**E-01: эффект светофора.** Q16 загружает временной интервал запроса; Q13 связывает ожидающий и блокирующий процессы; Q19 раскрывает статические кандидаты; Q05 показывает доступные свидетельства. Нельзя рисовать XactLockTableWait или EPQ как измеренные вызовы в TG-002. Четыре окна sample подтверждают наблюдавшийся resource и blocker, но не точные границы wait.

## 5. Селективность и формат нагрузки

У каждого запроса параметры должны подбираться по измеренному распределению корпуса, а не по случайному равномерному хешу. Стартовые классы селективности для **доли кандидатов от выбранного universe** (не оценки текущих данных): пустой; единичный; редкий до 0,01%; средний 0,01–1%; частый 1–10%; hot 10–100%. Отдельно измерять размер результата после exact recheck и объём возвращаемых payload. Для Q03 различать селективность membership и order; для Q13 fan-out/depth и долю неизвестных причин; Q19 — степень вершины, глубину, число уникальных вершин; Q08 — долю сопоставленных групп и полноту обеих сторон.

Измерять распределения:

- число raw events, joined events, distinct typed keys, повторов и позиций на трассу (p50/p95/p99/max); объём бинарных payload и разных проекций;
- document frequency `df(key | version, build, workload, capture_policy)`, co-occurrence, head/tail, repeat/run-length, gap lengths между positions;
- размер версии/семейства/мутации, число revisions на lineage и рёбер DAG, overlap между snapshots, доли ambiguous/unknown;
- wait samples vs exact intervals; fan-in/fan-out causal/resource graph, независимые streams, размер reachable slice;
- покрытие и размер групп сравнений, частоты local FAIL, final FAIL, masked divergence, site reached without effect; не считать редкость симптома его важностью;
- фактические запросы потребителей: template ID, параметрический bucket, scope/snapshot, candidate/result cardinality, bytes returned, время, cache state, причина вызова. Собирать на лабораторных сценариях, не записывать лишние приватные SQL payload.

Три профиля нагрузки **до получения telemetry**, не утверждение о реальной частоте: H/E — интерактивный mix point, multi-filter, graph slice, evidence fetch; G — непрерывная публикация batches плюс coverage/variant retrieval; L — batch selection, matched comparisons и streaming evidence. Сначала измерить их отдельно, затем mixed concurrent workload. Не усреднять latency этих режимов в одну цифру.

## 6. Предлагаемые бюджеты доступа (для согласования и измерения)

| Режим | Что измеряем | Начальная проектная цель |
|---|---|---|
| I | Q01/Q02/Q17/Q19, первая ограниченная страница до 100 совпадений или 500 узлов | p95 ≤ 100 мс warm на локальном сервисе, без передачи необъятных списков |
| I | Q11/Q13/Q16, свидетельства и bounded causal slice | p95 ≤ 250 мс для выбранного ограниченного среза |
| I | Q03/Q08/Q15, bounded exact comparison (например, первые 100 witness IDs) | p95 ≤ 1 с на scoped запрос; full enumeration отдельно |
| A | Q06/Q09/Q10, обновление покрытия и обратная связь | batch update укладывается в cadence генератора; очередь не растёт при устойчивой нагрузке |
| B | Q07/Q08/Q12/Q14/Q20, полные подборки | records/sec, bytes/sec, время до первой и полной выдачи; лимиты определяет бюджет задачи |

Эти бюджеты предложены как полезные ориентиры, не измерены и не утверждены пользователем. CPU/memory, число workers, размер корпуса и disk budget записывать при benchmark. При отсутствии полного результата в пределах бюджета возвращать continuation/unknown, не выдавать кандидатов за точный ответ. Главный end-to-end KPI — validated useful observations/sec при заданной coverage/evidence policy и вычислительном бюджете; измерять отдельно raw traces/sec, exact verified events/sec, evidence packages/sec и novelty yield. Полезность должна быть определена до измерения (например, впервые подтверждённая или опровергнутая клетка обязательства), а не подгоняться к числу накопленных строк.

## 7. Reference implementation и oracle

Реляционная модель TG-004 — исходный executable baseline. Сохраняем `source_revision`, `version_ref`, `source_parent`, `graph_revision`, `entity`, `node_version`, `edge_membership`, `coverage`, `trace`, `trace_event`, `trace_feature`, `trace_feature_position`. Следующие логические отношения нужны для полной спецификации: `build_manifest`, `experiment`, `matched_group`, `stream`, `raw_event`, `causal_edge`, `obligation_contract`, `obligation_instance`, `oracle_result`, `lineage_assertion`, `observation_policy`, `corpus_snapshot`. Сначала определяем ключи/ограничения и точную семантику join; не создаём специализированный AM под непроверенную схему.

Пример reference Q17 на существующих данных (выполнен в TG-006 через временную `saved_case`, загруженную из исходного JSONL):

```sql
SELECT c.trace_id
FROM saved_case c
WHERE c.sql_ok
  AND EXISTS (
    SELECT 1 FROM tg.trace_event e
    WHERE e.trace_id = c.trace_id
      AND e.kind = 'obligation-evidence'
      AND e.evidence->>'obligation' = 'SUM-I1'
      AND e.evidence->>'local_ok' = 'false'
  )
ORDER BY c.trace_id;
```

В полной модели добавляются exact graph/build/snapshot scope и версия контракта. Результат текущего scoped запроса — `TG002:mutant_masked`. На маленькой выборке эталон может быть простым полным сканированием; SQL с индексом и любые оптимизированные проекции сверять с независимым oracle (точные множества ID и event positions, не только count/sum). Для последовательностей тестировать различный порядок, повтор, gap, потерянное событие. Для causal — одинаковые timestamps без причинного ребра, разные streams, неполное наблюдение; для version — branched history, noncontiguous membership, rename, incompatible contracts, absent runtime coverage. Для отрицания — unknown vs not applicable vs negative evidence. Для approximate — recall@k относительно exact metric, размер candidate set и latency. Для mutation experiments — фиксировать scope, не путать site exposure с effect, сохранить benign/no-effect и positive controls.

### 7.1 Что реально выполнено в TG-006

Проверены SHA256 TG-002 ZIP, TG-004 manifest и установленного бинарника f03a0f8. Создан новый изолированный локальный кластер PostgreSQL 20devel, загружены неизменённые таблицы TG-004. Временная `saved_case` содержит 10 сохранённых aggregate cases; новых запросов к экспериментальным данным TG-002 не запускали. Python пересчитал nullable integer recurrence на сохранённых переходах; проверил final outcome, локальные нарушения, ожидаемые first failure sequence. Прочие ожидания сопоставлены с исходными сведениями о вызовах, версиях, paired fixtures и sampled wait. Site exposure в Q09/Q10 взят из сохранённой разметки (не новое независимое наблюдение site); Q08 проверяет отсутствие runtime для 19beta1, не межрелизное исполнение. Проверка Q03 — соседство в joined projection, не полный raw call stack. Q13 — sampled blocker, не полный causal path. Это scoped controls, не реализация всего API.

| Проверка | Фактический результат | Ограничение |
|---|---|---|
| Q01 | 10 trace IDs | наблюдавшийся caller ExecAggPlainTransByVal, не любой нативный F |
| Q02 | 10 trace IDs | realized indirect kernel→module target |
| Q03 | 10 trace IDs | последовательность runtime-edge/module-edge/obligation-evidence в joined projection |
| Q05 | 3 FAIL traces: mutant_all_null, mutant_masked, mutant_mixed | local SUM-I1 |
| Q08 | 19beta1: 0; 20devel: 12 | NO_OBSERVATIONS для старого графа |
| Q09–Q10 | 5 mutant runs, отдельно site/semantic/final | одна контролируемая module mutation |
| Q11 | 3 first-failure witnesses (seq 4, 9, 9) | один stream в каждой трассе |
| Q12 | 1 masked pair | matched SQL hash + fixture, итоговые значения |
| Q13 | lock_wait, 4 sample windows, blocker PID 857 | локальная идентичность только в сохранённом run |
| Q17 | mutant_masked | SQL-oracle PASS и local obligation FAIL |

10/10 scoped SQL/reference checks прошли точное сравнение с `expected.json`. `profile.json` содержит фактические распределения малого корпуса. Ни одного нового latency/throughput benchmark. Сервер остановлен. Новая запись в GitHub или Library вручную не сделана; приложены spec и воспроизводимый комплект. Same-context review, не независимый Teodor: проверены различия provenance/observed, scoped PASS/FAIL, raw/projection order, sample/exact wait, version coverage. Остаются ограничения, указанные в таблице; это не принятие будущего индекса.

## 8. План benchmark до выбора физического индекса

**B0 Correctness.** Завершить логический reference workload P0 на малых реальных и специально помеченных искусственных fixtures. Artificial fixtures разрешены для проверки схемы и алгоритмов, не для обучения. Для Q07/Q14/Q18 реализовать простые точные/детерминированные baseline на малых наборах. Не выбирать физический индекс до определения результатной семантики.

**B1 Real profile.** Получить разнообразные воспроизводимые W-exec traces из уже имеющихся и новых безопасных лабораторных сценариев: point lookup, scans, join, aggregate, sort/spill, обычные UPDATE, контролируемая конкуренция, errors; расширять capture policy по проверяемому вопросу. Сначала измерить реальную стоимость instrumentation и полноту событий (открытый TG-003 gate). Добавить точные historical snapshots и matched workload, минимум три выбранных source snapshots, включая настоящие релизы при наличии, без смешения beta/development с release. Выполнять на отдельных лабораторных сборках; при отсутствии исходников/совместимого окружения явно фиксировать blocker. Пары контрастов и независимый oracle обязательны. Собирать query telemetry у H/G/L/E. Не масштабировать непроверенную семантику.

**B2 Controlled scaling.** После B1 проверить 10k/100k/1M trace IDs с контролем реальных распределений; крупные наборы могут быть synthetically scaled только для benchmark, маркировать отдельно. Масштабировать плотность postings, positions, payloads, co-occurrence, degree skew, version skew и matched groups, не только trace count. Добавить adversarial corner cases (very hot key, empty scope, repeated key, broad result, many versions, sparse lineage, partial capture). Веса query mix заморозить до сравнения layouts; затем провести sensitivity analysis на H/G/L/E профилях. Измерять warm/cold и с конкурентной append/merge, одинаковые result semantics и output caps. Не сравнивать native count со SQL full result retrieval как равные операции.

**B3 Physical candidates.** После профилирования проверить B-tree covering reference; GIN (membership), position-aware RUM при доступности проверенной реализации; compressed posting blocks с delta/varint и адаптивной bitmap кодировкой; CSR adjacency и reverse CSR; separate version filters vs compound keys, per-graph partitions; streaming scan для больших batch. Для Q03 возможен two-phase membership + exact sequence check; Q13/Q19 bounded adjacency; Q07 exact Jaccard baseline + approximate candidates если нужен. Ни одна из структур не выбрана заранее. Сравнить одинаковую функциональность, включая identity mapping, positions, dictionaries, version membership, lineage, metadata, evidence retrieval. Не требовать специализированного AM, если простые проекции достаточны.

**B4 Lifecycle and acceptance.** Append/publish batch, index lag, compaction/merge, crash-safe recovery и reindex, concurrent snapshot reads, обновление oracle/lineage/contract projection, retention. Измерить write amplification и total storage. Сравнить полное чтение result payload и работу real harness. Если большая часть времени уходит на trace generation/validation, оптимизация point lookup имеет вторичный эффект. Достаточность решения определяется общей производительностью и качеством наблюдений, а не минимальными байтами или микросекундами одной операции.

### 8.1 Метрики и отчёт

- Per template/parameter bucket: p50/p95/p99, first page/full result time, CPU, peak RSS/cache footprint, pages/bytes read, candidates verified, exact rows, bytes returned, timeouts, error counts; cold/warm и concurrency отдельно.
- Ingest: events/sec, bytes/sec, oracle time, projection/index maintenance, batches/sec, visibility lag, merge debt, write amplification; wall time и CPU всей лаборатории, включая build/amortization и подготовку fixtures. Отдельно влияние instrumentation на результат, расписание и latency W-exec.
- Size breakdown: canonical raw events, source/graph/contract metadata, payloads, lineage dictionaries, forward/reverse adjacency, version membership, distinct postings, positions, offsets, dense-ID map, caches, durable index copies. Report bytes/edge, bytes/distinct membership, bytes/position, bytes/trace; сравнивать footprint на одном snapshot и одинаковом контракте. Диск и memory отдельно, archive compression не выдавать за random access footprint. Index/data ratio считать только при одинаковом определении данных.
- Learning yield: tested target cells, evidence sufficiency, masked/no-effect contrasts, repeated independent checks, held-out accuracy/calibration при отдельном learning experiment. Утверждение «модель стала лучше» требует Slonik evaluation, не следует из benchmark индекса.

Условие принятия P0: точное совпадение с oracle, отсутствие silent loss и stale snapshot, корректная маркировка unknown, reproducibility, соблюдение согласованных memory/latency/ingestion budgets на измеренном workload. P1 допускает явно контролируемый approximate ranking; нельзя ухудшать истинность выдаваемых фактов.

## 9. NEXT и решение о границах

TG-006 закрывает спецификацию v1 и десять scoped проверок, но не полную реализацию Q01–Q20. Следующий шаг — расширение и проверка эталонного workload (включая graph slice, coverage denominator, lineage applicability и corpus selection), параллельно с небольшим реальным корпусом для профиля. Переоценить priorities и budgets после telemetry. Полноценная компиляторная трассировка и стоимость наблюдения остаются отдельными незакрытыми critical gates. Не переходить к оптимизации index AM до B0/B1. Ни одной новой production mutation или изменения ядра в TG-006.

### Воспроизведение

Комплект `Query-Timegraph-TG-006-workload.zip`: `prepare.py`, `reference.sql`, `verify.py`, `reproduce.sh`, `profile.json`, `expected.json`, `query-results.jsonl`, `verification.log`, журналы и этот документ. Нужны исходные неизменённые TG-002 ZIP и извлечённый TG-004 ZIP с SHA256SUMS, прежний проверенный developer kit. В распакованном новом рабочем каталоге:

```bash
PG_BIN=/path/to/verified/install/bin \
TG004=/path/to/extracted/tg004 \
TG002=/path/to/Query-Timegraph-TG-002-repro.zip \
./reproduce.sh
```

Скрипт проверяет идентичность входов, создаёт отдельную локальную БД (private Unix socket, TCP off), загружает reference schema и сравнивает результаты. Сохраняет журнал в текущем рабочем каталоге, поэтому повторять в отдельной копии комплекта, сохраняя исходные evidence. Сервер останавливается по trap. Использовать для изолированных лабораторных данных. Хеши входов: TG-002 `90624711be26a31b777d0a1969ec1fe8dda78b2c2d709abf9f890219a82ab2e4`, TG-004 `a3d6b336ee83b717663141f50e50d4f0064de12ea481f1cc077cbcd46dcfe2b1`, PostgreSQL executable `64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd`. No full workload benchmark yet.
