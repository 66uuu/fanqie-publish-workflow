# -*- coding: utf-8 -*-
"""番茄发布工作流公共模块：配置、日志、浏览器、通用点击、文件锁。"""
import json
import msvcrt
import socket
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

DEFAULT_CHROME = r"<CHROME_PATH>"


def load_config(path):
    p = Path(path).resolve()
    cfg = json.loads(p.read_text(encoding="utf-8-sig"))
    cfg["_config_dir"] = str(p.parent)
    cfg["_config_path"] = str(p)
    return cfg


def resolve(cfg, value):
    """相对路径按配置文件所在目录解析。"""
    if not value:
        return ""
    q = Path(value)
    return str(q if q.is_absolute() else (Path(cfg["_config_dir"]) / q).resolve())


def log(cfg, *args, logdir=None):
    line = " ".join(str(x) for x in args)
    stamp = time.strftime("[%Y-%m-%d %H:%M:%S]")
    try:
        print(stamp, line, flush=True)
    except Exception:
        pass
    if logdir:
        d = Path(logdir)
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"run_{time.strftime('%Y%m%d')}.log", "a", encoding="utf-8") as f:
            f.write(f"{stamp} {line}\n")


def online(host="fanqienovel.com", timeout=8):
    try:
        socket.create_connection((host, 443), timeout=timeout).close()
        return True
    except Exception:
        return False


def atomic_write_json(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


@contextmanager
def browser(cfg, headless=None):
    b = cfg.get("browser", {})
    profile = resolve(cfg, b.get("profile", "browser_profile"))
    chrome = b.get("chrome") or DEFAULT_CHROME
    h = b.get("headless", True) if headless is None else headless
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=profile,
            executable_path=chrome,
            headless=h,
            locale="zh-CN",
            viewport=b.get("viewport", {"width": 1440, "height": 1000}),
            args=["--disable-blink-features=AutomationControlled", "--disable-popup-blocking"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            yield page
        finally:
            ctx.close()


def is_login_url(page):
    return "/login" in page.url.lower()


def js_click(loc):
    loc.evaluate("e=>e.click()")


def toasts(page):
    out = []
    for sel in [".arco-message:visible", ".byte-message:visible", ".arco-toast:visible", ".byte-toast:visible"]:
        loc = page.locator(sel)
        for i in range(loc.count()):
            try:
                t = loc.nth(i).inner_text().strip()
                if t:
                    out.append(t)
            except Exception:
                pass
    return out


def wait_login(page, cfg, max_minutes=20):
    """等待人工完成登录，成功返回 True。"""
    log(cfg, "请在打开的浏览器中完成番茄作家专区登录（最多等待 %d 分钟）" % max_minutes)
    page.bring_to_front()
    deadline = time.time() + max_minutes * 60
    while time.time() < deadline:
        try:
            if not is_login_url(page):
                body = page.inner_text("body")
                if "作品管理" in body or "章节管理" in body or "作家助手" in body:
                    return True
        except Exception:
            pass
        time.sleep(5)
    return False


def handle_common_modal(page, cfg, ai_first=True):
    """处理错别字/内容检测弹窗；返回 'publish' 表示已到确认发布弹窗。"""
    ms = page.locator(".arco-modal:visible")
    if ms.count() == 0:
        return "none"
    m = ms.first
    try:
        txt = m.inner_text()
    except Exception:
        return "none"
    if "确认发布" in txt or "确认提交" in txt:
        if ai_first:
            group = m.locator(".arco-radio-group").first
            if group.count():
                labels = group.locator("label")
                if labels.count():
                    labels.first.click()
                    time.sleep(0.4)
        return "publish"
    if "内容检测" in txt:
        b = m.locator('button:has-text("仅基础检测")')
        if b.count():
            b.first.click()
            time.sleep(4)
            return "handled"
    if "错别字" in txt:
        b = m.locator('button:has-text("提交")')
        if b.count():
            b.first.click()
            time.sleep(3)
            return "handled"
    return "handled"


def confirm_publish(page, cfg, timeout=80):
    """循环处理弹窗并点击确认；返回 True/False。"""
    for _ in range(timeout // 2):
        st = handle_common_modal(page, cfg)
        if st == "publish":
            m = page.locator(".arco-modal:visible").first
            btn = m.locator("button").filter(has_text="确认提交")
            if btn.count() == 0:
                btn = m.locator("button").filter(has_text="确认发布")
            if btn.count() == 0:
                time.sleep(2)
                continue
            btn.last.click()
            time.sleep(8)
            return True
        time.sleep(2)
    return False


@contextmanager
def file_lock(cfg, name="publisher.lock"):
    """Windows 文件锁，防止计划任务并发。"""
    path = Path(resolve(cfg, name))
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    f.seek(0)
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        raise RuntimeError("已有实例在运行")
    try:
        yield
    finally:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        f.close()


def load_chapters(cfg, book):
    path = Path(resolve(cfg, book["chapters_file"]))
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    by_num = {int(c["number"]): c for c in data["chapters"]}
    intro = data.get("intro", "")
    intro_path = book.get("intro_file")
    if not intro and intro_path:
        intro = Path(resolve(cfg, intro_path)).read_text(encoding="utf-8").strip()
    return data, by_num, intro


def default_book(cfg, key=""):
    books = cfg.get("long_books", {})
    if not books:
        raise SystemExit("配置缺少 long_books")
    if key:
        if key not in books:
            raise SystemExit(f"找不到 long_book: {key}")
        return key, books[key]
    if "default" in books:
        return "default", books["default"]
    k = next(iter(books))
    return k, books[k]


def default_short(cfg, key=""):
    items = cfg.get("short_stories", {})
    if not items:
        raise SystemExit("配置缺少 short_stories")
    if key:
        if key not in items:
            raise SystemExit(f"找不到 short_story: {key}")
        return key, items[key]
    if "default" in items:
        return "default", items["default"]
    k = next(iter(items))
    return k, items[k]


def parse_slot(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")
