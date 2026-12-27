"""AzeMP GO - AzeMP serverləri üçün launcher."""
import http.client, json, os, shutil, ssl, subprocess, sys, tempfile, threading, time
import base64, configparser, ctypes, glob, hashlib, urllib.error, urllib.request, webbrowser, zipfile

import webview

RAW = "https://raw.githubusercontent.com/zloy77/azemp-mods-lite/main/"
CONFIG = os.path.join(os.path.expanduser("~"), ".azemp_go.json")
LOG = os.path.join(os.path.expanduser("~"), "azemp_go.log")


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


def open_url(url, timeout=20, extra=None):
    req = urllib.request.Request(url, headers={"User-Agent": "AzeMP-GO/1.0", **(extra or {})})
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


def steam_user():
    """(SteamID64, ad)"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as k:
            acc = winreg.QueryValueEx(k, "ActiveUser")[0]
        if not acc:
            return "", ""
        sid, name = str(76561197960265728 + acc), "Player"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = winreg.QueryValueEx(k, "SteamPath")[0]
        with open(os.path.join(steam, "config", "loginusers.vdf"), encoding="utf-8", errors="ignore") as f:
            block = f.read().split(f'"{sid}"')[1].split("}")[0]
        return sid, block.split('"PersonaName"')[1].split('"')[1]
    except Exception:
        return locals().get("sid", ""), "Player"


def documents():
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
    return buf.value


def write_race_ini(sections):
    path = os.path.join(documents(), "Assetto Corsa", "cfg", "race.ini")
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str
    if os.path.isfile(path):
        shutil.copy(path, path + ".azemp_backup")
        try:
            ini.read(path, encoding="utf-8-sig")
        except (configparser.Error, UnicodeError):
            ini.clear()
    for name, values in sections.items():
        ini[name] = {k: str(v) for k, v in values.items()}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        ini.write(f, space_around_delimiters=False)


# (bölmə, açar): aşağı, orta, yüksək
VIDEO = {("VIDEO", "AASAMPLES"): (1, 2, 4), ("VIDEO", "ANISOTROPIC"): (4, 8, 16),
         ("VIDEO", "SHADOW_MAP_SIZE"): (1024, 2048, 4096), ("ASSETTOCORSA", "WORLD_DETAIL"): (1, 3, 5),
         ("EFFECTS", "SMOKE"): (1, 3, 5), ("EFFECTS", "MOTION_BLUR"): (0, 0, 4),
         ("POST_PROCESS", "QUALITY"): (1, 3, 5), ("MIRROR", "SIZE"): (256, 512, 1024),
         ("CUBEMAP", "SIZE"): (256, 1024, 2048)}
# başlanğıc dəyərləri; düymə təyinatlarına toxunulmur
WHEEL = {("STEER", "LOCK"): (900, 900), ("STEER", "FF_GAIN"): (1.0, 0.7), ("STEER", "FILTER_FF"): (0, 0),
         ("FF_TWEAKS", "MIN_FF"): (0.1, 0), ("FF_ENHANCEMENT", "CURBS"): (0.1, 0.1),
         ("FF_ENHANCEMENT", "ROAD"): (0.1, 0.1), ("FF_ENHANCEMENT", "SLIPS"): (0, 0),
         ("FF_ENHANCEMENT", "ABS"): (0.1, 0.1)}


class Api:
    def __init__(self):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                self._cfg = json.load(f)
        except Exception:
            self._cfg = {}
        self._ac = self._cfg.get("ac_dir") if is_ac(self._cfg.get("ac_dir")) else find_ac()
        self._servers, self.links, self._live = [], {}, {}
        self._w = None
        self._allow = []
        self.busy = self._launching = False
        self.pct, self.text = 0, ""

    def _load(self):
        try:
            try:
                self._servers = get_json(RAW + "servers.json")["servers"]
            except Exception:
                with open(res("servers.json"), encoding="utf-8") as f:
                    self._servers = json.load(f)["servers"]
            for m in get_json(RAW + "mods.json")["mods"]:
                self.links[m["url"].split("/")[-1].rsplit(".", 1)[0].lower()] = m["url"]
        except Exception:
            self.text = "İnternet bağlantısını yoxla"
        try:
            self._allow = get_json(RAW + "whitelist.json", 8)["users"]
        except Exception:
            self._allow = []  # əsl qoruma serverdədir
        while True:
            for i, s in enumerate(self._servers):
                if game_running():
                    break
                try:
                    self._live[i] = get_json(f"http://{s['ip']}:{s['http_port']}/INFO", 5)
                except Exception:
                    self._live.pop(i, None)
            time.sleep(15)

    def link(self, folder):
        return self.links.get(folder.lower().replace("&", "_"))

    def _items(self, s):
        return [("tracks", s["track"])] + [("cars", c) for c in s["cars"]]

    def _has(self, kind, name):
        return bool(self._ac) and os.path.isdir(os.path.join(self._ac, "content", kind, name))

    def state(self):
        sid, user = steam_user()
        allowed = not self._allow or hashlib.sha256(sid.encode()).hexdigest() in self._allow
        servers, mods = [], {}
        for i, s in enumerate(self._servers):
            info = self._live.get(i)
            miss = 0
            for kind, n in self._items(s):
                have = self._has(kind, n)
                if self.link(n) or have:
                    mods[n] = {"id": n, "kind": kind, "have": have}
                    miss += not have
            servers.append({"name": s["name"], "track": s["track"], "online": bool(info), "miss": miss,
                            "players": info.get("clients", 0) if info else 0,
                            "max": info.get("maxclients", 0) if info else 0,
                            "cars": [c for c in s["cars"] if not c.startswith("traffic") and self._has("cars", c)]})
        return {"sid": sid, "user": user, "allowed": allowed, "ac": bool(self._ac), "servers": servers,
                "mods": list(mods.values()), "busy": self.busy, "launching": self._launching,
                "pct": self.pct, "text": self.text}

    def preview(self, kind, name):
        if not self._ac or kind not in ("cars", "tracks"):
            return ""
        root = glob.escape(os.path.join(self._ac, "content", kind, os.path.basename(name)))
        patterns = ["skins/*/preview.*"] if kind == "cars" else ["ui/preview.png", "ui/*/preview.png"]
        for pattern in patterns:
            for path in sorted(glob.glob(os.path.join(root, pattern))):
                mime = "png" if path.lower().endswith(".png") else "jpeg"
                with open(path, "rb") as f:
                    return f"data:image/{mime};base64," + base64.b64encode(f.read()).decode()
        return ""

    def preset(self, group, name):
        table, names, file = {"video": (VIDEO, ("low", "medium", "high"), "video.ini"),
                              "wheel": (WHEEL, ("g29", "moza"), "controls.ini")}[group]
        try:
            path = os.path.join(documents(), "Assetto Corsa", "cfg", file)
            if game_running() or not os.path.isfile(path):
                self.text = "Oyunu bağla" if game_running() else "Əvvəlcə oyunu bir dəfə aç"
                return False
            if not os.path.isfile(path + ".azemp_backup"):
                shutil.copy(path, path + ".azemp_backup")
            ini = configparser.ConfigParser(interpolation=None, strict=False, inline_comment_prefixes=(";",))
            ini.optionxform = str
            ini.read(path, encoding="utf-8-sig")
            for (section, key), values in table.items():
                if not ini.has_section(section):
                    ini.add_section(section)
                ini[section][key] = str(values[names.index(name)])
            with open(path, "w", encoding="utf-8") as f:
                ini.write(f, space_around_delimiters=False)
            self.text = ""
            return True
        except Exception as e:
            self.text = "Ayar yazılmadı"
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"preset: {e!r}\n")
            return False

    def get(self, names):
        if self.busy or not self._ac or game_running():
            return
        all_items = {n: k for s in self._servers for k, n in self._items(s)}
        todo = [(all_items[n], n) for n in names if n in all_items and self.link(n) and not self._has(all_items[n], n)]
        if todo:
            self.busy, self.pct, self.text = True, 0, ""
            threading.Thread(target=self.install, args=(todo, self._ac), daemon=True).start()

    def join(self, index, car):
        if not self._launching and self.state()["allowed"]:
            self._launching, self.text = True, ""
            threading.Thread(target=self._join, args=(self._servers[index], car), daemon=True).start()

    def _join(self, s, car):
        try:
            sid, user = steam_user()
            if not sid:
                self.text = "Steam-i aç və hesabına daxil ol"
                return
            base = f"http://{s['ip']}:{s['http_port']}"
            info = get_json(base + "/INFO", 8)
            slots = get_json(f"{base}/JSON|{sid}", 8).get("Cars", [])
            free = [c for c in slots if c.get("Model") == car and not c.get("IsConnected")]
            if not free:
                self.text = "Bu maşında boş yer yoxdur"
                return
            skin = free[0].get("Skin", "")
            driver = {"MODEL_CONFIG": "", "SKIN": skin, "DRIVER_NAME": user, "NATIONALITY": "AZE"}
            write_race_ini({
                "HEADER": {"VERSION": 2},
                "RACE": {"MODEL": car, "MODEL_CONFIG": "", "SKIN": skin, "TRACK": s["track"],
                         "CONFIG_TRACK": s.get("layout", "overload_layout"), "CARS": 1, "AI_LEVEL": 90,
                         "FIXED_SETUP": 0, "PENALTIES": 0, "DRIFT_MODE": 0},
                "REMOTE": {"ACTIVE": 1, "SERVER_IP": s["ip"], "SERVER_PORT": info["tport"],
                           "SERVER_HTTP_PORT": s["http_port"], "NAME": user, "TEAM": "", "GUID": sid,
                           "REQUESTED_CAR": car, "PASSWORD": ""},
                "CAR_0": {"MODEL": "-", **driver},
                "SESSION_0": {"NAME": "Practice", "TYPE": 1, "DURATION_MINUTES": 0, "SPAWN_SET": "PIT"},
                "AUTOSPAWN": {"ACTIVE": 1},
                "REPLAY": {"ACTIVE": 0},
                "BENCHMARK": {"ACTIVE": 0},
            })
            appid = os.path.join(self._ac, "steam_appid.txt")
            if not os.path.isfile(appid):
                with open(appid, "w") as f:
                    f.write("244210")
            subprocess.Popen([os.path.join(self._ac, "acs.exe")], cwd=self._ac)
            for _ in range(60):
                time.sleep(1)
                if game_running():
                    time.sleep(4)
                    self._w.minimize()
                    return
            self.text = "Oyun açılmadı"
        except Exception as e:
            self.text = "Qoşulmaq alınmadı"
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"join: {e!r}\n")
        finally:
            self._launching = False

    def install(self, items, ac):
        failed = []
        for d in ("cars", "tracks"):  # yarımçıq qalmış müvəqqəti qovluqlar
            base = os.path.join(ac, "content", d)
            for n in os.listdir(base) if os.path.isdir(base) else []:
                if n.startswith("_azemp_"):
                    shutil.rmtree(os.path.join(base, n), ignore_errors=True)
        for i, (kind, name) in enumerate(items, 1):
            try:
                self.install_one(kind, name, ac, f"{i} / {len(items)}")
            except Exception as e:
                failed.append(f"{name}: {e}")
                try:
                    with open(LOG, "a", encoding="utf-8") as f:
                        f.write(f"{name}: {e!r}\n")
                except OSError:
                    pass
        self.busy = False
        self.text = "Bəzi modlar yüklənmədi. Yenidən cəhd et." if failed else ""


    def download(self, url, part, label):
        """Qırılsa, qaldığı yerdən davam edir."""
        fails = 0
        while True:
            have = os.path.getsize(part) if os.path.exists(part) else 0
            try:
                extra = {"Range": f"bytes={have}-"} if have else {}
                with open_url(url, 60, extra) as r:
                    if have and r.status != 206:
                        have = 0
                    total = have + int(r.headers.get("Content-Length") or 0)
                    done, last = have, -1
                    with open(part, "ab" if have else "wb") as out:
                        while chunk := r.read(256 * 1024):
                            out.write(chunk)
                            done += len(chunk)
                            fails = 0
                            pct = done * 100 // total if total else 0
                            if pct != last:
                                last = pct
                                self.pct = pct
                                self.text = label
                    if done < total:
                        raise IOError("bağlantı qırıldı")
                    return
            except urllib.error.HTTPError as e:
                if e.code == 416:  # fayl artıq tam yüklənib
                    return
                fails += 1
                error = e
            except (OSError, http.client.HTTPException) as e:
                if getattr(e, "errno", None) == 28:
                    raise IOError("diskdə yer qalmayıb")
                fails += 1
                error = e
            if fails >= 6:
                raise error
            self.text = "Bağlantı gözlənilir"
            time.sleep(3)

    def install_one(self, kind, name, ac, label):
        base = os.path.join(ac, "content", kind)
        cache = os.path.join(ac, "_azemp_cache")
        os.makedirs(cache, exist_ok=True)
        part = os.path.join(cache, name + ".zip")
        self.download(self.link(name), part, label)
        self.text = "Quraşdırılır"
        try:
            with tempfile.TemporaryDirectory(dir=base, prefix="_azemp_") as tmp:
                with zipfile.ZipFile(part) as z:
                    z.extractall(tmp)
                source = os.path.join(tmp, name)
                if not os.path.isdir(source):
                    raise IOError("ZIP-in içində düzgün qovluq yoxdur")
                shutil.move(source, os.path.join(base, name))
        except zipfile.BadZipFile:
            os.remove(part)
            raise IOError("fayl zədəli yüklənib, yenidən cəhd et")
        os.remove(part)


    def choose(self):
        picked = self._w.create_file_dialog(webview.FOLDER_DIALOG)
        if picked and is_ac(picked[0]):
            self._ac = self._cfg["ac_dir"] = picked[0]
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(self._cfg, f)

    def fullscreen(self):
        self._w.toggle_fullscreen()

    def instagram(self):
        webbrowser.open("https://instagram.com/azempower")

    def close(self):
        self._w.destroy()


def page():
    with open(res("ui.html"), encoding="utf-8") as f:
        html = f.read()
    for tag, name in (("__LOGO__", "logo.png"), ("__MEDIUM__", "Inter-Medium.otf"), ("__BOLD__", "Inter-Bold.otf")):
        with open(res(name), "rb") as f:
            html = html.replace(tag, base64.b64encode(f.read()).decode())
    path = os.path.join(tempfile.gettempdir(), "azemp_go_ui.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


if __name__ == "__main__":
    api = Api()
    api._w = webview.create_window("AzeMP GO", url=page(), js_api=api, fullscreen=True,
                                   min_size=(900, 600), background_color="#08050d")
    webview.start(lambda: threading.Thread(target=api._load, daemon=True).start())
