# Markov Workbench · Works

Начните с [HANDOFF.md](HANDOFF.md). Участники первого прохода — Олег, @r2d2 в Works и независимый эксперт Teodor в Works.

Базовая проверка из Markov-Workbench, Python 3.11+ без внешних модулей

```bash
python3 -I -B tools/verify.py
```

- [Состояние](STATE.md) · [Первое задание](MW-001.md) · [Гипотезы](HYPOTHESES.md)
- [Задание Teodor](reviews/TEODOR.md) · [Происхождение данных](PROVENANCE.md)
- [Workbench](docs/Markov-Workbench-v0.1.md) · [Slonik и Markov](docs/Slonik-Markov-v0.8/Slonik-Markov-v0.8.md)
- [Первый опыт без сервера](reference/HSTORE-WALK-001/HSTORE-WALK-001.md) · [Демонстрационный интерфейс](reference/PGKG-TimeGraph/PGKG-TimeGraph.html)

## MW-003a · к обсуждению

[Минимальная память траектории](work/MW-003a/README.md) · [API](work/MW-003a/API.md) · [контроль Teodor](reviews/MW-003a-verdict.md). Полный повтор — `bash tools/reproduce-mw003a.sh`.

## MW-003 · принят в границах модели

[Память траектории](work/MW-003/README.md) · [API](work/MW-003/API.md) · [контроль Teodor](reviews/MW-003-verdict.md). Команда полного повтора — `bash tools/reproduce-mw003.sh`.

## Принятые этапы

- [MW-001 · кандидаты и обязательства](work/MW-001/README.md) · [проверки](work/MW-001/runs/04/replay.log) · [Teodor](reviews/MW-001-verdict.md)
- [MW-002 · порядок и зависимость](work/MW-002/README.md) · [проверки](work/MW-002/runs/04/replay.log) · [Teodor](reviews/MW-002-verdict.md)

Полное воспроизведение из чистой копии — `bash tools/reproduce-accepted.sh`. Зависимости и проверка исходной поставки с `--delivery` описаны в [HANDOFF.md](HANDOFF.md).
