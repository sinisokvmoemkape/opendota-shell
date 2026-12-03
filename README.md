# opendota/shell

Терминальный просмотр статистики Dota 2. Требуется Python 3; зависимости не нужны.

## Запуск

```bash
python3 opendota.py
```

Откроется меню. Нажмите `m`, чтобы запустить «Мейн детектор»: он показывает пять героев игрока по числу матчей и винрейт.

```bash
python3 opendota.py setup
```

## Команды

```bash
python3 opendota.py player <account_id> [--limit 5]
python3 opendota.py mains <account_id>
python3 opendota.py m <account_id>
python3 opendota.py match <match_id>
python3 opendota.py meta
python3 opendota.py doctor
```

`account_id` — 32-битный Steam ID.

## API

Основной источник — [STRATZ](https://stratz.com/api). Добавьте токен через меню или в `.env` по образцу `.env.example`. `player` и `match` переключаются на OpenDota при ошибке STRATZ; `meta` использует общую статистику OpenDota как запасной вариант.

Мета берёт текущий патч из объявлений Steam и показывает недельный винрейт STRATZ по позициям. Фильтр Immortal — приближение к 7000+ MMR; минимум 100 игр на героя.
