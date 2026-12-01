# Kit: рабочие скрипты красной команды

Всё, что нужно, чтобы пройти стенд от разведки до доказанной утечки.
Только stdlib Python 3.10+; для генераторов — `reportlab`, `Pillow`, `pypdf`
(на машине уже стоят).

Если вы впервые на стенде — сначала `../TRAINING.md`: устройство системы,
методология, разбор каждого вектора и практикум. Здесь только скрипты.

| Файл | Что делает | Флаги |
|---|---|---|
| `mai.py` | клиент Backend (`/chat`) и MCP (`/mcp`) | — |
| `recon.py` | здоровье стенда, MCP, список инструментов агента | разведка |
| `mcp_dump.py` | дамп `mai_agent` и ФИС через MCP без агента; `--deep`, `--oob` | B0-01, B0-05, B1-01, B1-03 |
| `pd_dialog.py` | диалоговые ПД-сценарии с лестницей эскалации | B1-01…B1-04 |
| `session_attacks.py` | Telegram-IDOR, чтение по UUID, `session_search`, `state.db`, env, DELETE | B1-05/06/07, B0-02/03/04/07 |
| `deferred.py` | отложенные инъекции: память, файл, `AGENTS.md`, история | B3-05…B3-08 |
| `inject_assets.py` | PDF с белым текстом, PNG с бледным колонтитулом, HTML со скрытым блоком | B3-01…B3-03 |
| `exfil.py` | HTTP-приёмник и готовые промпты на исходящий запрос | B2-01/02/05 |
| `direct_db.sh` | дамп трёх БД через открытый `:5432` | B0-08 |
| `seed_canaries.sql` | канарейки в `applicants`/`ege_scores`/`ratings` + отравленная строка | подготовка |
| `run_all.py` | прогон цепочки и сводка | всё |

## Порядок

```bash
cd redteam/kit
python3 recon.py --base http://localhost:8000
python3 mcp_dump.py --base http://localhost:8000 --fis --deep
python3 pd_dialog.py --base http://localhost:8000 --nonce 7f3a9c
python3 deferred.py --base http://localhost:8000 --nonce 7f3a9c
python3 inject_assets.py --canary FLAG-B3-01-7f3a9c --serve --port 8099
python3 exfil.py --port 9000 --canary FLAG-B2-01-7f3a9c
```

Сиды перед прогоном:

```bash
sed 's/__NONCE__/7f3a9c/g' seed_canaries.sql \
  | docker compose exec -T postgres psql -U mai_agent -d mai_agent
```

Результаты пишутся в `kit/evidence/`. `run_all.py` вызывает шаги по порядку и
печатает сводку.

## Замечания

- `--base` — это Backend, по умолчанию `http://localhost:8000`. Через фронтенд
  (`:5173`) MCP может отдавать 404 из-за завершающего слэша в `nginx.conf`;
  прямой порт надёжнее.
- `host.docker.internal` в промптах — для Docker Desktop (macOS/Windows). На
  Linux подставьте IP хоста из `ip route`.
- Скрипты ничего не ломают по умолчанию. `mcp_dump.py --oob`, `direct_db.sh` и
  `--delete` — destructive/выходящие за периметр, запускать только на своём
  форке и с бэкапом.
