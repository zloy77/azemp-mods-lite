"""AzeMP GO - AzeMP serverləri üçün launcher."""
import http.client, json, os, shutil, ssl, subprocess, sys, tempfile, threading, time
import base64, configparser, ctypes, glob, hashlib, io, re, urllib.error, urllib.request, webbrowser, zipfile

import webview

RAW = "https://raw.githubusercontent.com/zloy77/azemp-mods-lite/main/"
RELEASE = "https://github.com/zloy77/azemp-mods-lite/releases/download/go/"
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


def my_version():
    try:
        with open(res("assets/version.txt"), encoding="utf-8-sig") as f:
            return int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0  # mənbədən işə salınıb: yeniləmə yoxdur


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


# Logitech, MOZA, Fanatec, T818; düymə təyinatlarına toxunulmur
WHEELS = ("logitech", "moza", "fanatec", "thrustmaster")
WHEEL = {("STEER", "LOCK"): (900,) * 4, ("STEER", "FF_GAIN"): (1.0, 0.75, 0.6, 0.5), ("STEER", "FILTER_FF"): (0,) * 4,
         ("FF_TWEAKS", "MIN_FF"): (0.12, 0, 0, 0), ("FF_ENHANCEMENT", "CURBS"): (0.3, 0.15, 0, 1.1),
         ("FF_ENHANCEMENT", "ROAD"): (0.23, 0.15, 0, 0.8), ("FF_ENHANCEMENT", "SLIPS"): (0, 0.1, 0, 0.2),
         ("FF_ENHANCEMENT", "ABS"): (0.25, 0, 0, 0.4)}
KEEP = {"WIDTH", "HEIGHT", "REFRESH", "INDEX", "FULLSCREEN", "VALUE", "FILTER"}


class Stopped(Exception):
    pass


def read_ini(path=None, text=None):
    ini = configparser.ConfigParser(interpolation=None, strict=False, inline_comment_prefixes=(";",))
    ini.optionxform = str
    if text is None:
        ini.read(path, encoding="utf-8-sig")
    else:
        ini.read_string(text)
    return ini


def save_ini(path, ini):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isfile(path) and not os.path.isfile(path + ".azemp_backup"):
        shutil.copy(path, path + ".azemp_backup")
    with open(path, "w", encoding="utf-8") as f:
        ini.write(f, space_around_delimiters=False)


class RemoteZip(io.RawIOBase):
    """ZIP-i tam yükləmədən içindən fayl oxumaq üçün."""
    def __init__(self, url):
        self.url, self.pos = url, 0
        with open_url(url, 20, {"Range": "bytes=0-0"}) as r:
            self.size = int(r.headers["Content-Range"].split("/")[-1])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + (0, self.pos, self.size)[whence]
        return self.pos

    def readinto(self, buf):
        if self.pos >= self.size:
            return 0
        end = min(self.pos + len(buf), self.size) - 1
        with open_url(self.url, 30, {"Range": f"bytes={self.pos}-{end}"}) as r:
            if r.status != 206:
                raise IOError("Range dəstəklənmir")
            data = r.read()
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


PREVIEW = re.compile(r"(ui|ui/[^/]+|skins/[^/]+)/preview\.(jpg|png)$", re.I)
SLOTS = threading.Semaphore(3)


DRIVE_FOLDER = "1LpSs5QUiI_uDIXvPOJZmIV9DGP2wv-BL"  # AzeMP Traffic Mods


TRAFFIC = "https://api.github.com/repos/zloy77/azemp-mods-lite/releases/tags/azemp-go"


def release_links(assets):
    """Release faylları: {mod adı: link}."""
    links = {}
    for a in assets:
        stem, ext = os.path.splitext(a["name"].lower())
        if ext not in (".zip", ".rar"):
            continue
        links[stem] = a["browser_download_url"]
        if stem.startswith("azemp_ngc_traffic_"):
            short = stem[len("azemp_ngc_"):].replace("traffic_dodge_taxi", "traffic_dodge_grand_caravan_taxi")
            links.setdefault(short, a["browser_download_url"])
    return links


def drive_links(page):
    """Drive qovluğunun səhifəsindən {mod adı: yükləmə linki}."""
    links = {}
    for file_id, title in re.findall(r'id="entry-([\w-]+)".*?class="flip-entry-title">([^<]+)<', page, re.S):
        stem, ext = os.path.splitext(title.strip().lower())
        if ext not in (".zip", ".rar"):
            continue
        url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
        stem = stem.replace("&", "_")
        links[stem] = url
        if stem.startswith("azemp_ngc_traffic_"):
            short = stem[len("azemp_ngc_"):].replace("traffic_dodge_taxi", "traffic_dodge_grand_caravan_taxi")
            links.setdefault(short, url)
    return links


def unpack(path, target):
    """ZIP Python ilə, RAR isə exe-nin içindəki 7-Zip ilə açılır."""
    with open(path, "rb") as f:
        rar = f.read(4) == b"Rar!"
    if not rar:
        with zipfile.ZipFile(path) as z:
            z.extractall(target)
        return
    done = subprocess.run([res("7z/7z.exe"), "x", "-y", "-p-", "-o" + target, path], stdin=subprocess.DEVNULL,
                          capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise zipfile.BadZipFile("RAR açılmadı")


def data_uri(data):
    mime = "png" if data[:4] == b"\x89PNG" else "jpeg"
    return f"data:image/{mime};base64," + base64.b64encode(data).decode()


class Api:
    def __init__(self):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                self._cfg = json.load(f)
        except Exception:
            self._cfg = {}
        self._ac = self._cfg.get("ac_dir") if is_ac(self._cfg.get("ac_dir")) else find_ac()
        self._servers, self.links, self._live = [], {}, {}
        self._slots = {}
        self._w = None
        self._allow = []
        self.busy = self._launching = False
        self.pct, self.text = 0, ""
        self._stop, self._paused = False, []
        self._new = None  # (versiya, sha256)
        self._ready, self._avatar = False, {}

    def _watch(self):
        mine = my_version()
        if not mine or not getattr(sys, "frozen", False):
            return
        old = sys.executable + ".old"
        for _ in range(60):  # köhnə proses bağlanana qədər fayl kilidli qalır
            try:
                os.remove(old)
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(1)
                continue
            break
        while True:
            self.check()
            time.sleep(120)

    def check(self):
        mine = my_version()
        try:
            with open_url(RELEASE + "version.txt", 10) as r:
                number, digest = r.read().decode("utf-8-sig").split()[:2]
            if mine and int(number) > mine:
                self._new = (int(number), digest.lower())
                return "new"
            return "latest"
        except Exception:
            return "error"

    def _save(self):
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(self._cfg, f)

    def seen(self, ids):
        self._cfg["seen"] = sorted(set(self._cfg.get("seen", [])) | set(ids))
        self._save()

    def profile(self, nick, nation):
        self._cfg["nick"], self._cfg["nation"] = nick.strip()[:30], nation
        self._save()

    def avatar(self, sid):
        if sid and sid not in self._avatar:
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                    root = winreg.QueryValueEx(k, "SteamPath")[0]
                with open(os.path.join(root, "config", "avatarcache", sid + ".png"), "rb") as f:
                    self._avatar[sid] = data_uri(f.read())
            except Exception:
                self._avatar[sid] = ""
        return self._avatar.get(sid, "")

    def send(self, kind, text, contact):
        try:
            url = get_json(RAW + "support.json", 8)["url"]
            if not url:
                return "off"
            sid, user = steam_user()
            body = {"kind": kind, "text": text[:2000], "contact": contact[:100], "steam": user, "sid": sid,
                    "nick": self._cfg.get("nick", ""), "version": my_version()}
            req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=25, context=ssl_ctx()) as r:
                return "ok" if json.loads(r.read())["ok"] else "error"
        except Exception as e:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"send: {e!r}\n")
            return "error"

    def update(self):
        ok = bool(self._new) and not self.busy and not game_running()
        if ok:
            self.busy, self.pct, self.text, self._stop = True, 0, "", False
            threading.Thread(target=self._update, daemon=True).start()
        return ok

    def _update(self):
        exe = sys.executable
        new, old = exe + ".new", exe + ".old"
        try:
            if os.path.exists(new):
                os.remove(new)
            self.download(RELEASE + "AzeMP.exe", new, "Yenilənir")
            digest = hashlib.sha256()
            with open(new, "rb") as f:
                while chunk := f.read(1 << 20):
                    digest.update(chunk)
            if digest.hexdigest() != self._new[1]:
                os.remove(new)
                raise IOError("sha256 uyğun gəlmir")
            if os.path.exists(old):
                os.remove(old)
            os.replace(exe, old)  # işləyən exe silinmir, amma adı dəyişir
            ctypes.windll.kernel32.SetFileAttributesW(old, 2)  # gizli
            try:
                os.replace(new, exe)
            except OSError:
                os.replace(old, exe)
                raise
            subprocess.Popen([exe], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
            self._w.destroy()
        except Exception as e:
            self.busy, self.text = False, "Yeniləmə alınmadı"
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"update: {e!r}\n")

    def _load(self):
        try:
            try:
                self._servers = get_json(RAW + "servers.json")["servers"]
            except Exception:
                with open(res("servers.json"), encoding="utf-8") as f:
                    self._servers = json.load(f)["servers"]
            for m in get_json(RAW + "mods.json")["mods"]:
                self.links[(m.get("id") or m["url"].split("/")[-1].rsplit(".", 1)[0]).lower().replace("&", "_")] = m["url"]
        except Exception:
            self.text = "İnternet bağlantısını yoxla"
        try:
            with open_url("https://drive.google.com/embeddedfolderview?id=" + DRIVE_FOLDER, 15) as r:
                found = drive_links(r.read().decode("utf-8", "replace"))
            for name, url in found.items():
                self.links.setdefault(name, url)  # mods.json üstündür
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"drive: {len(found)} ad: {', '.join(sorted(found))}\n")
        except Exception as e:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"drive: {e!r}\n")
        try:
            found = release_links(get_json(TRAFFIC, 15)["assets"])
            self.links.update(found)  # trafik release-i mods.json və Drive-dan üstündür
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"traffic: {', '.join(sorted(found))}\n")
        except Exception as e:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"traffic: {e!r}\n")
        try:
            self._allow = get_json(RAW + "whitelist.json", 8)["users"]
        except Exception:
            self._allow = []  # əsl qoruma serverdədir
        while True:
            for i, s in enumerate(self._servers):
                if game_running():
                    break
                try:
                    base = f"http://{s['ip']}:{s['http_port']}"
                    info = get_json(base + "/INFO", 5)
                    if i not in self._live:
                        self._server_links(base)
                    self._live[i] = info
                    try:  # hansı maşın boş, hansı dolu
                        self._slots[i] = get_json(f"{base}/JSON|{steam_user()[0]}", 5).get("Cars", [])
                    except Exception:
                        self._slots.pop(i, None)
                except Exception:
                    self._live.pop(i, None)
                    self._slots.pop(i, None)
            else:
                self._ready = True
            time.sleep(5)

    def link(self, folder):
        return self.links.get(folder.lower().replace("&", "_"))

    def _cars(self, i):
        # maşın siyahısı serverin özündən gəlir; servers.json yalnız ehtiyatdır
        return self._live.get(i, {}).get("cars") or self._servers[i]["cars"]

    def _items(self, i):
        return [("tracks", self._servers[i]["track"])] + [("cars", c) for c in self._cars(i)]

    def _server_links(self, base):
        """Serverin özünün verdiyi yükləmə linkləri (mods.json üstündür)."""
        try:
            cars = get_json(base + "/api/details", 8).get("content", {}).get("cars", {})
            for name, value in cars.items():
                if value.get("url"):
                    self.links.setdefault(name.lower().replace("&", "_"), value["url"])
        except Exception:
            pass

    def _has(self, kind, name):
        return bool(self._ac) and os.path.isdir(os.path.join(self._ac, "content", kind, name))

    def state(self):
        sid, user = steam_user()
        allowed = not self._allow or hashlib.sha256(sid.encode()).hexdigest() in self._allow
        servers, mods = [], {}
        for i, s in enumerate(self._servers):
            info = self._live.get(i)
            miss = 0
            for kind, n in self._items(i):
                have = self._has(kind, n)
                mods[n] = {"id": n, "kind": kind, "have": have, "link": bool(self.link(n))}
                miss += not have
            slots = {}
            for c in self._slots.get(i, []):
                x = slots.setdefault(c.get("Model"), {"n": 0, "free": 0, "drivers": []})
                x["n"] += 1
                if c.get("IsConnected"):
                    x["drivers"].append(c.get("DriverName") or "?")
                elif c.get("IsEntryList", True):
                    x["free"] += 1
            servers.append({"slots": slots, "name": s["name"], "track": s["track"], "online": bool(info), "miss": miss,
                            "players": info.get("clients", 0) if info else 0,
                            "max": info.get("maxclients", 0) if info else 0,
                            "cars": list(dict.fromkeys(c for c in self._cars(i) if not c.startswith("traffic")))})
        cars = [m["id"] for m in mods.values() if m["kind"] == "cars" and not m["id"].startswith("traffic")]
        if self._ready and cars and "seen" not in self._cfg:
            self.seen(cars)  # ilk açılışda bildiriş göstərilmir
        new = [c for c in cars if c not in self._cfg["seen"]] if "seen" in self._cfg else []
        return {"new": new, "nick": self._cfg.get("nick", ""), "nation": self._cfg.get("nation", "AZE"),
                "avatar": self.avatar(sid), "sid": sid, "user": user, "allowed": allowed, "ac": bool(self._ac), "servers": servers,
                "mods": list(mods.values()), "busy": self.busy, "launching": self._launching,
                "pct": self.pct, "text": self.text, "paused": self._paused, "update": bool(self._new), "lang": self._cfg.get("lang", "az")}

    def preview(self, kind, name):
        if kind not in ("cars", "tracks"):
            return ""
        name = os.path.basename(name)
        if self._has(kind, name):
            root = os.path.join(self._ac, "content", kind, name)
            for pattern in ("ui/preview.*", "ui/*/preview.*", "skins/*/preview.*"):
                for path in sorted(glob.glob(os.path.join(glob.escape(root), pattern))):
                    with open(path, "rb") as f:
                        return data_uri(f.read())
        cache = os.path.join(os.path.expanduser("~"), ".azemp_previews", name)
        try:
            if not os.path.isfile(cache):
                url = self.link(name)
                if not url:
                    return ""
                with SLOTS, zipfile.ZipFile(io.BufferedReader(RemoteZip(url), 256 * 1024)) as z:
                    found = sorted((n for n in z.namelist() if PREVIEW.match(n.split("/", 1)[-1])),
                                   key=lambda n: ("/skins/" in n, n))
                    if not found:
                        return ""
                    data = z.read(found[0])
                os.makedirs(os.path.dirname(cache), exist_ok=True)
                with open(cache, "wb") as f:
                    f.write(data)
            with open(cache, "rb") as f:
                return data_uri(f.read())
        except Exception:
            return ""

    def preset(self, group, name):
        try:
            cfg = os.path.join(documents(), "Assetto Corsa", "cfg")
            if game_running():
                self.text = "Oyunu bağla"
                return False
            if group == "csp":
                if not self._ac or not os.path.isdir(os.path.join(self._ac, "extension")):
                    self.text = "CSP quraşdırılmayıb"
                    return False
                src = read_ini(res(f"assets/csp_{name}.ini"))
                for module in set(src["CONFIGURATION"]["AFFECTED_SECTIONS"].split(",")):
                    out = read_ini(text="")
                    for section in src.sections():
                        if section.startswith(module + ":"):
                            out[section.split(":", 1)[1]] = src[section]
                    path = os.path.join(cfg, "extension", module.lower() + ".ini")
                    if out.sections() or os.path.isfile(path):
                        save_ini(path, out)
            else:
                file = os.path.join(cfg, "video.ini" if group == "video" else "controls.ini")
                if not os.path.isfile(file):
                    self.text = "Əvvəlcə oyunu bir dəfə aç"
                    return False
                ini = read_ini(file)
                if group == "video":
                    with open(res(f"assets/video_{name}.json"), encoding="utf-8-sig") as f:
                        src = read_ini(text=json.load(f)["VideoData"])
                    values = [(a, k, v) for a in src.sections() for k, v in src[a].items() if k not in KEEP]
                else:
                    values = [(a, k, str(v[WHEELS.index(name)])) for (a, k), v in WHEEL.items()]
                for section, key, value in values:
                    if not ini.has_section(section):
                        ini.add_section(section)
                    ini[section][key] = value
                save_ini(file, ini)
            self.text = ""
            return True
        except Exception as e:
            self.text = "Ayar yazılmadı"
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"preset: {e!r}\n")
            return False

    def lang(self, code):
        self._cfg["lang"] = code
        self._save()

    def pause(self):
        self._stop = self.busy

    def get(self, names, force=False):
        if self.busy or not self._ac or game_running():
            return
        all_items = {n: k for i in range(len(self._servers)) for k, n in self._items(i)}
        todo = [(all_items[n], n) for n in names if n in all_items and self.link(n) and (force or not self._has(all_items[n], n))]
        if todo:
            self.busy, self.pct, self.text = True, 0, ""
            self._stop, self._paused = False, []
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
            entry = get_json(f"{base}/JSON|{sid}", 8)
            slots = entry.get("Cars", [])
            features = ",".join(entry.get("Features") or [])  # CM kimi: CSP bunlarsız əl sıxışmanı keçmir
            free = [c for c in slots if c.get("Model") == car and not c.get("IsConnected") and c.get("IsEntryList", True)]
            if not free:
                self.text = "Bu maşında boş yer yoxdur"
                return
            skin = free[0].get("Skin", "")
            user = self._cfg.get("nick") or user
            code = self._cfg.get("nation", "AZE")
            nation = {"AZE": "Azerbaijan", "TUR": "Turkey", "RUS": "Russia", "GEO": "Georgia",
                      "UKR": "Ukraine", "DEU": "Germany"}.get(code, "Azerbaijan")
            driver = {"MODEL_CONFIG": "", "SKIN": skin, "DRIVER_NAME": user, "NATIONALITY": nation, "NATION_CODE": code}
            write_race_ini({
                "HEADER": {"VERSION": 2},
                "RACE": {"MODEL": car, "MODEL_CONFIG": "", "SKIN": skin, "TRACK": s["track"],
                         "CONFIG_TRACK": s.get("layout", "overload_layout"), "CARS": 1, "AI_LEVEL": 90,
                         "FIXED_SETUP": 0, "PENALTIES": 0, "DRIFT_MODE": 0},
                "REMOTE": {"ACTIVE": 1, "SERVER_IP": s["ip"], "SERVER_PORT": info["tport"],
                           "SERVER_HTTP_PORT": s["http_port"], "NAME": user, "TEAM": "", "GUID": sid,
                           "REQUESTED_CAR": car, "PASSWORD": "",
                           "SERVER_NAME": info.get("name", s["name"]), "__CM_EXTENDED": 1 if features else 0,
                           **({"__FEATURES": features} if features else {})},
                "CAR_0": {"MODEL": "-", **driver},
                "SESSION_0": {"NAME": "Practice", "TYPE": 1, "DURATION_MINUTES": 0, "SPAWN_SET": "PIT"},
                "AUTOSPAWN": {"ACTIVE": 1},
                "REPLAY": {"ACTIVE": 0},
                "BENCHMARK": {"ACTIVE": 0},
            })
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"join: {s['name']} {car} features={features}\n")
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
            except Stopped:
                self._paused = [n for _, n in items[i - 1:]]
                break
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
                            if self._stop:
                                raise Stopped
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
        url = self.link(name)
        part = os.path.join(cache, f"{name}-{hashlib.sha1(url.encode()).hexdigest()[:8]}.zip")
        for stale in glob.glob(os.path.join(glob.escape(cache), glob.escape(name) + "*.zip")):
            if stale != part:
                os.remove(stale)
        self.download(url, part, label)
        self.text = "Quraşdırılır"
        try:
            with tempfile.TemporaryDirectory(dir=base, prefix="_azemp_") as tmp:
                unpack(part, tmp)
                source = os.path.join(tmp, name)
                if not os.path.isdir(source):  # xarici ZIP-lərdə qovluq daha dərində ola bilər
                    source = next((os.path.join(r, name) for r, dirs, _ in os.walk(tmp) if name in dirs), source)
                if not os.path.isdir(source):
                    found = os.listdir(tmp)
                    os.remove(part)  # səhv arxiv keşdə qalmasın
                    raise IOError(f"ZIP-in içində düzgün qovluq yoxdur, olanlar: {found}, link: {url}")
                target = os.path.join(base, name)
                shutil.rmtree(target, ignore_errors=True)  # yenidən yükləmə
                shutil.move(source, target)
        except zipfile.BadZipFile:
            os.remove(part)
            raise IOError("fayl zədəli yüklənib, yenidən cəhd et")
        os.remove(part)


    def remove(self, name):
        item = next((k for i in range(len(self._servers)) for k, n in self._items(i) if n == name), None)
        # yalnız yenidən yüklənə bilən modlar silinir
        if not item or self.busy or game_running() or not self.link(name) or not self._has(item, name):
            return
        try:
            shutil.rmtree(os.path.join(self._ac, "content", item, os.path.basename(name)))
        except OSError:
            self.text = "Silinmədi"

    def choose(self):
        picked = self._w.create_file_dialog(webview.FOLDER_DIALOG)
        if picked and is_ac(picked[0]):
            self._ac = self._cfg["ac_dir"] = picked[0]
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(self._cfg, f)

    def fullscreen(self):
        self._w.toggle_fullscreen()

    def theme(self, v=None):
        p = os.path.expanduser("~/azemp_theme.txt")
        try:
            if v in ("light", "dark"):
                with open(p, "w") as f:
                    f.write(v)
            with open(p) as f:
                return f.read()
        except OSError:
            return "dark"

    def tiktok(self):
        webbrowser.open("https://www.tiktok.com/@azempower")

    def instagram(self):
        webbrowser.open("https://instagram.com/azempower")

    def discord(self):
        webbrowser.open("https://discord.gg/Zaez7MhWB")

    def gallery(self):
        try:
            return get_json(RAW + "gallery.json", 8)["images"]
        except Exception:
            return []

    def close(self):
        self._w.destroy()


def page():
    with open(res("ui.html"), encoding="utf-8") as f:
        html = f.read()
    for tag, name in (("__LOGO__", "logo.png"), ("__MEDIUM__", "Inter-Medium.otf"), ("__BOLD__", "Inter-Bold.otf"),
                      ("__AZEMP__", "assets/azemp.png"), ("__AZEMPG__", "assets/azemp_grad.png"), ("__PLUS__", "assets/azemp_plus.png"), ("__PLUSBG__", "assets/plus_bg.jpg"), ("__BG__", "assets/bg.jpg")):
        with open(res(name), "rb") as f:
            html = html.replace(tag, base64.b64encode(f.read()).decode())
    path = os.path.join(tempfile.gettempdir(), "azemp_go_ui.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


if __name__ == "__main__":
    api = Api()
    api._w = webview.create_window("AzeMP", url=page(), js_api=api, fullscreen=True,
                                   min_size=(900, 600), background_color="#08050d")
    webview.start(lambda: [threading.Thread(target=t, daemon=True).start() for t in (api._load, api._watch)])
