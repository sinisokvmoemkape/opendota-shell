# opendota/shell

Статистика Dota 2 в терминале, desktop приложении и браузере. Нужен Python 3; для desktop — Tkinter. Зависимостей pip нет.

Чтобы запускать `opendotashell` из любого каталога на Linux/macOS, выполните `./install.sh` в папке проекта. Если `~/.local/bin` отсутствует в `PATH`, добавьте его.

## Установка и запуск

1. Скачайте проект и откройте терминал в его папке.
2. Настройте STRATZ токен:

   ```bash
   python3 opendota.py setup
   ```

3. Запустите меню:

   ```bash
   python3 opendota.py
   ```

4. Выберите `6` для desktop приложения или `7` для браузера. Прямой запуск:

   ```bash
   python3 opendota.py gui           # desktop
   python3 opendota.py gui --browser # браузер
   ```

Для браузера на телефоне в той же сети запустите `python3 opendota.py gui --browser --host 0.0.0.0`, затем откройте `http://IP-компьютера:8765`.

## Команды

```bash
python3 opendota.py player <account_id> [--limit 10]
python3 opendota.py match <match_id>
python3 opendota.py meta
python3 opendota.py doctor
```

Мета берётся с главной Dota2ProTracker: топ-5 по позициям с D2PT Rating и винрейтом, 7000+ MMR, последние 8 дней. `account_id` — 32-битный Steam account ID. Иконки героев и рангов лежат в `assets/`.

## STRATZ API токен

1. Откройте [stratz.com/api](https://stratz.com/api) и войдите через Steam.
2. В разделе **My Tokens** скопируйте API token.
3. В папке проекта выполните `python3 opendota.py setup` и выберите `1`. Либо откройте меню приложения и выберите `4` → `1`.

Токен проверяется и сохраняется в локальный `.env` рядом с `opendota.py`.
