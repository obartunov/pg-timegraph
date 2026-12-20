# RESEARCH-WORKBENCH-01 · универсальный Research API и клиент

Дата checkpoint: 21 декабря 2026. Автор реализации: Kimi. База исходных движков: `47c265ac81955a2c86d39896a1c3dfeb57977cfe`, ветка `work/markov-workbench`. Это инженерный слой над MW-001–003a, а не MW-004 и не новое наблюдение PostgreSQL.

## Постановка

Нужно было заменить частный PGKG/TimeGraph Explorer универсальным исследовательским контуром: один `{op,args,actor}` API для браузера, Python, CLI и Slonik; две раздельные траектории — системы и исследователя; общие Selection/cursor; воспроизводимые canonical exports; blind observation без будущего и oracle; append-only SavedResearch с actors, parents и branches.

Исходные Python-движки не переписывались. Адаптеры вызывают их через `spawn`, нормализуют результаты и сохраняют происхождение `OBSERVED`, `SIMULATED`, `SYMBOLIC`, `FINITE_MODEL`, `REPLAY`. UI получает только canonical schema и `PresentationCatalog`; предметные имена, схемы хранения и типы событий в него не встроены.

## Что сохранено

GitHub хранит narrative и ключевые evidence обычными файлами. Точное source tree собрано в детерминированный snapshot и передано семью сегментами `source.txz.b64.00`…`source.txz.b64.06` через доступный GitHub-интерфейс. `restore.py` собирает сегменты в исходном порядке, проверяет SHA-256 `04d40748493cfa9f29de609ea7f646f2b5bbe19ee676f75bbb109fada84441e9`, отклоняет absolute/parent paths и не файл/каталоги, затем восстанавливает обычные исходники в тот же run. Это транспортное представление, не замена исходным MW-каталогам.

- `contracts/research.ts` — CanonicalResult, Selection, ResearchSession, commits, branches, exports.
- `api/research/` — live adapters, нормализация, canonical JSON/SHA-256, dispatcher, blind/judge exports и 49 saved-result проверок.
- `api/queries/research.ts`, `db/schema.ts` — append-only журнал исследования; ветка меняет только head pointer.
- `src/components/research/`, `src/App.tsx` — Graph, Timeline, Worlds, State/Memory/Partition, Diff, Source, Evidence и Raw с общим Selection.
- `clients/markov_research.py` — Python/CLI client того же REST-контракта.
- `scripts/copy-engines.mjs` — production-копирование исходных входов и Python-движков из sibling-каталогов `work/MW-001`…`work/MW-003a` в автономный `dist`. Дублирующая копия моделей в GitHub не создаётся; исходные каталоги не изменены.
- `evidence/` — фактические команды, журналы и результаты этого checkpoint.

## Проверки

Из каталога `work/RESEARCH-WORKBENCH-01` выполнены:

```bash
npm ci --no-audit --no-fund
npm run lint
npm run check
npm run build
```

Все четыре команды прошли. Журналы: `evidence/npm-ci.log`, `evidence/lint.log`, `evidence/typecheck.log`, `evidence/build.log`.

Production был скопирован в отдельный каталог, содержащий только `dist/` и `package.json`; `node_modules` отсутствовал. После запуска `node dist/boot.js` проверены `/`, `/api/research/health` и команда:

```bash
python3 clients/markov_research.py conformance \
  --url http://127.0.0.1:3102/api/research \
  --output evidence/conformance.json
```

Результат: **49/49 PASS** — MW-001: 20, MW-002: 22, MW-003: 3, MW-003a: 4. См. `evidence/conformance-summary.json` и полные hashes в `evidence/conformance.json`.

Browser открыл `evidence/mw-u01-canonical.json` без предметного importer: `MW-U01`, `UNKNOWN / INSUFFICIENT_OBSERVATION`, иностранный `Q-UNKNOWN/7`, четыре graph nodes, два facts, один state, одно obligation и два timeline events. Ошибок консоли нет. При viewport 375×812 `scrollWidth = innerWidth = 375`. См. `evidence/browser-mw-u01.json` и `evidence/browser-mobile.json`.

В основном контуре с MySQL дополнительно проверены session create → append human → append Slonik → branch → reopen и повторный canonical hash. После исправления активной ветки UI показал `active-hypothesis` как `aria-pressed`, а следующий Slonik commit попал именно в неё. Blind export рекурсивно очищен от outcome/oracle-полей и ограничен cursor; judge export остаётся отдельным.

## Ошибки и исправления

- Canonical JSON отклонял optional `undefined`; свойства объектов теперь опускаются по правилам JSON serialization, а undefined в массивах и non-finite numbers остаются ошибками.
- Partition normalizer ожидал object вместо array; добавлены canonical facts/worlds/states/graph. Проверены 40 M0 groups и 76 equivalence classes.
- Blind export первоначально очищал только верхний уровень; исправлено рекурсивной фильтрацией outcome-полей, graph payload и timeline по cursor.
- Session create отправлял `experimentId` вместо `experiment`; payload исправлен, session response получил runtime validation вместо белого экрана.
- После создания ветки следующий Query уходил в `main`; добавлены явный `activeBranch`, выбор ветки и branch в append.
- React setState-in-effect заменён remount по ключам и вычисляемым начальным состояниям; исправлены hooks/lint ошибки.
- OKLCH muted-текст ошибочно менял chroma и краснел; сохранена chroma исходного цвета.
- Длинные graph lanes переносятся по четыре колонки вместо нечитаемого уменьшения.
- Одноразовый Playwright script и раннее чтение partition UI дали ложные тестовые ошибки; сами предметные движки при этом не изменялись.
- При удалении дублирующей GitHub-копии движков первый новый bundle не содержал корневой `SHA256SUMS`; MW-001 завершился с `ENGINE_PROTOCOL_ERROR`. Манифест добавлен в copy script, после чего полный isolated conformance повторён.
- Первый segmented restore распаковывал ранние evidence из source snapshot поверх опубликованных журналов. Restore теперь исключает `evidence/` при извлечении: GitHub-хранимые свидетельства остаются неизменными, а snapshot восстанавливает только исходники.

## Границы результата

- `npm test` возвращает exit code 1: **No test files found**. Это зафиксировано в `evidence/vitest.log`; 49/49 относится к live saved-result conformance, а не к Vitest suite.
- Docker image через `docker build` не собирался. Проверен автономный production bundle, из которого формируется runtime image.
- Полный SavedResearch import обратно в пустой DB не реализован. Импорт извлекает canonical result для просмотра; он не восстанавливает commits, parents и branch heads.
- Независимого заключения Teodor по generalized Workbench нет. Статус независимой экспертизы — **OPEN**; саморевю его не заменяет.
- Нет новых наблюдений PostgreSQL и нет доказательства общих H1–H5. Проверены инженерный контракт и сохранение результатов исходных конечных моделей.

## Следующий различающий контроль

Не начат. До реализации полного journal import зафиксировать две ветки от одного parent с разными Selection и выводами, экспортировать SavedResearch, восстановить в пустом store и проверить не только видимый result, но и identities, append order, parent links, branch heads и hashes. Отдельный blind-контроль Teodor должен попытаться восстановить будущее или oracle из вложенных payload при том же PresentationCatalog. MW-004 этим не объявляется и не начинается.
