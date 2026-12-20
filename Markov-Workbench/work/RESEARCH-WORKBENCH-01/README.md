# Markov Research Workbench

Checkpoint `RESEARCH-WORKBENCH-01`: [постановка, доказательства, ошибки и границы](REPORT.md). Для воспроизведения сначала выполните `python3 restore.py`: он соберёт семь частей `source.txz.b64.00`…`source.txz.b64.06`, проверит SHA-256 детерминированного snapshot и распакует обычное source tree. Затем используйте `npm ci`. Код использует исходные sibling-каталоги `../MW-001`…`../MW-003a`; production копирует их в автономный `dist`. Секреты и `.env` в GitHub не входят.

Универсальный исследовательский клиент для PGKG, TimeGraph и Markov Workbench. Браузер, Python, CLI и Slonik используют один REST-контракт `{op,args,actor}` и один `CanonicalResult`.

## Рабочий контур

- MW-001–003a выполняются исходными Python-движками, без replay-only имитации и без переписывания предметных алгоритмов.
- Graph, Timeline, Worlds, State/Memory/Partition, Diff, Source, Evidence и Raw построены только из канонической схемы и серверного `PresentationCatalog`.
- Сохранённые запросы открывают незнакомый результат без предметного importer. Canonical pack, episode export и SavedResearch можно импортировать обратно в те же представления.
- `OBSERVED`, `SIMULATED`, `SYMBOLIC`, `FINITE_MODEL` и `REPLAY` показываются раздельно.
- `StateCapsule` остаётся состоянием предметной машины. `SavedResearch` — append-only журнал исследователя с actors, parent commits и branches.
- Blind episodes не содержат `raw`, `judge`, ответы и вложенные oracle-поля; timeline ограничена `Selection.cursor`. Judge/oracle экспортируется отдельно.

## Запуск

```bash
python3 restore.py  # только после получения GitHub checkpoint; идемпотентно для тех же файлов
npm ci
npm run db:push
npm run dev
```

Сервер и интерфейс: `http://localhost:3000`. Python 3 нужен для исходных исследовательских движков.

Production:

```bash
npm run check
npm run build
npm start
```

Production backend собирается в автономный `dist/boot.js`; исходные движки копируются в `dist/research-engines`. Dockerfile собирает то же приложение в Node + Python runtime без `node_modules` в конечном образе.

## Research API

```text
POST /api/research
GET  /api/research/health
```

Пример:

```json
{
  "op": "project",
  "args": {
    "experiment": "MW-003a",
    "input": {"q": "123", "H": ["YRIX", "YRIXC"], "U": "RD"}
  },
  "actor": "human"
}
```

Python и CLI:

```bash
python3 clients/markov_research.py catalog
python3 clients/markov_research.py project --args @request.json --actor slonik
python3 clients/markov_research.py conformance
```

`MARKOV_RESEARCH_URL` переопределяет endpoint. `UNKNOWN / NO_CAPABILITY` — структурированный ответ, а не авария клиента.

## Conformance

`conformance` выполняет 49 сохранённых проверок:

- MW-001: 20 saved-result hashes;
- MW-002: 22 saved-result hashes;
- MW-003: saved view digest, counterexample и shortest separator;
- MW-003a: равенство ответа MW-003, global bits, 76 classes и separator.

Session flow покрывает create → append human → append Slonik → branch → reopen, а также episode/judge export. Повторный запрос даёт совпадающий canonical result hash.

## Структура

- `contracts/research.ts` — общая каноническая схема;
- `api/research/` — live adapters, normalizer, hashes, dispatcher и exports;
- `api/queries/research.ts`, `db/schema.ts` — append-only Research Session Store;
- `src/components/research/` — универсальные представления без знаний о `hstore`, `JSONB`, `GIN` и именах предметных функций;
- `scripts/copy-engines.mjs` — копирование исходных sibling-движков и сохранённых данных в production `dist/`;
- `clients/markov_research.py` — Python/CLI client;
- `public/` — manifest, service worker и иконки приложения.

React + TypeScript + Vite + Hono + Drizzle ORM + MySQL + React Flow. Шрифты поставляются локально. Интерфейс можно установить как desktop/mobile PWA; HTML и API не кешируются cache-first.
