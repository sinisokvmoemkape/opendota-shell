# opendota/shell

Статистика Dota 2 в терминале, desktop-приложении и браузере.

## Готовые сборки (без установки Python)

Скачайте файл для вашей ОС на странице **[Releases](../../releases)**:

* **Windows:** запустите `OpenDota-Shell-Setup.exe` и следуйте инструкциям установщика (создаст ярлыки в меню «Пуск» и на Рабочем столе).
* **Linux:** сделайте файл исполняемым и запустите:
  ```bash
  chmod +x OpenDota-Shell-x86_64.AppImage
  ./OpenDota-Shell-x86_64.AppImage
  ```
  *(При двойном клике в файловом менеджере автоматически откроется окно терминала).*

---

## Запуск из исходников

Нужен Python 3 (для desktop-режима — Tkinter).

1. Скачайте проект и откройте терминал в его папке.
2. Установите зависимость (опционально, но рекомендуется):
   ```bash
   pip install -r requirements.txt
   ```
   *Нужна только `certifi` для корректной работы HTTPS на некоторых системах. На Linux/macOS работает и без неё (использует системные сертификаты).*
3. Настройте STRATZ токен:
   ```bash
   python3 opendota.py setup
   ```
4. Запустите меню:
   ```bash
   python3 opendota.py
   ```
5. Выберите `6` для desktop-приложения или `7` для браузера. Прямой запуск:
   ```bash
   python3 opendota.py gui           # desktop
   python3 opendota.py gui --browser # браузер
   ```

Чтобы запускать `opendotashell` из любого каталога на Linux/macOS, выполните `./install.sh` в папке проекта (при необходимости добавьте `~/.local/bin` в `PATH`).

Для доступа с телефона в той же сети запустите `python3 opendota.py gui --browser --host 0.0.0.0`, затем откройте `http://IP-компьютера:8765`.

## Команды

```bash
python3 opendota.py player <account_id> [--limit 10]
python3 opendota.py match <match_id>
python3 opendota.py meta
python3 opendota.py doctor
```

* Мета берётся из Dota2ProTracker: пять героев на позицию, 7000+ MMR, последние 8 дней.
* `account_id` — 32-битный Steam account ID. Иконки героев и рангов лежат в `assets/`.

## STRATZ API токен

1. Откройте [stratz.com/api](https://stratz.com/api) и войдите через Steam.
2. В разделе **My Tokens** скопируйте API token.
3. Запустите настройку (`setup` в терминале или пункт `4` → `1` в меню приложения) и вставьте токен.

Токен проверяется и автоматически сохраняется в локальный файл `.env`.
