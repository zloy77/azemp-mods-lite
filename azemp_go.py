"""AzeMP GO - AzeMP serverləri üçün launcher."""
import json, os, shutil, ssl, subprocess, sys, tempfile, threading, urllib.request, webbrowser, zipfile

import customtkinter as ctk
from PIL import Image

RAW = "https://raw.githubusercontent.com/zloy77/azemp-mods-lite/main/"
CONFIG = os.path.join(os.path.expanduser("~"), ".azemp_go.json")
BG, CARD, MAGENTA, PURPLE = "#07050b", "#110d18", "#d91fd0", "#6d28d9"
MUTED, GREEN, ORANGE = "#9d90b5", "#4ade80", "#fbbf24"


def res(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


def ssl_ctx():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def open_url(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "AzeMP-GO/1.0"})
    ctx = ssl_ctx() if url.startswith("https") else None
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def get_json(url, timeout=20):
    with open_url(url, timeout) as r:
        return json.loads(r.read().decode("utf-8-sig"))


def is_ac(path):
    return bool(path) and os.path.isfile(os.path.join(path, "acs.exe"))


def find_ac():
    roots = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            roots.append(winreg.QueryValueEx(k, "SteamPath")[0])
    except Exception:
        pass
    for root in list(roots):
        try:
            with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
                for line in f:
                    parts = line.split('"')
                    if len(parts) > 3 and parts[1] == "path":
                        roots.append(parts[3].replace("\\\\", "\\"))
        except OSError:
            pass
    for d in "CDEFG":
        roots += [d + r":\Program Files (x86)\Steam", d + r":\SteamLibrary", d + r":\Steam"]
    for root in roots:
        path = os.path.join(root, "steamapps", "common", "assettocorsa")
        if is_ac(path):
            return os.path.normpath(path)
    return ""


def has_content_manager():
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "acmanager"))
        return True
    except Exception:
        return False


def game_running():
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq acs.exe", "/NH"],
                             capture_output=True, text=True, errors="ignore",
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return "acs.exe" in out.lower()
    except Exception:
        return False


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title("AzeMP GO")
        self.geometry("760x560")
        self.minsize(700, 520)
        self.configure(fg_color=BG)
        try:
            with open(CONFIG, encoding="utf-8") as f:
                self.cfg = json.load(f)
        except Exception:
            self.cfg = {}
        self.ac = self.cfg.get("ac_dir") if is_ac(self.cfg.get("ac_dir")) else find_ac()
        self.server, self.links = None, {}
        self.busy = self.playing = False
        self.build()
        threading.Thread(target=self.load, daemon=True).start()

    # ---------- interfeys ----------
    def build(self):
        try:
            img = Image.open(res("logo.png"))
            logo = ctk.CTkImage(img, size=(360, int(360 * img.height / img.width)))
            ctk.CTkLabel(self, image=logo, text="").pack(pady=(14, 4))
        except Exception:
            ctk.CTkLabel(self, text="AzeMP GO", font=("Segoe UI", 34, "bold")).pack(pady=24)
        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=18, border_width=1, border_color=PURPLE)
        card.pack(fill="x", padx=28, pady=10)
        self.name = ctk.CTkLabel(card, text="Yüklənir...", font=("Segoe UI", 22, "bold"))
        self.name.pack(anchor="w", padx=22, pady=(18, 2))
        self.live = ctk.CTkLabel(card, text="", text_color=MUTED, font=("Segoe UI", 14))
        self.live.pack(anchor="w", padx=22)
        self.mods = ctk.CTkLabel(card, text="", text_color=MUTED, font=("Segoe UI", 13),
                                 justify="left", wraplength=650)
        self.mods.pack(anchor="w", padx=22, pady=(10, 18))
        self.go = ctk.CTkButton(self, text="GO", height=64, width=320, corner_radius=32,
                                font=("Segoe UI", 28, "bold"), fg_color=MAGENTA, hover_color=PURPLE,
                                state="disabled", command=self.on_go)
        self.go.pack(pady=14)
        self.bar = ctk.CTkProgressBar(self, progress_color=MAGENTA)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=60)
        self.status = ctk.CTkLabel(self, text="", text_color=MUTED, wraplength=680)
        self.status.pack(pady=6)
        ctk.CTkButton(self, text="Assetto Corsa qovluğunu seç", fg_color="transparent",
                      text_color=MUTED, hover_color=CARD, command=self.choose).pack(side="bottom", pady=8)

    def ui(self, fn, *a, **k):
        self.after(0, lambda: fn(*a, **k))

    def say(self, text, color=MUTED):
        self.status.configure(text=text, text_color=color)

    def choose(self):
        if self.busy:
            return
        path = ctk.filedialog.askdirectory()
        if not is_ac(path):
            if path:
                self.say("Bu qovluqda acs.exe tapılmadı.", ORANGE)
            return
        self.ac = self.cfg["ac_dir"] = path
        try:
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f)
        except OSError:
            pass
        self.refresh()

    # ---------- məlumat ----------
    def load(self):
        try:
            try:
                data = get_json(RAW + "servers.json")
            except Exception:
                with open(res("servers.json"), encoding="utf-8") as f:
                    data = json.load(f)
            self.server = data["servers"][0]
        except Exception as e:
            self.ui(self.say, f"Server siyahısı oxunmadı: {e}", ORANGE)
            return
        try:
            for m in get_json(RAW + "mods.json")["mods"]:
                stem = m["url"].split("/")[-1].rsplit(".", 1)[0]
                self.links[stem.lower()] = m["url"]
        except Exception:
            self.ui(self.say, "Mod siyahısı yüklənmədi. İnterneti yoxla.", ORANGE)
        self.ui(self.name.configure, text=self.server["name"])
        self.ui(self.refresh)
        self.ui(self.poll)

    def link(self, folder):
        return self.links.get(folder.lower().replace("&", "_"))

    def missing(self):
        items = [("tracks", self.server["track"])] + [("cars", c) for c in self.server["cars"]]
        if not self.ac:
            return items
        return [(k, n) for k, n in items if not os.path.isdir(os.path.join(self.ac, "content", k, n))]

    def refresh(self):
        if not self.server or self.busy:
            return
        miss = self.missing()
        ready = [x for x in miss if self.link(x[1])]
        nolink = [n for _, n in miss if not self.link(n)]
        if not self.ac:
            self.mods.configure(text="Assetto Corsa tapılmadı. Aşağıdan qovluğu seç.", text_color=ORANGE)
            self.go.configure(state="disabled", text="GO")
            return
        if ready:
            self.mods.configure(text=f"{len(ready)} mod çatışmır.", text_color=ORANGE)
            self.go.configure(state="normal", text="YÜKLƏ")
        else:
            text = "Bütün modlar hazırdır." if not nolink else \
                "Yükləmə linki olmayan modlar: " + ", ".join(nolink)
            self.mods.configure(text=text, text_color=ORANGE if nolink else GREEN)
            self.go.configure(state="normal" if self.server.get("ip") else "disabled", text="GO")
        if not os.path.isfile(os.path.join(self.ac, "dwrite.dll")):
            self.say("Custom Shaders Patch tapılmadı. Content Manager-dən quraşdır.", ORANGE)

    # ---------- canlı status ----------
    def poll(self):
        threading.Thread(target=self.fetch_status, daemon=True).start()
        self.after(15000, self.poll)

    def fetch_status(self):
        playing = game_running()
        if playing != self.playing:
            self.playing = playing
            if playing:
                self.ui(self.iconify)
        if playing:
            return
        ip, port = self.server.get("ip"), self.server["http_port"]
        if not ip:
            self.ui(self.live.configure, text="Server IP-si hələ yazılmayıb (servers.json).")
            return
        try:
            info = get_json(f"http://{ip}:{port}/INFO", 5)
            text, color = f"● Online   {info.get('clients', 0)} / {info.get('maxclients', 0)}", GREEN
        except Exception:
            text, color = "● Server cavab vermir", ORANGE
        self.ui(self.live.configure, text=text, text_color=color)

    # ---------- yükləmə və qoşulma ----------
    def on_go(self):
        ready = [x for x in self.missing() if self.link(x[1])]
        if ready:
            if game_running():
                self.say("Yükləməzdən əvvəl oyunu bağla.", ORANGE)
                return
            self.busy = True
            self.go.configure(state="disabled")
            threading.Thread(target=self.install, args=(ready, self.ac), daemon=True).start()
        elif not has_content_manager():
            self.say("Content Manager tapılmadı. Onu bir dəfə açıb yenidən yoxla.", ORANGE)
        else:
            webbrowser.open(f"acmanager://race/online/join?ip={self.server['ip']}"
                            f"&httpPort={self.server['http_port']}")
            self.say("Content Manager açılır...")

    def install(self, items, ac):
        failed = []
        for i, (kind, name) in enumerate(items, 1):
            try:
                self.install_one(kind, name, ac, f"({i}/{len(items)}) {name}")
            except Exception as e:
                failed.append(f"{name}: {e}")
        self.busy = False
        self.ui(self.refresh)
        if failed:
            self.ui(self.say, "Yüklənmədi: " + "; ".join(failed[:3]), ORANGE)
        else:
            self.ui(self.say, "Hazırdır!", GREEN)

    def install_one(self, kind, name, ac, label):
        base = os.path.join(ac, "content", kind)
        with tempfile.TemporaryDirectory(dir=base, prefix="_azemp_") as tmp:
            archive = os.path.join(tmp, "mod.zip")
            with open_url(self.link(name), 30) as r, open(archive, "wb") as out:
                total, done, last = int(r.headers.get("Content-Length") or 0), 0, -1
                while chunk := r.read(256 * 1024):
                    out.write(chunk)
                    done += len(chunk)
                    pct = done * 100 // total if total else 0
                    if pct != last:
                        last = pct
                        self.ui(self.bar.set, pct / 100)
                        self.ui(self.say, f"{label}  {pct}%")
                if total and done < total:
                    raise IOError("yükləmə yarımçıq qaldı")
            out_dir = os.path.join(tmp, "x")
            with zipfile.ZipFile(archive) as z:
                z.extractall(out_dir)
            source = os.path.join(out_dir, name)
            if not os.path.isdir(source):
                raise IOError("ZIP-in içində düzgün qovluq yoxdur")
            shutil.move(source, os.path.join(base, name))


if __name__ == "__main__":
    App().mainloop()
