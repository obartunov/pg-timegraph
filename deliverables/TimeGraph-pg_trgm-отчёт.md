# pg_trgm, Unicode и обязательства индексного фильтра

**PGKG-T01 · 17 декабря 2026**

> **Исправление PGKG-T02.** Первоначальная per-TID интерпретация GIN check maps отозвана: observer превращал любой ненулевой байт в `true`, поэтому `GIN_MAYBE=2` был смешан с `GIN_TRUE=1`, а вызов `startScanKey` без TID — с проверкой документа. Ниже соответствующие абзацы исправлены по raw ternary/caller/TID evidence. SQL-результаты, stored/query keys, CF 6454, REINDEX и историческая граница не изменились. Исходная версия отчёта и отдельная KnowledgeVersion с `refuted_in` сохранены в PGKG-T02; T01 verifier проверяет целостность Evidence, но не спасает ошибочную контекстную атрибуцию.

## 1. Статус эксперимента

Это **реконструкция с известным исходом**, а не слепой Discovery: документ с результатами и гипотезами был прочитан до прогона; `blind.md` и исходный casefold-архив не предоставлены. Predictions были зарегистрированы до тестового SQL и после наблюдений не менялись.

- Все 7 зарегистрированных predictions: `supported_in` в их точных scope.
- Независимая проверка: 161 evidence artifact, все SHA-256 совпали; hash chain действителен.
- Финальный graph head: `0131805959b4ca1f4fd41c7d074e2d668e8b821878d0a71aed403516a76c1961`.
- Граф: 48 commits, 256 objects; 17 claims в `recheck_set` для `fb1a188…`.
- Тесты: **87 из 87**.
- 13 setup/plan/observer failures сохранены отдельно; ни одно не принято за SQL-семантическое опровержение.
- Письма и патчи в community не отправлялись.

## 2. Доказательство ICU

| Поле | Зафиксированное значение |
|---|---|
| Базовая ревизия | `58aecdd064c5f156e04e96c3fa4074f4ae3e19ca` |
| Tree | `fda5de69a9ee760a2313489de4d15f39859de567` |
| Base `postgres` SHA-256 | `ad9cd070a49f496f60c5dc11a51c13a75e6a61603c9b22ab430518889355f56d` |
| Base `pg_trgm.so` SHA-256 | `791fef221410c1c44d1ff2c1e4eddd9cd5b48577ff90383cba628d1661f94b18` |
| Configure | `--with-icu --without-readline --without-zlib --enable-debug --enable-cassert`, `CFLAGS=-O0 -g3` |
| ICU headers | `U_ICU_VERSION "72.1"` |
| Runtime package | `libicu72 72.1-3+deb12u1 amd64` |
| Loaded backend libraries | `/usr/lib/x86_64-linux-gnu/libicuuc.so.72.1`, `libicui18n.so.72.1`, `libicudata.so.72.1` |
| `icu_unicode_version()` | `15.0` |

`15.0` — версия Unicode, а не релиз ICU. Версия сортировки коллации также не подставлялась в поле ICU release. Все пять живых сборок загрузили одни и те же системные ICU 72.1 libraries.

CF 6454 на дату проверки: [Ready for Committer в PG20-4](https://commitfest.postgresql.org/58/6454/), target version 19, v10, два патча, committer Peter Eisentraut. SHA-256 attachments:

- `v10-0001`: `dd59e8ccb39c8bc8c110e9a75cd8eac42619c65fbf1f6a3857e7853aad650548`;
- `v10-0002`: `d460c9f4db02bb4b3f4131b421ac25916c795a0d8da84f3d08b2bdb01f82185b`.

## 3. Основная матрица

Все index cells получены на планах, где EXPLAIN действительно называет требуемый trigram index. Строки `Seq` — внешний correctness oracle.

| Случай | Метод | base | только 0001 | 0001+0002 |
|---|---|---:|---:|---:|
| ICU und, `s LIKE '%ΟΔΟΣ%'` | Seq | 0,1 | 0,1 | 0,1 |
|  | GIN | **0** | **0** | **0** |
|  | GiST | **0** | **0** | **0** |
| ICU und, `s ~ 'ΟΔΟΣ'` | Seq | 0,1 | 0,1 | 0,1 |
|  | GIN | **1** | **1** | **1** |
|  | GiST | **1** | **1** | **1** |
| ICU DB, столбец `tr-x-icu`, `ILIKE '%istanbul%'` | Seq | 8,9 | 8,9 | 8,9 |
|  | GIN | **9** | 8,9 | 8,9 |
|  | GiST | **9** | 8,9 | 8,9 |
| libc DB, ICU `ci`, `s = 'file'` | Seq | 15,16,17 | 15,16,17 | 15,16,17 |
|  | GIN | **16,17** | **16,17** | **16,17** |
|  | GiST | **16,17** | **16,17** | **16,17** |
| Тот же ICU `ci`, `LIKE '%file%'` | Seq | 15,16,17 | 15,16,17 | 15,16,17 |
|  | GIN | **16,17** | **16,17** | **16,17** |
|  | GiST | **16,17** | **16,17** | **16,17** |

**Вывод:** 0001 исправляет явную `tr-x-icu` коллацию, но недостаточен для контекстной сигмы и nondeterministic equality. 0002 меняет word-boundary collation, но не делает серию универсальным исправлением.

### Историческая граница

| Ревизия | LIKE Seq/GIN/GiST | Regex Seq/GIN/GiST |
|---|---|---|
| Parent `d3aad4ac57c5592ade77916404e6d8a989a1d6a1` | 0,1 / 0,1 / 0,1 | 0,1 / 0,1 / 0,1 |
| `fb1a18810f07fc3b722392103d67ce8ed188b63d` | 0,1 / **0** / **0** | 0,1 / **1** / **1** |

Это непосредственный before/after контроль: переход на `str_tolower(..., DEFAULT_COLLATION_OID)` действительно является границей данного поведения в точном ICU-окружении.

## 4. Парные траектории греческого примера

Ниже **наблюдены** SQL acceptance, вызовы `str_tolower`, raw trigrams до `compact_trigram`, packed keys и GiST leaf verdicts. Первоначальные GIN check maps были lossy bool projection и не имели caller/TID; они заменены выводами PGKG-T02 с raw `0/1/2`, callsite и `ctid → id`. Observer extension T01 отличался только `TRGM_REGEXP_DEBUG`; T02 использовал бинарно идентичные server и `pg_trgm.so` с новым внешним observer. Это bounded traces, не whole-system trace.

### 4.1. LIKE: теряется ID 1 = `ΟΔΟΣΑ`

**Операторная траектория.**

1. Seq scan принимает ID 0 и ID 1.
2. Следовательно, обе строки обязаны пройти index filter к recheck.

**Траектория ID 1 в индексе.**

1. При построении ключа `str_tolower` с OID 100 получает целое слово `ΟΔΟΣΑ` и возвращает `οδοσα`; сигма в середине — U+03C3.
2. После `LPADDING=2`, `RPADDING=1` получаются, среди прочих, raw trigrams `οδο`, `δοσ`, `οσα`.
3. `compact_trigram` наблюдаемо отображает `οδο → 0x91b88a`, `δοσ → 0x8a2ae7`.
4. LIKE-фрагмент `ΟΔΟΣ` lowercases отдельно в `οδος`; финальная сигма — U+03C2.
5. Query filter требует `οδο AND δος`, packed keys `0x91b88a AND 0x1c1ae0`.
6. В stored key ID 1 есть `οδο`, но нет `δος`; статически выводимая карта присутствия — `[1,0]`. Это композиция stored/query sets, **не наблюденный per-TID callback**.
7. В T02 `startScanKey` выбрал `δος` как required entry и `οδο` как additional. Наблюденный вызов организации скана — `[2,0]`, `tid=null`, `GIN_FALSE`; candidate-phase наблюдался только для ID 0 с `[1,1]` и `ctid=(0,1)`. ID 1 не порождается required posting stream и **не доходит до per-TID consistent call**. GiST full-key verdict для ключа ID 1 — `false`; recheck этого heap tuple больше не требуется.

`οδο AND (δος OR δοσ)` пропустило бы обе строки в этом примере. Это не доказывает ни полноту перечисления Unicode-контекстов, ни безопасность такого правила для других литералов.

### 4.2. Regex: теряется ID 0 = `ΟΔΟΣ`

**Операторная траектория.**

1. Seq scan принимает ID 0 и ID 1 для `s ~ 'ΟΔΟΣ'`.
2. Index filter не имеет права исключить ни одну из них.

**Траектория ID 0 в индексе.**

1. При построении ключа целое слово lowercases в `οδος`; финальная сигма — U+03C2.
2. Stored trigrams содержат `οδο` и `δος`, но не `δοσ`.
3. `createTrgmNFA` вызывается с `REG_ICASE` даже для case-sensitive `~`; `convertPgWchar` наблюдает посимвольное `Σ → σ` и сохраняет `σ`.
4. Query graph требует последовательность `οδο → δοσ`; packed keys — `0x91b88a`, `0x8a2ae7`.
5. Packed graph: `s0 --trigram 1 / οδο--> s2 --trigram 0 / δοσ--> s1(final)`.
6. Для stored key ID 0 статически выводимая карта — `[0,1]`: отсутствует `δοσ`, присутствует `οδο`. На packed graph дуга `s2 → s1` при такой карте неактивна; это вывод из ключей и наблюденного графа, не per-TID GIN observation.
7. В T02 `startScanKey` выбрал `δοσ` как required entry. Наблюденная организация скана — `[0,2]`, `tid=null`, `GIN_FALSE`; candidate-phase наблюдался только для ID 1 с `[1,1]` и `ctid=(0,2)`. ID 0 не доходит до per-TID consistent call. Для GiST full-key ID 0 наблюдены `trigramsMatchGraph → false` и leaf `false`.

Таким образом, LIKE и regex теряют противоположные строки не из-за одинаковой «общей Unicode-ошибки», а из-за двух разных необходимых условий, построенных из разных контекстов lowercasing.

## 5. Остальные свидетели

### 5.1. Явная турецкая коллация столбца

- Оператор использует наблюдавшийся collation OID 13132: `İSTANBUL → istanbul` и принимает ID 8,9.
- Base index build использует `DEFAULT_COLLATION_OID = 100`: `İSTANBUL → i̇stanbul` (`i` + U+0307).
- Query требует ASCII `ist`; stored key ID 8 его не содержит. Статическая карта — `[1,1,0,1,1,1]`. В T02 организация GIN scan — `[2,2,0,2,2,2]`, `tid=null`; `ist` стал required entry, ID 8 не получил candidate-phase callback. Candidate наблюдался только для ID 9. GiST full-key verdict для ID 8 — `false`.
- 0001 передаёт правильный OID. На fresh index результат становится 8,9.

### 5.2. Nondeterministic ICU equality

- ICU `ci` принимает `ﬁle` (U+FB01), `FILE` и `file` как равные.
- Stored key `ﬁle` состоит из четырёх триграмм, query key `file` — из пяти; общая триграмма только одна: `le `.
- Equality strategy 11 требует все пять query trigrams. Для ID 15 статически выводимая карта — `[0,0,0,0,1]`. Наблюденный T02 `startScanKey` — `[0,2,2,2,2]`, `tid=null`, `GIN_FALSE`; это организация скана, а не проверка ID 15. Candidate-phase есть только для ID 16,17.
- LIKE требует `fil AND ile`; для ID 15 статическая карта — `[0,0]`. Наблюденная организация скана — `[0,2]`, `tid=null`; candidate-phase ID 15 также отсутствует.

Передача коллации не создаёт closure эквивалентных строк и не делает множества триграмм совместимыми. Здесь нужен conservative fallback либо отдельное, доказанное представление ключей.

### 5.3. `PG_UNICODE_FAST`

Для `ILIKE '%i̇stanbul%'` sequential operator в сокращённом наборе принимает только ID 8 = `İSTANBUL`; оба индекса возвращают пусто. Наблюдаемые query fragments проходят другое разбиение: `i ` и `  stanbul`, а filter требует ключ `0x202073`, отсутствующий в stored key ID 8. Это word-boundary/padding контракт, а не повтор греческой сигмы. Результат не переносится на все Unicode-fast запросы.

### 5.4. glibc `tr_TR.UTF-8`

Для ID 11 = `ISTANBUL`:

1. Seq `s ~ 'ISTANBUL'` принимает строку.
2. Whole-word lower даёт `ıstanbul` с U+0131.
3. Regex graph требует ASCII `ist` на первой дуге `s0 → s2`.
4. Stored key содержит `ıst`, но не `ist`; GiST full-key verdict — `false`, GIN SQL-результат пуст. Первоначальная bool-only GIN check map не используется как per-TID evidence; этот glibc случай не входил в T02 rerun.

Это отдельный контракт между `REG_ICASE`, посимвольным `convertPgWchar` и whole-string lower. Не обобщается на все libc и все слова с I.

## 6. Самостоятельное предложение

### 6.1. Минимальный correctness fix

1. **Передать правильную коллацию во все pg_trgm paths.** Это необходимая часть CF 6454 0001/0002. Если изменился stored `T(s)`, требуется REINDEX.
2. **Явно классифицировать безопасность query filter по стратегии и коллации.** Для каждого фильтра должно существовать доказательство `P(s,q,c) ⇒ F(q,T(s))`, а не только совпадение lower function names.
3. **Если необходимое условие не доказано — не отсекать.**
   - GIN: `nentries=0`, `GIN_SEARCH_MODE_ALL`; это все non-NULL items, включая values без ключей.
   - GiST: отсутствие usable query filter означает `consistent=true`, `recheck=true` на всех узлах.
   - Планировщик может дополнительно отказаться от такого пути по стоимости, но correctness не должна зависеть от этой оптимизации.
4. **Для stable branches сначала применять общий fallback в небезопасных случаях**, а не пытаться перечислить все Unicode-контексты локальными special cases.
5. **Точечное ослабление допускать только с доказательством.** Например, сохранение `οδο` или монотонного `οδο AND (δος OR δοσ)` для данного LIKE — query-only вариант, совместимый со старым индексом. Общий алгоритм обязан доказать покрытие всех контекстов, иначе fallback.

Это решение разделяет correctness и скорость: цена fallback — весь index scan и heap recheck, зато отсутствует скрытое нарушение результата.

### 6.2. Отдельный проект: versioned canonical key transform

Контекстно-независимое отображение допустимо как **index-only canonicalization**, а не обязательно как замена SQL `lower`. Для сигмы можно исследовать общий canonical class `{Σ,σ,ς} → σ`. Но композиционность `F(xy)=F(x)F(y)` сама по себе недостаточна:

- надо определить word segmentation до/после mapping;
- expansions одного символа в несколько и combining marks;
- wildcard `_`, padding и границы;
- соответствие regex colors реальному regex;
- невозможность общего вычисления ICU nondeterministic equality closure;
- совместимость positional word similarity и всех distance bounds.

Такой `T(s)` требует версии формата, REINDEX и доказательств заново для всех 11 стратегий. Старый GIN/GiST не содержит надёжной версии key transform, поэтому silently читать его новыми правилами нельзя.

## 7. Сравнение направлений

| Критерий | Query-side relaxation | Context-independent mapping | Conservative fallback |
|---|---|---|---|
| Старый индекс | Совместим | Не совместим при изменении `T` | Совместим |
| REINDEX | Не нужен | Обязателен | Не нужен |
| Область исправления | Только доказанные patterns | Зависит от mapping; не решает произвольное ICU equality | Все небезопасные filters |
| Similarity/KNN | Не менять; их bounds не доказываются LIKE-примером | Полная переоценка обязательна | Не менять |
| Цена кандидатов | Растёт при удалении ключей и добавлении OR | Может вырасти из-за canonical classes | Все non-NULL candidates |
| Главный риск | Неполное перечисление контекстов | Скрытая смена формата и metric bounds | Производительность |
| Роль в предложении | Оптимизация после доказательства | Отдельный versioned проект | Минимальная correctness мера |

В зарегистрированном двухстрочном примере current LIKE candidate — `[0]`, relaxed candidates — `[0,1]`, full fallback — `[0,1]`: один дополнительный кандидат. Для nondeterministic equality current — `[16,17]`, fallback — `[15,16,17]`. Это **не оценка production-selectivity и не benchmark**.

## 8. Старые индексы и миграция

Проведён реальный переход одного data directory: base → 0001 → REINDEX.

| Состояние | GIN `ILIKE` | GiST `ILIKE` |
|---|---:|---:|
| Индексы построены base, сервер 0001, до REINDEX | **9** | **9** |
| Те же данные после REINDEX на 0001 | 8,9 | 8,9 |

Следовательно, 0001 меняет stored representation и требует REINDEX для исправления уже существующих индексов. [Release notes PG18](https://www.postgresql.org/docs/18/release-18.html) отдельно рекомендуют REINDEX затронутых full-text/pg_trgm indexes после `pg_upgrade` для non-libc кластеров. Эта рекомендация не устраняет sigma/nondeterministic проблемы сама по себе.

**Разделение задач:**

1. **Исправление существующих ошибок:** правильные OID, conservative filters, регрессионные тесты и необходимый REINDEX.
2. **Переход ILIKE на casefold:** независимое изменение SQL-семантики и ключевого отображения. Простая одновременная подмена lower/casefold в operator и pg_trgm не доказывает `P⇒F`; нужны отдельные seq-oracle и compatibility experiments.
3. **Миграция:** версия transform, старые индексы, REINDEX, повторная проверка similarity/KNN и смешанных версий. Не объединять с первыми двумя решениями одним безусловным diff.

## 9. Все 11 GiST strategies и пустые ключи

Базовый прогон не является валидацией нового transform; он фиксирует obligations, которые новый transform должен сохранить.

| Strategy | Проверка | Наблюдение в точном scope |
|---:|---|---|
| 1 | similarity `%` | Потерь не обнаружено |
| 2 | `<->` KNN | Полный distance order совпал с Seq |
| 3 | LIKE | Потерян ID 1 |
| 4 | ILIKE | На sigma-примере потерь нет; турецкий случай теряет ID 8 |
| 5 | `~` | Потерян ID 0 |
| 6 | `~*` | Потерян ID 0 |
| 7 | word similarity | Потерь не обнаружено |
| 8 | word distance | Полный distance order совпал |
| 9 | strict word similarity | Потерь не обнаружено |
| 10 | strict word distance | Полный distance order совпал |
| 11 | equality | На deterministic sigma совпало; ICU `ci` теряет ID 15 |

Дополнительно:

- `LIKE '%%'` и пустой regex вернули `[0,1,20,21,22]` через Seq, GIN и GiST, включая `''`, `'!'` и `'A'`.
- Это подтверждает работу существующего empty-query/full-scan пути и обязанность сохранить его в новом fallback.
- GiST после вставки 5000 дополнительных строк занимает 958464 bytes; root flags `{}`, то есть root не leaf. На этом многостраничном дереве LIKE по-прежнему возвращает только `[0]`, regex — только `[1]`.
- Отсутствие потерь в строке таблицы — не universal proof; это ограниченный regression baseline.

## 10. Восстановленные obligations

| Ревизия | Потребитель и обязательство | Минимальный witness |
|---|---|---|
| `6e2f3ae…` (2011) | Wildcard fragment keys обязаны присутствовать в transformed whole word | Greek LIKE + escaped controls |
| `b2a01b9…` (2012) | LIKE escaping не должен создавать небезопасный required key | Исторические escape cases |
| `3ccae48…` (2013) | Regex color можно отбросить только при сохранении консервативной монотонной функции | Turkish I и Greek sigma |
| `6f5b8be…` (2013) | Тот же контракт на GiST leaf/internal signatures | Многостраничный GiST |
| `9e43e87…`, `1dffabe…` (2017) | Graph simplification не должен merge initial/final или менять язык фильтра | Старые merge-order regressions; не Unicode |
| `935f666…` (2020) | `s=q` должно гарантировать query trigrams в `T(s)` либо fallback | `ﬁle/FILE/file` на ICU `ci` |
| `fb1a188…` (2024) | Смена lower provider сохраняет filters и запускает миграцию stored keys | Exact parent/after sigma |
| CF 6454 0001/0002 | Правильные collation OID для lower и word boundaries | CF matrix + REINDEX + combining marks |

Ключевой исторический вывод: nondeterministic ICU существовал до equality strategy 2020 года. Поэтому утверждение «равенство ⇒ все триграммы запроса» уже тогда было истинно не для всей области collations. Это scoped obligation, а не безусловная истина.

## 11. Что TimeGraph предупредит заранее

В граф зарегистрированы:

- `SemanticRule`: lowercase mapping, word boundaries, regex casefold/graph, collation equality, trigram transform, similarity/KNN bounds;
- `ChangeSet.affects` для `fb1a188…`, CF 0001 и 0002;
- `ClaimVersion.depends_on` от predictions и исторических obligations к этим правилам;
- consumers и минимальные regression witnesses.

Для `fb1a188…` `recheck_set` возвращает **17 claims** с `recheck_required`. Такое предупреждение можно поднять **до показа конкретных литералов и результатов**: diff затрагивает правило, reverse dependency closure называет opclass obligations и обязательные тесты.

Это не `automatic_open_world_discovery`: незарегистрированный opclass или неразмеченное изменение может быть пропущен. Следующий инженерный шаг — при регистрации extension/opclass обязательно записывать его string-transform dependencies и oracle, а при patch review формировать ChangeSet mapping до запуска тестов.

## 12. Минимальный regression-набор

1. ICU und, ID 0=`ΟΔΟΣ`, ID 1=`ΟΔΟΣΑ`: LIKE, ILIKE, `~`, `~*`; Seq/GIN/GiST и fresh indexes.
2. Exact parent/`fb1a188…` на тех же двух строках.
3. `tr-x-icu`, ID 8=`İSTANBUL`, ID 9=`istanbul`: base/0001/0001+0002 и old-index/REINDEX.
4. glibc `tr_TR.UTF-8`, ID 11=`ISTANBUL`: `~` и `~*`.
5. ICU nondeterministic `ci`, ID 15=`ﬁle`, 16=`FILE`, 17=`file`: `=`, LIKE; unsupported operators фиксировать как errors, не empty results.
6. `PG_UNICODE_FAST`, `i` + U+0307 против U+0130: записать segmentation, padding и keys.
7. LIKE escapes и regex merge-order cases из 2012/2017 годов отдельно от Unicode.
8. Все similarity strategies и три KNN distances: сравнить не только ID, но и distance order.
9. Пустые strings/keys и `GIN_SEARCH_MODE_ALL`; GiST fallback с обязательным recheck.
10. Многостраничный GiST с подтверждёнными internal pages и bounded function trace для первого исключающего решения.

Исходные SQL/Frida logs, graph exports, failure manifest, evaluation и independent verification находятся в `TimeGraph-MVP/experiments/PGKG-T01/` и `TimeGraph-MVP/demo/`.
