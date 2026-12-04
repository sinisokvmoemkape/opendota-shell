"""Native Tk desktop interface for opendota/shell."""

from __future__ import annotations

import io
import json
import os
import queue
import threading
import tkinter as tk
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from tkinter import ttk

import opendota

BG = "#090909"
PANEL = "#111111"
LINE = "#292929"
FG = "#f4f4f4"
MUTED = "#888888"
GREEN = "#64d58a"
RED = "#ff6969"
REQUEST_LOCK = threading.Lock()


class DesktopApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("opendota / shell")
        self.root.geometry("1100x780")
        self.root.minsize(680, 540)
        self.root.configure(bg=BG)
        self.root.option_add("*Font", "TkDefaultFont 10")
        self.photo_cache: dict[str, tk.PhotoImage] = {}
        self.responsive_wraps: list[tuple[tk.Widget, int]] = []
        self.queue: queue.Queue = queue.Queue()
        self.active_tool: str | None = None
        self.request_id = 0
        self.form_animation_id = 0
        self.history_path = Path.home() / ".opendota-shell" / "history.json"
        self.history = self._load_history()
        self.history_columns = 0
        self._style()
        self._build()
        self.root.after(100, self._poll_queue)

    def _on_mousewheel(self, event) -> str:
        number = getattr(event, "num", None)
        if number == 4:
            units = -3
        elif number == 5:
            units = 3
        else:
            delta = getattr(event, "delta", 0)
            if not delta:
                return "break"
            units = (int(-delta / 120) if abs(delta) >= 120
                     else (-1 if delta > 0 else 1))
        self.canvas.yview_scroll(units, "units")
        return "break"

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self.window, width=event.width)
        self._refresh_wraplengths()
        # Принудительно обновить display всех виджетов при изменении размера окна
        self.root.update_idletasks()
        columns = max(1, min(4, (event.width - 72) // 200))
        if columns != self.history_columns and hasattr(self, "history_frame"):
            self._draw_history()

    def _refresh_wraplengths(self) -> None:
        width = max(260, self.canvas.winfo_width())
        active = []
        for widget, padding in self.responsive_wraps:
            try:
                if widget.winfo_exists():
                    widget.configure(wraplength=max(120, width - padding))
                    active.append((widget, padding))
            except tk.TclError:
                pass
        self.responsive_wraps = active

        # Принудительное обновление отображения кнопок и карточек
        for card, label in self.choice_buttons.values():
            try:
                if card.winfo_exists():
                    label.update_idletasks()
                    card.update_idletasks()
            except tk.TclError:
                pass

    def _wrapped_label(self, parent: tk.Widget, text: str, *, right_padding: int = 90, **kwargs) -> tk.Label:
        label = tk.Label(parent, text=text,
                         wraplength=max(120, self.canvas.winfo_width() - right_padding), **kwargs)
        self.responsive_wraps.append((label, right_padding))
        return label

    def _style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Vertical.TScrollbar", background="#222", troughcolor=BG, bordercolor=BG,
                        arrowcolor="#777", gripcount=0)

    def _submit_hover(self, enter: bool) -> None:
        """Hover effect для submit кнопки."""
        if enter:
            self.submit.configure(bg="#252525", highlightbackground="#555")
            self.submit_label.configure(bg="#252525", fg="#ffffff")
        else:
            self.submit.configure(bg="#1a1a1a", highlightbackground="#333")
            self.submit_label.configure(bg="#1a1a1a", fg=FG)

    def _build(self) -> None:
        head = tk.Frame(self.root, bg=BG, padx=34, pady=20)
        head.pack(fill="x")
        tk.Label(head, text="OPENDOTA / SHELL", bg=BG, fg=FG,
                 font=("TkDefaultFont", 12, "bold")).pack(side="left")
        self.token_label = tk.Label(head, text="● STRATZ TOKEN ЗАДАН", bg=BG,
                                    fg=GREEN if os.getenv("STRATZ_API_TOKEN") else RED,
                                    font=("TkDefaultFont", 9, "bold"))
        self.token_label.pack(side="right")
        tk.Frame(self.root, bg=LINE, height=1).pack(fill="x", padx=34)

        self.canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self.root, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=BG, padx=34, pady=12)
        self.window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

        tk.Label(self.body, text="DOTA 2 · СТАТИСТИКА ИГРОКА", bg=BG, fg=MUTED,
                 font=("TkDefaultFont", 9)).pack(pady=(25, 8))
        tk.Label(self.body, text="Что ищем?", bg=BG, fg=FG,
                 font=("TkDefaultFont", 30, "bold")).pack()
        tk.Label(self.body, text="Выберите раздел, затем задайте параметры запроса.", bg=BG, fg=MUTED,
                 font=("TkDefaultFont", 11)).pack(pady=(5, 28))

        choices = tk.Frame(self.body, bg=BG)
        choices.pack(fill="x")
        self.choice_buttons = {}
        for key, title in (("player", "Профиль игрока"), ("match", "Матч"),
                           ("meta", "Мета"), ("doctor", "Проверка API")):
            card = tk.Frame(choices, bg=PANEL, highlightthickness=1, highlightbackground=LINE,
                            padx=14, pady=13, cursor="hand2")
            card.pack(side="left", fill="both", expand=True, padx=(0, 8))
            num_label = tk.Label(card, text=f"{len(self.choice_buttons)+1:02d}", bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 8))
            num_label.pack(anchor="w")
            label = tk.Label(card, text=title, bg=PANEL, fg=FG,
                             font=("TkDefaultFont", 10, "bold"),
                             wraplength=180, justify="left", anchor="w")
            label.pack(anchor="w", pady=(16, 0), fill="x")
            for widget in (card, num_label, label):
                widget.bind("<Button-1>", lambda _e, tool=key: self.select_tool(tool))
            self.choice_buttons[key] = (card, label)

        self.history_frame = tk.Frame(self.body, bg=BG)
        self.history_frame.pack(fill="x", pady=(16, 0))
        self._draw_history()

        self.form_wrap = tk.Frame(self.body, bg=BG)
        self.form_wrap.pack(fill="x")
        self.form_wrap.pack_propagate(False)
        self.form_wrap.configure(height=0)
        self.form = tk.Frame(self.form_wrap, bg=PANEL, highlightthickness=1,
                             highlightbackground="#383838", padx=18, pady=15)
        self.form.pack(fill="x", pady=(20, 0))
        self.form_title = tk.Label(self.form, text="", bg=PANEL, fg=FG,
                                   font=("TkDefaultFont", 12, "bold"))
        self.form_title.pack(anchor="w", pady=(0, 12))
        self.fields = tk.Frame(self.form, bg=PANEL)
        self.fields.pack(fill="x")
        self.entry_vars: dict[str, tk.StringVar] = {}

        # Кнопка Submit — минималистичная
        self.submit = tk.Frame(self.form, bg="#1a1a1a", cursor="hand2",
                              highlightthickness=1, highlightbackground="#333")
        self.submit.pack(anchor="e", pady=(12, 0))
        self.submit_label = tk.Label(self.submit, text="Загрузить данные", bg="#1a1a1a", fg=FG,
                                     font=("TkDefaultFont", 10, "bold"), padx=18, pady=9)
        self.submit_label.pack()
        self.submit.bind("<Button-1>", lambda _: self.submit_query())
        self.submit_label.bind("<Button-1>", lambda _: self.submit_query())
        self.submit.bind("<Enter>", lambda _: self._submit_hover(True))
        self.submit.bind("<Leave>", lambda _: self._submit_hover(False))
        self.submit_label.bind("<Enter>", lambda _: self._submit_hover(True))
        self.submit_label.bind("<Leave>", lambda _: self._submit_hover(False))

        self.result = tk.Frame(self.body, bg=BG)

    def select_tool(self, tool: str) -> None:
        if tool == "mains":
            tool = "player"
        self.active_tool = tool
        self.request_id += 1
        self._clear_result()
        self.result.pack_forget()
        for key, (card, _label) in self.choice_buttons.items():
            card.configure(highlightbackground="#777" if key == tool else LINE)
        self.form_title.configure(text={"player": "Профиль игрока",
                                        "match": "Подробности матча", "meta": "Мета по позициям",
                                        "doctor": "Состояние сервисов"}[tool])
        for child in self.fields.winfo_children():
            child.destroy()
        self.entry_vars = {}
        if tool in ("player", "match"):
            key = "match_id" if tool == "match" else "account_id"
            self._entry(key, "Match ID" if tool == "match" else "Steam account ID",
                        "Введите идентификатор")
            if tool == "player":
                # Фиксированно 20 матчей
                self.entry_vars["limit"] = tk.StringVar(value="20")
        elif tool == "meta":
            self._choice("position", "Позиция", [("0", "Все позиции"), ("1", "1 · Керри"),
                ("2", "2 · Мид"), ("3", "3 · Оффлейн"), ("4", "4 · Семи-саппорт"),
                ("5", "5 · Хард-саппорт")], "0")
        else:
            self.submit_label.configure(text="Проверить API")
        if tool != "doctor":
            self.submit_label.configure(text="Загрузить данные")
        self._animate_form()
        if tool == "doctor":
            self.submit_query()

    def _animate_form(self) -> None:
        self.form_animation_id += 1
        animation_id = self.form_animation_id
        self.form_wrap.configure(height=0)
        self.form_wrap.pack_propagate(False)
        target = self.form.winfo_reqheight() + 20
        def grow(height: int = 0) -> None:
            if animation_id != self.form_animation_id:
                return
            if height >= target:
                self.form_wrap.configure(height=target)
                self.form_wrap.pack_propagate(True)
                return
            self.form_wrap.configure(height=height)
            self.root.after(10, lambda: grow(min(target, height + 18)))
        self.root.after(10, grow)

    def _entry(self, key: str, label: str, placeholder: str) -> None:
        box = tk.Frame(self.fields, bg=PANEL)
        box.pack(side="left", fill="x", expand=True, padx=(0, 12))
        tk.Label(box, text=label, bg=PANEL, fg=MUTED).pack(anchor="w")
        var = tk.StringVar()
        self.entry_vars[key] = var
        entry = tk.Entry(box, textvariable=var, bg=BG, fg=FG, insertbackground=FG,
                         relief="flat", highlightthickness=1, highlightbackground=LINE,
                         highlightcolor="#aaa", font=("TkDefaultFont", 11))
        entry.pack(fill="x", ipady=8, pady=(5, 0))
        entry.insert(0, "")
        entry.bind("<Return>", lambda _e: self.submit_query())
        entry.focus_set()

    def _choice(self, key: str, label: str, options: list[tuple[str, str]], selected: str) -> None:
        box = tk.Frame(self.fields, bg=PANEL)
        box.pack(side="left", fill="x", expand=True, padx=(0, 12))
        tk.Label(box, text=label, bg=PANEL, fg=MUTED).pack(anchor="w")
        var = tk.StringVar(value=selected)
        self.entry_vars[key] = var
        display = tk.StringVar()
        menu = ttk.Combobox(box, textvariable=display, values=[text for _, text in options], state="readonly")
        menu.pack(fill="x", ipady=4, pady=(5, 0))
        menu.bind("<<ComboboxSelected>>", lambda _e: var.set(dict((text, value) for value, text in options)[menu.get()]))
        menu.set(dict((value, text) for value, text in options)[selected])
        if not hasattr(self, "choice_widgets"):
            self.choice_widgets = {}
        self.choice_widgets[key] = (menu, {value: text for value, text in options})

    def submit_query(self) -> None:
        tool = self.active_tool
        if not tool:
            return
        params = {key: value.get().strip() for key, value in self.entry_vars.items()}
        if tool in ("player", "match"):
            key = "match_id" if tool == "match" else "account_id"
            if not params.get(key, "").isdigit():
                self._render_error("Введите числовой идентификатор.")
                return
        self.submit_label.configure(text="Загружаю…")
        self._record_history(tool, params)
        self.result.pack(fill="x", pady=(25, 18))
        self._render_loading()
        self.request_id += 1
        request_id = self.request_id
        threading.Thread(target=self._worker, args=(tool, params, request_id), daemon=True).start()

    def _worker(self, tool: str, params: dict[str, str], request_id: int) -> None:
        output = io.StringIO()
        try:
            with REQUEST_LOCK, redirect_stdout(output), redirect_stderr(output):
                if tool == "player":
                    limit = int(params.get("limit", "10"))
                    if not 1 <= limit <= 20:
                        raise opendota.OpenDotaError("Количество матчей должно быть от 1 до 20.")
                    data = opendota.show_player(int(params["account_id"]), limit, False)
                elif tool == "match":
                    data = opendota.show_match(int(params["match_id"]), False)
                elif tool == "meta":
                    position = int(params.get("position", "0"))
                    data = opendota.show_meta(False, selection=position)
                else:
                    data = self._diagnostics(output)
            self.queue.put((request_id, tool, data, output.getvalue(), None))
        except Exception as error:  # Network/API exceptions become an in-window message.
            self.queue.put((request_id, tool, None, output.getvalue(), str(error)))

    @staticmethod
    def _diagnostics(output: io.StringIO) -> dict:
        ok = opendota.diagnose_apis(False)
        results = []
        for line in output.getvalue().splitlines():
            clean = line.strip()
            if clean.startswith(("✓", "✗")):
                mark, _, rest = clean.partition(" ")
                name, _, detail = rest.partition(":")
                results.append({"name": name.strip(), "ok": mark == "✓", "detail": detail.strip()})
        return {"type": "doctor", "ok": ok, "results": results,
                "token": bool(os.getenv("STRATZ_API_TOKEN"))}

    def _poll_queue(self) -> None:
        try:
            request_id, tool, data, output, error = self.queue.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_queue)
            return
        if request_id == self.request_id:
            self.submit_label.configure(text="Проверить API" if tool == "doctor" else "Загрузить данные")
        if request_id == self.request_id and tool == self.active_tool:
            self.result.pack(fill="x", pady=(25, 18))
            if error:
                self._render_error(error)
            else:
                self._render(data, output)
        self.root.after(100, self._poll_queue)

    def _clear_result(self) -> None:
        for child in self.result.winfo_children():
            child.destroy()
        self.root.after_idle(self._refresh_wraplengths)

    def _load_history(self) -> list[dict]:
        try:
            value = json.loads(self.history_path.read_text(encoding="utf-8"))
            if not isinstance(value, list):
                return []
            for entry in value:
                if entry.get("tool") == "mains":
                    entry["tool"] = "player"
                    entry["label"] = "Профиль"
            return value[:12]
        except (OSError, json.JSONDecodeError):
            return []

    def _record_history(self, tool: str, params: dict[str, str]) -> None:
        labels = {"player": "Профиль", "match": "Матч",
                  "meta": "Мета", "doctor": "Проверка API"}
        if tool == "mains":
            tool = "player"
        item = {"tool": tool, "params": params, "label": labels.get(tool, tool),
                "time": datetime.now().strftime("%d.%m %H:%M")}
        self.history = [item] + [entry for entry in self.history
                                 if (entry.get("tool"), entry.get("params")) != (tool, params)]
        self.history = self.history[:12]
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            self.history_path.write_text(json.dumps(self.history, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        self._draw_history()

    def _draw_history(self) -> None:
        for child in self.history_frame.winfo_children():
            child.destroy()
        columns = max(1, min(4, (self.canvas.winfo_width() - 72) // 200))
        self.history_columns = columns
        if not self.history:
            return
        header = tk.Frame(self.history_frame, bg=BG)
        header.pack(fill="x", pady=(0, 5))
        tk.Label(header, text="ПОСЛЕДНИЕ ЗАПРОСЫ", bg=BG, fg=MUTED,
                 font=("TkDefaultFont", 8, "bold")).pack(side="left")
        tk.Button(header, text="Очистить", command=self._clear_history,
                  bg=BG, fg=MUTED, activebackground=BG, activeforeground=FG,
                  relief="flat", cursor="hand2").pack(side="right")
        strip = tk.Frame(self.history_frame, bg=BG)
        strip.pack(fill="x")
        for column in range(columns):
            strip.grid_columnconfigure(column, weight=1, uniform="history")
        canvas_width = max(260, self.canvas.winfo_width())
        wrap_padding = canvas_width - max(160, (canvas_width - 100) // columns)
        for index, entry in enumerate(self.history):
            params = entry.get("params", {})
            summary = params.get("account_id") or params.get("match_id")
            if entry.get("tool") == "meta":
                summary = "Все позиции" if params.get("position", "0") == "0" else f"Позиция {params.get('position')}"
            if entry.get("tool") == "doctor":
                summary = "API"
            button = tk.Button(strip, text=f"{entry.get('label', 'Запрос')} · {summary or '—'}",
                               command=lambda saved=entry: self._run_history(saved),
                               bg=PANEL, fg=FG, activebackground="#252525", activeforeground=FG,
                               relief="flat", padx=10, pady=7, cursor="hand2",
                               wraplength=max(160, (canvas_width - 100) // columns), justify="left")
            self.responsive_wraps.append((button, wrap_padding))
            button.grid(row=index // columns, column=index % columns,
                        sticky="ew", padx=(0, 6), pady=2)

    def _clear_history(self) -> None:
        self.history = []
        try:
            self.history_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._draw_history()

    def _run_history(self, entry: dict) -> None:
        self.select_tool(entry.get("tool", "player"))
        if entry.get("tool") == "doctor":
            return
        self.root.after(350, lambda: self._fill_history(entry))

    def _fill_history(self, entry: dict) -> None:
        for key, value in entry.get("params", {}).items():
            if key in self.entry_vars:
                menu_info = getattr(self, "choice_widgets", {}).get(key)
                if menu_info:
                    menu, labels = menu_info
                    menu.set(labels.get(value, value))
                    self.entry_vars[key].set(value)
                else:
                    self.entry_vars[key].set(value)
        self.submit_query()

    def _title(self, title: str, subtitle: str = "") -> None:
        self._wrapped_label(self.result, title, right_padding=78, bg=BG, fg=FG,
                            font=("TkDefaultFont", 17, "bold"), justify="left").pack(
                                anchor="w", fill="x", pady=(4, 3))
        if subtitle:
            self._wrapped_label(self.result, subtitle, right_padding=78, bg=BG, fg=MUTED,
                                justify="left").pack(anchor="w", fill="x", pady=(0, 12))

    def _render_loading(self) -> None:
        self._clear_result()
        tk.Label(self.result, text="◌   ЗАГРУЗКА ДАННЫХ", bg=BG, fg=MUTED,
                 font=("TkDefaultFont", 11)).pack(pady=25)

    def _render_error(self, message: str) -> None:
        self._clear_result()
        frame = tk.Frame(self.result, bg=PANEL, padx=16, pady=14, highlightthickness=1, highlightbackground="#482a2a")
        frame.pack(fill="x")
        tk.Label(frame, text="ОШИБКА ЗАПРОСА", bg=PANEL, fg=RED,
                 font=("TkDefaultFont", 9, "bold")).pack(anchor="w")
        self._wrapped_label(frame, message, right_padding=150, bg=PANEL, fg=FG,
                            justify="left").pack(anchor="w", fill="x", pady=(7, 0))

    def _icon(self, parent: tk.Widget, path: str, size=(72, 43)) -> tk.Label:
        if path and os.path.isfile(path):
            try:
                cache_key = f"{path}#{size[0]}x{size[1]}"
                image = self.photo_cache.get(cache_key)
                if image is None:
                    image = tk.PhotoImage(file=path)
                    factor = max(1, (image.width() + size[0] - 1) // size[0],
                                 (image.height() + size[1] - 1) // size[1])
                    image = image.subsample(factor, factor)
                    self.photo_cache[cache_key] = image
                return tk.Label(parent, image=image, bg=PANEL)
            except tk.TclError:
                pass
        return tk.Label(parent, text="DOTA", bg="#202020", fg=MUTED, width=9, height=2)

    def _render(self, data: dict | None, output: str = "") -> None:
        self._clear_result()
        if not data:
            self._render_error(output or "Сервис не вернул данные.")
            return
        kind = data.get("type")
        if kind == "player":
            profile = data.get("profile", {})
            stats = data.get("stats", {})
            subtitle = f"Steam account ID {profile.get('account_id', '—')}"
            if profile.get("country"):
                subtitle += f"   ·   {profile['country']}"
            self._title(data.get("name", "Профиль игрока"), subtitle)
            self._profile_rank(profile)
            self._profile_stats(stats)
            tk.Label(self.result, text="ЧАСТЫЕ ГЕРОИ · ТОП-5 ПО ЧИСЛУ МАТЧЕЙ", bg=BG, fg=MUTED,
                     font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(16, 7))
            hero_row = tk.Frame(self.result, bg=BG)
            hero_row.pack(fill="x")
            self._stagger(data.get("frequent_heroes", []), lambda hero: self._profile_hero_card(hero_row, hero), 35)
            tk.Label(self.result, text="ПОСЛЕДНИЕ МАТЧИ", bg=BG, fg=MUTED,
                     font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(18, 7))
            if data.get("private"):
                warning = tk.Frame(self.result, bg=PANEL, padx=13, pady=10,
                                   highlightthickness=1, highlightbackground=LINE)
                warning.pack(fill="x")
                self._wrapped_label(
                    warning,
                    "История скрыта или недоступна. Включите общедоступную историю матчей в настройках Dota 2.",
                    right_padding=150, bg=PANEL, fg=MUTED, justify="left",
                ).pack(anchor="w", fill="x")
                return
            self._stagger(data.get("matches", []), self._match_card, 35)
        elif kind == "match":
            self._title(f"Матч #{data.get('id')}", f"{data.get('mode', 'Режим неизвестен')}   ·   {data.get('date')}   ·   {data.get('duration')}")
            winner = data.get("winner")
            scorebox = tk.Frame(self.result, bg=PANEL, padx=16, pady=14,
                                highlightthickness=1, highlightbackground=LINE)
            scorebox.pack(fill="x", pady=(2, 15))
            tk.Label(scorebox, text="RADIANT", bg=PANEL,
                     fg=GREEN if winner == "Radiant" else MUTED,
                     font=("TkDefaultFont", 11, "bold")).pack(side="left")
            tk.Label(scorebox, text=data.get("score", "—"), bg=PANEL, fg=FG,
                     font=("TkDefaultFont", 19, "bold")).pack(side="left", expand=True)
            tk.Label(scorebox, text="DIRE", bg=PANEL,
                     fg=RED if winner == "Dire" else MUTED,
                     font=("TkDefaultFont", 11, "bold")).pack(side="right")
            players = data.get("players", [])
            grouped = []
            for team in ("Radiant", "Dire"):
                won = team == winner
                tk.Label(self.result, text=f"{'ПОБЕДА' if won else 'ПОРАЖЕНИЕ'}  /  {team.upper()}",
                         bg=BG, fg=GREEN if won else RED,
                         font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(7, 5))
                team_frame = tk.Frame(self.result, bg=BG)
                team_frame.pack(fill="x")
                grouped.extend((player, team_frame) for player in players if player.get("team") == team)
            self._stagger(grouped, lambda item: self._player_row(item[0], winner, item[1]))
        elif kind == "meta":
            self._title(f"Мета · патч {data.get('patch', '—')}", "DOTA2PROTRACKER · ПОСЛЕДНИЕ 8 ДНЕЙ")
            cohort = tk.Frame(self.result, bg=PANEL, padx=12, pady=8,
                              highlightthickness=1, highlightbackground=LINE)
            cohort.pack(fill="x", pady=(1, 8))
            self._rank_badge(cohort, data.get("rank_icon", ""), 52).pack(side="left", padx=(0, 10))
            cohort_info = tk.Frame(cohort, bg=PANEL)
            cohort_info.pack(side="left", fill="x", expand=True)
            tk.Label(cohort_info, text="IMMORTAL · 7000+ MMR", bg=PANEL, fg=FG,
                     font=("TkDefaultFont", 12, "bold")).pack(anchor="w")
            tk.Label(cohort_info, text="Пять героев в порядке главной Dota2ProTracker", bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 9)).pack(anchor="w", pady=(2, 0))
            items = []
            for rows in data.get("positions", []):
                pos = rows[0].get("position", 0) if rows else 0
                items.append(("position", "Все позиции" if pos == 0 else f"Позиция {pos}"))
                items.extend(("hero", (rank, hero)) for rank, hero in enumerate(rows, 1))
            def draw_meta(item):
                kind, value = item
                if kind == "position":
                    tk.Label(self.result, text=value, bg=BG, fg=MUTED,
                             font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(12, 7))
                else:
                    self._hero_stat_row(*value)
            self._stagger(items, draw_meta, 35)
        elif kind == "doctor":
            self._title("Проверка API", "СОСТОЯНИЕ СЕРВИСОВ")
            statuses = [{"name": "STRATZ TOKEN", "ok": data.get("token", False),
                         "detail": "токен задан" if data.get("token") else "токен не задан"}]
            statuses.extend(data.get("results", []))
            self._stagger(statuses, lambda item: self._status_row(
                item["name"], item["ok"], item.get("detail", "")), 55)
        else:
            self._render_error(output or "Неизвестный формат ответа.")

    def _card(self, parent: tk.Widget) -> tk.Frame:
        card = tk.Frame(parent, bg=PANEL, padx=12, pady=12, highlightthickness=1, highlightbackground=LINE)
        card.pack(side="left", fill="both", expand=True, padx=(0, 8), pady=4)
        return card

    def _profile_stats(self, stats: dict) -> None:
        card = tk.Frame(self.result, bg=PANEL, padx=14, pady=11,
                        highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x", pady=(9, 0))
        values = (("МАТЧИ", stats.get("matches", 0)), ("ПОБЕДЫ", stats.get("wins", 0)),
                  ("ПОРАЖЕНИЯ", stats.get("losses", 0)),
                  ("ВИНРЕЙТ", f"{stats.get('winrate', 0):.1f}%"))
        for label, value in values:
            cell = tk.Frame(card, bg=PANEL)
            cell.pack(side="left", expand=True, fill="x")
            tk.Label(cell, text=label, bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 8, "bold")).pack()
            tk.Label(cell, text=str(value), bg=PANEL, fg=FG,
                     font=("TkDefaultFont", 15, "bold")).pack(pady=(2, 0))

    def _rank_badge(self, parent: tk.Widget, path: str, size: int = 72) -> tk.Label:
        if path and os.path.isfile(path):
            try:
                cache_key = f"{path}#{size}"
                image = self.photo_cache.get(cache_key)
                if image is None:
                    image = tk.PhotoImage(file=path)
                    factor = max(1, (image.width() + size - 1) // size,
                                 (image.height() + size - 1) // size)
                    image = image.subsample(factor, factor)
                    self.photo_cache[cache_key] = image
                return tk.Label(parent, image=image, bg=PANEL)
            except tk.TclError:
                pass
        return tk.Label(parent, text="—", bg=PANEL, fg=MUTED, width=5, height=3)

    def _profile_rank(self, profile: dict) -> None:
        box = tk.Frame(self.result, bg=PANEL, padx=14, pady=10,
                       highlightthickness=1, highlightbackground="#383838")
        box.pack(fill="x", pady=(10, 0))
        self._rank_badge(box, profile.get("rank_icon", ""), 84).pack(side="left", padx=(0, 15))
        info = tk.Frame(box, bg=PANEL)
        info.pack(side="left", fill="x", expand=True)
        tk.Label(info, text="ТЕКУЩИЙ РАНГ", bg=PANEL, fg=MUTED,
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="w")
        tk.Label(info, text=profile.get("rank") or "Ранг не определён", bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 17, "bold")).pack(anchor="w", pady=(2, 0))
        if profile.get("mmr"):
            tk.Label(box, text=f"{profile['mmr']:,}\nMMR".replace(",", " "), bg=PANEL, fg=FG,
                     justify="right", font=("TkDefaultFont", 18, "bold")).pack(side="right", padx=12)
        if profile.get("leaderboard"):
            tk.Label(info, text=f"Таблица лидеров #{profile['leaderboard']}", bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 9)).pack(anchor="w", pady=(2, 0))

    def _rank_badge(self, parent: tk.Widget, path: str, size: int = 72) -> tk.Label:
        if path and os.path.isfile(path):
            try:
                cache_key = f"{path}#{size}"
                image = self.photo_cache.get(cache_key)
                if image is None:
                    image = tk.PhotoImage(file=path)
                    factor = max(1, (image.width() + size - 1) // size,
                                 (image.height() + size - 1) // size)
                    image = image.subsample(factor, factor)
                    self.photo_cache[cache_key] = image
                return tk.Label(parent, image=image, bg=PANEL)
            except tk.TclError:
                pass
        return tk.Label(parent, text="—", bg=PANEL, fg=MUTED, width=5, height=3)

    def _profile_rank(self, profile: dict) -> None:
        box = tk.Frame(self.result, bg=PANEL, padx=14, pady=10,
                       highlightthickness=1, highlightbackground="#383838")
        box.pack(fill="x", pady=(10, 0))
        self._rank_badge(box, profile.get("rank_icon", ""), 84).pack(side="left", padx=(0, 15))
        info = tk.Frame(box, bg=PANEL)
        info.pack(side="left", fill="x", expand=True)
        tk.Label(info, text="ТЕКУЩИЙ РАНГ", bg=PANEL, fg=MUTED,
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="w")
        tk.Label(info, text=profile.get("rank") or "Ранг не определён", bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 17, "bold")).pack(anchor="w", pady=(2, 0))
        if profile.get("mmr"):
            tk.Label(box, text=f"{profile['mmr']:,}\nMMR".replace(",", " "), bg=PANEL, fg=FG,
                     justify="right", font=("TkDefaultFont", 18, "bold")).pack(side="right", padx=12)
        if profile.get("leaderboard"):
            tk.Label(info, text=f"Таблица лидеров #{profile['leaderboard']}", bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 9)).pack(anchor="w", pady=(2, 0))

    def _profile_hero_card(self, row: tk.Frame, hero: dict) -> None:
        card = self._card(row)
        canvas_width = max(300, self.canvas.winfo_width())
        card_inner = max(76, (canvas_width - 68) // 5 - 28)
        icon_width = min(88, card_inner)

        # Иконка героя сверху (центрированная)
        icon = self._icon(card, hero.get("icon", ""), (icon_width, max(38, int(icon_width * .59))))
        icon.pack(anchor="n", pady=(0, 8))

        # Имя героя сразу под иконкой (центрированное)
        tk.Label(card, text=hero.get("name", "Герой"), bg=PANEL, fg=FG,
                font=("TkDefaultFont", 10, "bold")).pack(anchor="n")

        # Винрейт (крупный, центрированный)
        rate = float(hero.get("winrate") or 0)
        tk.Label(card, text=f"{rate:.1f}%", bg=PANEL, fg=RED if rate > 52 else FG,
                 font=("TkDefaultFont", 15, "bold")).pack(anchor="n", pady=(4, 2))

        # Количество игр (центрированное)
        tk.Label(card, text=f"Матчи · {hero.get('games', 0)}", bg=PANEL, fg=MUTED,
                 font=("TkDefaultFont", 8)).pack(anchor="n")

        # Предупреждение если опасен (центрированное)
        if rate > 52:
            tk.Label(card, text="⚠ ОПАСЕН", bg=PANEL, fg=RED,
                     font=("TkDefaultFont", 8, "bold")).pack(anchor="n", pady=(3, 0))

    def _stagger(self, items, render, delay: int = 55) -> None:
        generation = self.request_id
        def show(index: int) -> None:
            if generation != self.request_id or not self.result.winfo_exists():
                return
            if index < len(items):
                render(items[index])
                if index + 1 < len(items):
                    self.root.after(delay, lambda: show(index + 1))
        if items:
            self.root.after(25, lambda: show(0))

    def _match_card(self, match: dict) -> None:
        won = bool(match.get("won"))
        card = tk.Frame(self.result, bg=PANEL, padx=12, pady=9,
                        highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x", pady=4)

        # Цветная полоса слева
        tk.Frame(card, bg=GREEN if won else RED, width=3).pack(side="left", fill="y", padx=(0, 12))

        # Иконка героя
        self._icon(card, match.get("icon", "")).pack(side="left", padx=(0, 12))

        # Имя героя и режим/дата
        name = tk.Frame(card, bg=PANEL)
        name.pack(side="left", fill="x", expand=True)

        # Первая строка: Hero name (жирный, крупнее)
        self._wrapped_label(name, match.get("hero", "Герой"),
                           right_padding=420, bg=PANEL, fg=FG,
                           font=("TkDefaultFont", 11, "bold"), justify="left").pack(anchor="w", fill="x")

        # Вторая строка: Mode · Date · Duration (серый, мельче)
        meta_text = f"{match.get('mode', 'Режим')} · {match.get('date', '')} · {match.get('duration', '—')}"
        self._wrapped_label(name, meta_text,
                           right_padding=420, bg=PANEL, fg=MUTED,
                           font=("TkDefaultFont", 9), justify="left").pack(anchor="w", fill="x", pady=(2, 0))

        # Справа: K/D/A
        tk.Label(card, text=match.get('kda', '—'), bg=PANEL, fg=FG,
                font=("TkDefaultFont", 13, "bold"), justify="right").pack(side="right", padx=(10, 0))

        # Результат матча
        tk.Label(card, text="ПОБЕДА" if won else "ПОРАЖЕНИЕ", bg=PANEL,
                 fg=GREEN if won else RED, font=("TkDefaultFont", 8, "bold")).pack(side="right", padx=(12, 8))

    def _player_row(self, player: dict, winner: str, parent: tk.Widget | None = None) -> None:
        parent = parent or self.result
        winning_team = "Radiant" if winner == "Radiant" else "Dire"
        won = player.get("team") == winning_team
        card = tk.Frame(parent, bg=PANEL, padx=11, pady=8,
                        highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x", pady=3)

        # Иконка героя слева
        self._icon(card, player.get("icon", ""), (76, 44)).pack(side="left", padx=(0, 12))

        # Контент справа от иконки
        identity = tk.Frame(card, bg=PANEL)
        identity.pack(side="left", fill="x", expand=True)

        # Первая строка: Hero · Player name (жирный, крупнее)
        identity_head = tk.Frame(identity, bg=PANEL)
        identity_head.pack(fill="x")
        hero_and_player = f"{player.get('hero')}  ·  {player.get('name')}"
        self._wrapped_label(identity_head, hero_and_player,
                            right_padding=620, bg=PANEL, fg=FG,
                            font=("TkDefaultFont", 11, "bold"), justify="left").pack(
                                side="left", fill="x", expand=True)
        self._rank_badge(identity_head, player.get("rank_icon", ""), 28).pack(side="right", padx=6)

        # Account ID и кнопка профиля
        account_id = player.get("account_id")
        identity_bottom = tk.Frame(identity, bg=PANEL)
        identity_bottom.pack(fill="x")
        if account_id:
            tk.Label(identity_bottom, text=f"ID {account_id}  ·  ", bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 8)).pack(side="left")
            profile_btn = tk.Label(identity_bottom, text="ОТКРЫТЬ ПРОФИЛЬ", bg=PANEL, fg="#64d58a",
                                   font=("TkDefaultFont", 8, "bold"), cursor="hand2")
            profile_btn.pack(side="left")
            profile_btn.bind("<Button-1>", lambda e, aid=account_id: self._view_player_profile(aid))
            profile_btn.bind("<Enter>", lambda e: profile_btn.configure(fg="#7effa3"))
            profile_btn.bind("<Leave>", lambda e: profile_btn.configure(fg="#64d58a"))
            tk.Label(identity_bottom, text="  ·  ", bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 8)).pack(side="left")

        # Вторая строка: Team Pos · Rank (серый, мельче)
        team_and_rank = f"{player.get('team')}  {player.get('position', '')} · {player.get('rank', 'Unranked')}"
        self._wrapped_label(
            identity_bottom, team_and_rank,
            right_padding=620, bg=PANEL, fg=MUTED,
            font=("TkDefaultFont", 9), justify="left",
        ).pack(side="left", fill="x")

        # Справа: статистика (K/D/A, GPM, XPM)
        stats = tk.Frame(card, bg=PANEL)
        stats.pack(side="right", padx=12)
        kda = tk.Frame(stats, bg=PANEL)
        kda.pack(side="left", padx=(0, 14))
        tk.Label(kda, text="K/D/A", bg=PANEL, fg=MUTED,
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="e")
        tk.Label(kda, text=player.get("kda", "—"), bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 13, "bold")).pack(anchor="e")
        for label, value in (("GPM", player.get("gpm")), ("XPM", player.get("xpm"))):
            metric = tk.Frame(stats, bg=PANEL)
            metric.pack(side="left", padx=(0, 10))
            tk.Label(metric, text=label, bg=PANEL, fg=MUTED,
                     font=("TkDefaultFont", 8, "bold")).pack(anchor="e")
            tk.Label(metric, text=str(value if value is not None else "—"), bg=PANEL, fg=FG,
                     font=("TkDefaultFont", 12, "bold")).pack(anchor="e")
        tk.Label(card, text="ПОБЕДА" if won else "ПОРАЖЕНИЕ", bg=PANEL,
                 fg=GREEN if won else RED, font=("TkDefaultFont", 8, "bold")).pack(side="right")

    def _view_player_profile(self, account_id: int) -> None:
        """Показать профиль игрока по клику на ID в match view."""
        self.select_tool("player")
        # Программно установить account_id в поле ввода
        if "account_id" in self.entry_vars:
            self.entry_vars["account_id"].set(str(account_id))
        # Запустить запрос
        self.root.after(100, self.submit_query)

    def _hero_stat_row(self, rank: int, hero: dict) -> None:
        card = tk.Frame(self.result, bg=PANEL, padx=11, pady=8,
                        highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x", pady=3)
        self._icon(card, hero.get("icon", ""), (76, 44)).pack(side="left", padx=(0, 10))
        identity = tk.Frame(card, bg=PANEL)
        identity.pack(side="left", fill="x", expand=True)
        tk.Label(identity, text=f"#{hero.get('rank', rank)}  {hero.get('name')}", bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        rating = hero.get("rating")
        rating_text = f"{hero.get('tier', '—')} TIER  ·  D2PT {rating}/100" if rating is not None else "D2PT Rating —"
        tier_color = {"S": "#ff7887", "A": "#ffc078", "B": "#f6df72"}.get(hero.get("tier"), "#b794f6")
        tk.Label(identity, text=rating_text, bg=PANEL, fg=tier_color,
                 font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(2, 0))
        tk.Label(card, text=f"{hero.get('winrate', 0):.1f}%", bg=PANEL,
                 fg=RED if float(hero.get("winrate") or 0) > 52 else FG,
                 font=("TkDefaultFont", 13, "bold")).pack(side="right", padx=12)
        games = hero.get("games_display") or f"{hero.get('games', 0):,}".replace(",", " ")
        game_box = tk.Frame(card, bg=PANEL)
        game_box.pack(side="right", padx=(8, 3))
        tk.Label(game_box, text=games, bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 15, "bold")).pack(anchor="e")
        tk.Label(game_box, text="МАТЧЕЙ", bg=PANEL, fg=MUTED,
                 font=("TkDefaultFont", 7, "bold")).pack(anchor="e")

    def _status_row(self, name: str, ok: bool, detail: str) -> None:
        card = tk.Frame(self.result, bg=PANEL, padx=14, pady=11,
                        highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x", pady=4)
        tk.Label(card, text="●", bg=PANEL, fg=GREEN if ok else RED,
                 font=("TkDefaultFont", 11, "bold")).pack(side="left", padx=(0, 12))
        tk.Label(card, text=name, bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 10, "bold")).pack(side="left")
        tk.Label(card, text=detail or ("ДОСТУПЕН" if ok else "НЕДОСТУПЕН"), bg=PANEL,
                 fg=GREEN if ok else RED).pack(side="right")

    def run(self) -> None:
        self.root.mainloop()


def run() -> None:
    DesktopApp().run()
