#!/usr/bin/env python3
import datetime
import os
import sqlite3
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

APP_ID = "ua.local.Komunalka"

METERS = [
    ("electricity_day", "Электричество (день)", "кВт·ч"),
    ("electricity_night", "Электричество (ночь)", "кВт·ч"),
    ("cold_water", "Холодная вода", "м³"),
    ("hot_water", "Горячая вода", "м³"),
    ("gas", "Газ", "м³"),
]

# Услуги с фиксированной ежемесячной суммой (включаются переключателем для каждого жильца)
SERVICES = [
    ("gas_delivery", "Доставка газа"),
    ("garbage", "Вывоз мусора"),
    ("water_delivery", "Доставка воды"),
]

MONTHS = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]

CURRENCY = "₴"


# ---------- Данные ----------
def db_path():
    folder = GLib.get_user_data_dir()
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "komunalka.db")


def db():
    conn = sqlite3.connect(db_path())
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = db()
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tariffs ("
            "meter TEXT PRIMARY KEY, price REAL NOT NULL DEFAULT 0)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS readings ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
            "meter TEXT NOT NULL, year INTEGER NOT NULL, month INTEGER NOT NULL,"
            "value REAL NOT NULL,"
            "UNIQUE(user_id, meter, year, month))"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS user_services ("
            "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
            "service TEXT NOT NULL, PRIMARY KEY(user_id, service))"
        )
        for key, _, _ in METERS:
            conn.execute("INSERT OR IGNORE INTO tariffs(meter, price) VALUES (?, 0)", (key,))
        for key, _ in SERVICES:
            conn.execute("INSERT OR IGNORE INTO tariffs(meter, price) VALUES (?, 0)", (key,))
        # перенос старых данных: «Электричество» -> «Электричество (день)»
        conn.execute(
            "UPDATE OR IGNORE readings SET meter='electricity_day' WHERE meter='electricity'"
        )
        conn.execute("DELETE FROM readings WHERE meter='electricity'")
        conn.execute(
            "UPDATE tariffs SET price=(SELECT price FROM tariffs WHERE meter='electricity') "
            "WHERE meter='electricity_day' AND price=0 "
            "AND EXISTS (SELECT 1 FROM tariffs WHERE meter='electricity')"
        )
        conn.execute("DELETE FROM tariffs WHERE meter='electricity'")
    conn.close()


def query(sql, args=(), one=False, write=False):
    conn = db()
    try:
        with conn:
            cur = conn.execute(sql, args)
            if write:
                return cur.lastrowid
            return cur.fetchone() if one else cur.fetchall()
    finally:
        conn.close()


def get_users():
    return query("SELECT id, name FROM users ORDER BY id")


def add_user(name):
    return query("INSERT INTO users(name) VALUES (?)", (name,), write=True)


def delete_user(uid):
    query("DELETE FROM users WHERE id = ?", (uid,), write=True)


def get_tariffs():
    return dict(query("SELECT meter, price FROM tariffs"))


def set_tariff(meter, price):
    query("UPDATE tariffs SET price = ? WHERE meter = ?", (price, meter), write=True)


def get_enabled_services(uid):
    rows = query("SELECT service FROM user_services WHERE user_id = ?", (uid,))
    return {r[0] for r in rows}


def set_service(uid, service, enabled):
    if enabled:
        query("INSERT OR IGNORE INTO user_services(user_id, service) VALUES (?, ?)",
              (uid, service), write=True)
    else:
        query("DELETE FROM user_services WHERE user_id = ? AND service = ?",
              (uid, service), write=True)


def get_reading(uid, meter, year, month):
    row = query(
        "SELECT value FROM readings WHERE user_id=? AND meter=? AND year=? AND month=?",
        (uid, meter, year, month), one=True,
    )
    return row[0] if row else None


def get_previous_reading(uid, meter, year, month):
    row = query(
        "SELECT value FROM readings WHERE user_id=? AND meter=? "
        "AND (year*12+month) < ? ORDER BY (year*12+month) DESC LIMIT 1",
        (uid, meter, year * 12 + month), one=True,
    )
    return row[0] if row else None


def save_reading(uid, meter, year, month, value):
    if value is None:
        query(
            "DELETE FROM readings WHERE user_id=? AND meter=? AND year=? AND month=?",
            (uid, meter, year, month), write=True,
        )
    else:
        query(
            "INSERT INTO readings(user_id, meter, year, month, value) VALUES (?,?,?,?,?) "
            "ON CONFLICT(user_id, meter, year, month) DO UPDATE SET value=excluded.value",
            (uid, meter, year, month, value), write=True,
        )


def fmt(x, digits=2, group=True):
    if x is None:
        return "—"
    s = f"{x:,.{digits}f}" if group else f"{x:.{digits}f}"
    if group:
        s = s.replace(",", " ")
    return s.rstrip("0").rstrip(".") if "." in s else s


def parse_number(text):
    return float(text.strip().replace(",", ".").replace(" ", ""))


# ---------- Интерфейс ----------
class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Коммуналка",
                         default_width=980, default_height=680)
        today = datetime.date.today()
        self.user_id = None
        self.year = today.year
        self.month = today.month
        self._building = False

        # --- боковая панель ---
        self.user_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.user_list.add_css_class("navigation-sidebar")
        self.user_list.connect("row-selected", self.on_row_selected)

        add_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Добавить жильца")
        add_btn.connect("clicked", self.on_add_user)
        del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Удалить жильца")
        del_btn.connect("clicked", self.on_delete_user)

        sb_header = Adw.HeaderBar()
        sb_header.pack_start(add_btn)
        sb_header.pack_end(del_btn)

        sb_scroll = Gtk.ScrolledWindow(vexpand=True)
        sb_scroll.set_child(self.user_list)

        sb_toolbar = Adw.ToolbarView()
        sb_toolbar.add_top_bar(sb_header)
        sb_toolbar.set_content(sb_scroll)
        sidebar_page = Adw.NavigationPage.new(sb_toolbar, "Жильцы")

        # --- основная область ---
        prev_btn = Gtk.Button(icon_name="go-previous-symbolic")
        prev_btn.connect("clicked", lambda *_: self.shift_month(-1))
        next_btn = Gtk.Button(icon_name="go-next-symbolic")
        next_btn.connect("clicked", lambda *_: self.shift_month(1))
        self.month_label = Gtk.Label(width_chars=16)
        self.month_label.add_css_class("heading")

        nav = Gtk.Box(spacing=6)
        nav.append(prev_btn)
        nav.append(self.month_label)
        nav.append(next_btn)

        tariff_btn = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text="Тарифы")
        tariff_btn.connect("clicked", self.on_tariffs)

        header = Adw.HeaderBar()
        header.set_title_widget(nav)
        header.pack_end(tariff_btn)

        self.body = Adw.Bin()
        c_toolbar = Adw.ToolbarView()
        c_toolbar.add_top_bar(header)
        c_toolbar.set_content(self.body)
        content_page = Adw.NavigationPage.new(c_toolbar, "Показания")

        split = Adw.NavigationSplitView()
        split.set_sidebar(sidebar_page)
        split.set_content(content_page)
        split.set_min_sidebar_width(200)
        split.set_max_sidebar_width(260)

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(split)
        self.set_content(self.toasts)

        self.refresh_sidebar()
        self.refresh_body()

    # ----- утилиты -----
    def toast(self, text):
        self.toasts.add_toast(Adw.Toast.new(text))

    def shift_month(self, delta):
        idx = self.year * 12 + (self.month - 1) + delta
        self.year, self.month = idx // 12, idx % 12 + 1
        self.refresh_body()

    def refresh_later(self):
        def run():
            self.refresh_body()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(run)

    # ----- боковая панель -----
    def refresh_sidebar(self):
        self._building = True
        row = self.user_list.get_first_child()
        while row is not None:
            self.user_list.remove(row)
            row = self.user_list.get_first_child()

        users = get_users()
        ids = [u[0] for u in users]
        if not users:
            self.user_id = None
        elif self.user_id not in ids:
            self.user_id = ids[0]

        for uid, name in users:
            row = Gtk.ListBoxRow()
            row.uid = uid
            label = Gtk.Label(label=name, xalign=0, margin_top=10, margin_bottom=10,
                              margin_start=8, margin_end=8)
            row.set_child(label)
            self.user_list.append(row)
            if uid == self.user_id:
                self.user_list.select_row(row)
        self._building = False

    def on_row_selected(self, _listbox, row):
        if self._building or row is None:
            return
        self.user_id = row.uid
        self.refresh_body()

    # ----- диалоги -----
    def on_add_user(self, _btn):
        entry = Gtk.Entry(placeholder_text="Мама, Сын, Квартирант…", activates_default=True)
        dialog = Adw.AlertDialog(heading="Новый жилец")
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Отмена")
        dialog.add_response("ok", "Добавить")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.set_close_response("cancel")

        def on_response(_d, response):
            if response != "ok":
                return
            name = entry.get_text().strip()
            if not name:
                return
            self.user_id = add_user(name)
            self.refresh_sidebar()
            self.refresh_body()

        dialog.connect("response", on_response)
        dialog.present(self)

    def on_delete_user(self, _btn):
        if self.user_id is None:
            return
        uid = self.user_id
        name = dict(get_users()).get(uid, "")
        dialog = Adw.AlertDialog(
            heading=f"Удалить «{name}»?",
            body="Все показания этого жильца будут удалены.",
        )
        dialog.add_response("cancel", "Отмена")
        dialog.add_response("delete", "Удалить")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def on_response(_d, response):
            if response != "delete":
                return
            delete_user(uid)
            self.user_id = None
            self.refresh_sidebar()
            self.refresh_body()

        dialog.connect("response", on_response)
        dialog.present(self)

    def on_tariffs(self, _btn):
        tariffs = get_tariffs()
        group = Adw.PreferencesGroup(title="Счётчики", description=f"Цена за единицу, {CURRENCY}")
        services_group = Adw.PreferencesGroup(title="Услуги", description=f"Сумма в месяц, {CURRENCY}")
        rows = {}
        for key, title, unit in METERS:
            row = Adw.EntryRow(title=f"{title}, за {unit}")
            row.set_text(fmt(tariffs.get(key, 0), 4, group=False))
            group.add(row)
            rows[key] = row
        for key, title in SERVICES:
            row = Adw.EntryRow(title=title)
            row.set_text(fmt(tariffs.get(key, 0), 2, group=False))
            services_group.add(row)
            rows[key] = row

        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        form.append(group)
        form.append(services_group)
        scroll = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=420,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(form)

        dialog = Adw.AlertDialog(heading="Тарифы")
        dialog.set_extra_child(scroll)
        dialog.add_response("cancel", "Отмена")
        dialog.add_response("ok", "Сохранить")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")

        def on_response(_d, response):
            if response != "ok":
                return
            try:
                values = {k: parse_number(r.get_text() or "0") for k, r in rows.items()}
            except ValueError:
                self.toast("Неверное число в тарифе")
                return
            for k, v in values.items():
                set_tariff(k, v)
            self.refresh_body()

        dialog.connect("response", on_response)
        dialog.present(self)

    # ----- показания -----
    def make_entry(self, key, current, ctx):
        text = "" if current is None else fmt(current, 3, group=False)
        entry = Gtk.Entry(text=text, width_chars=10, xalign=1.0,
                          valign=Gtk.Align.CENTER, placeholder_text="—")
        entry.original = text
        entry.ctx = ctx
        entry.connect("activate", self.commit, key)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda _c, e=entry, k=key: self.commit(e, k))
        entry.add_controller(focus)
        return entry

    def commit(self, entry, key):
        if self._building:
            return
        raw = entry.get_text().strip().replace(",", ".").replace(" ", "")
        if raw == entry.original:
            return
        uid, year, month = entry.ctx
        if raw == "":
            value = None
        else:
            try:
                value = float(raw)
            except ValueError:
                self.toast("Введите число")
                return
        save_reading(uid, key, year, month, value)
        entry.original = raw
        self.refresh_later()

    def on_service_toggled(self, switch, _pspec, uid, key):
        if self._building:
            return
        set_service(uid, key, switch.get_active())
        self.refresh_later()

    def refresh_body(self):
        self._building = True
        self.month_label.set_label(f"{MONTHS[self.month - 1]} {self.year}")

        if self.user_id is None:
            self.body.set_child(Adw.StatusPage(
                icon_name="system-users-symbolic",
                title="Добавьте первого жильца",
                description="Например: мама, сын, квартирант",
            ))
            self._building = False
            return

        uid, year, month = self.user_id, self.year, self.month
        name = dict(get_users()).get(uid, "")
        tariffs = get_tariffs()
        total = 0.0

        group = Adw.PreferencesGroup(title=GLib.markup_escape_text(name))
        for key, title, unit in METERS:
            current = get_reading(uid, key, year, month)
            prev = get_previous_reading(uid, key, year, month)
            parts = [f"Предыдущее: {fmt(prev, 3)}"]
            if current is not None and prev is not None and current >= prev:
                consumption = current - prev
                cost = consumption * tariffs.get(key, 0)
                total += cost
                parts.append(f"расход {fmt(consumption, 3)} {unit}")
                parts.append(f"{fmt(cost)} {CURRENCY}")

            row = Adw.ActionRow(title=title, subtitle=" · ".join(parts))
            row.add_suffix(self.make_entry(key, current, (uid, year, month)))
            unit_label = Gtk.Label(label=unit, valign=Gtk.Align.CENTER)
            unit_label.add_css_class("dim-label")
            row.add_suffix(unit_label)
            group.add(row)

        enabled = get_enabled_services(uid)
        services_group = Adw.PreferencesGroup(title="Услуги")
        for skey, stitle in SERVICES:
            price = tariffs.get(skey, 0)
            srow = Adw.ActionRow(title=stitle, subtitle=f"{fmt(price)} {CURRENCY} в месяц")
            switch = Gtk.Switch(valign=Gtk.Align.CENTER, active=skey in enabled)
            switch.connect("notify::active", self.on_service_toggled, uid, skey)
            srow.add_suffix(switch)
            srow.set_activatable_widget(switch)
            services_group.add(srow)
            if skey in enabled:
                total += price

        total_group = Adw.PreferencesGroup()
        total_row = Adw.ActionRow(title="Итого за месяц")
        total_label = Gtk.Label(label=f"{fmt(total)} {CURRENCY}", valign=Gtk.Align.CENTER)
        total_label.add_css_class("title-3")
        total_row.add_suffix(total_label)
        total_group.add(total_row)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                      margin_top=24, margin_bottom=24, margin_start=24, margin_end=24)
        box.append(group)
        box.append(services_group)
        box.append(total_group)

        clamp = Adw.Clamp(maximum_size=640)
        clamp.set_child(box)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(clamp)
        self.body.set_child(scroll)
        self._building = False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        init_db()
        win = self.props.active_window or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
