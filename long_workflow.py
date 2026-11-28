# -*- coding: utf-8 -*-
"""番茄长篇小说工作流：登录、建书、批量草稿、草稿提交、平台定时、每日补发。

用法示例：
  python long_workflow.py login --config config.json
  python long_workflow.py create-book --config config.json --book demo_completed
  python long_workflow.py build-drafts --config config.json --book demo_completed --from 3 --to 16
  python long_workflow.py publish-draft --config config.json --book demo_completed --draft 7713...
  python long_workflow.py native-schedule --config config.json --book demo_serial --chapter 99 --date 2026-11-29 --time 00:05
  python long_workflow.py daily --config config.json --book demo_completed
  python long_workflow.py status --config config.json --book demo_completed
"""
import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from fanqie_common import (
    atomic_write_json, browser, confirm_publish, default_book, file_lock,
    handle_common_modal, is_login_url, js_click, load_chapters, load_config,
    log, online, resolve,
)

WRITER = "https://fanqienovel.com/main/writer/"


def pick_category_sections(page, tags, index):
    page.locator(".select-view").nth(index).click()
    time.sleep(3)
    modal = page.locator(".category-modal:visible")
    if modal.count() != 1:
        raise RuntimeError("分类弹窗未出现")
    for sec_title, items in tags.items():
        sections = modal.locator(".category-choose-section")
        target = None
        for i in range(sections.count()):
            sec = sections.nth(i)
            t = sec.locator(".category-choose-section-title")
            if t.count() and t.first.inner_text().strip() == sec_title:
                target = sec
                break
        if target is None:
            raise RuntimeError(f"分类分区不存在: {sec_title}")
        for it in items:
            loc = target.locator(".category-choose-item").filter(has_text=it)
            if loc.count() == 0:
                raise RuntimeError(f"分类项不存在: {sec_title}/{it}")
            loc.first.click()
            time.sleep(0.4)
    modal.locator("button").filter(has_text="确认").last.click()
    time.sleep(2)


def fill_book_form(page, cfg, book, intro, dry):
    page.goto(WRITER, wait_until="domcontentloaded", timeout=90000)
    time.sleep(8)
    page.get_by_text("创建新书", exact=True).first.click()
    time.sleep(2)
    page.get_by_text("创建书本", exact=True).first.click()
    time.sleep(5)
    k = page.get_by_text("知道了", exact=True)
    if k.count():
        k.first.click()
        time.sleep(2)

    page.locator('input[placeholder="请输入作品名称"]').fill(book["name"])
    gender = book.get("gender", "女频")
    page.locator("label.serial-radio").filter(has_text=gender).first.click()
    time.sleep(1)
    if book.get("tags"):
        pick_category_sections(page, book["tags"], 0)
    if book.get("content_tags"):
        pick_category_sections(page, book["content_tags"], 1)
    leads = book.get("lead_names", [])
    for i, name in enumerate(leads[:2], 1):
        inp = page.locator(f'input[placeholder="请输入主角名{i}"]')
        if inp.count():
            inp.fill(name)
    page.locator("textarea.serial-textarea").fill(intro)
    if book.get("cover"):
        page.get_by_text("选择封面", exact=True).first.click()
        time.sleep(3)
        fi = page.locator("input[type=file]")
        if fi.count() == 0:
            raise RuntimeError("封面文件输入框未出现")
        fi.first.set_input_files(resolve(cfg, book["cover"]))
        time.sleep(6)
        ok = page.locator(".arco-modal:visible button").filter(has_text="确定")
        if ok.count():
            ok.last.click()
            time.sleep(4)
    page.screenshot(path=str(Path(resolve(cfg, book["work_dir"])) / "create_book_filled.png"), full_page=True)

    captured = {}

    def handler(route):
        req = route.request
        if req.method == "POST" and "/api/author/book/create" in req.url:
            body = req.post_data or ""
            captured["url"] = req.url
            captured["body"] = body
            if dry:
                captured["dry"] = True
                route.abort()
                return
            if book.get("mode") == "serial":
                body = body.replace("sign_pattern=1", "sign_pattern=0")
            route.continue_(post_data=body)
        else:
            route.continue_()

    page.route("**/*", handler)
    resp = {}
    page.on("response", lambda r: resp.update({"status": r.status, "body": r.text()[:2000]})
            if "/api/author/book/create" in r.url else None)
    page.get_by_text("立即创建", exact=True).first.click()
    time.sleep(8)
    print("URL:", page.url)
    print("TOASTS:", [t for t in _toasts(page)])
    print("CREATE_RESP:", json.dumps(resp, ensure_ascii=False))
    if dry:
        out = Path(resolve(cfg, book["work_dir"])) / "create_payload.txt"
        out.write_text(captured.get("url", "") + "\n\n" + captured.get("body", ""), encoding="utf-8")
        print("DRY_PAYLOAD:", out)
    else:
        try:
            data = json.loads(resp.get("body", "{}"))
            book_id = str(data.get("data", {}).get("book_id", "")) or str(data.get("data", {}).get("bookId", ""))
            if book_id:
                print("BOOK_ID:", book_id)
        except Exception:
            pass


def _toasts(page):
    from fanqie_common import toasts
    return toasts(page)


def cmd_login(cfg, args):
    with browser(cfg, headless=False) as page:
        page.goto(WRITER, wait_until="domcontentloaded", timeout=90000)
        time.sleep(3)
        from fanqie_common import wait_login
        ok = wait_login(page, cfg, max_minutes=args.minutes)
        out = Path(cfg["_config_dir"]) / "login_status.json"
        atomic_write_json(out, {"logged_in": ok, "url": page.url,
                                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print("LOGGED_IN" if ok else "NOT_LOGGED_IN", out)
    return 0 if ok else 2


def cmd_create_book(cfg, args):
    key, book = default_book(cfg, args.book)
    _, _, intro = load_chapters(cfg, book)
    assert 50 <= len(intro) <= 500, f"简介长度必须 50-500 字，当前 {len(intro)}"
    Path(resolve(cfg, book["work_dir"])).mkdir(parents=True, exist_ok=True)
    with browser(cfg, headless=not args.show) as page:
        fill_book_form(page, cfg, book, intro, args.dry)
    return 0


def cmd_build_drafts(cfg, args):
    key, book = default_book(cfg, args.book)
    data, by_num, _ = load_chapters(cfg, book)
    state_path = resolve(cfg, book["state_file"])
    state = json.loads(Path(state_path).read_text(encoding="utf-8-sig")) if Path(state_path).exists() else {
        "book_id": book["book_id"], "title": book["name"], "chapters": {}, "drafts": {}, "plan": {},
    }
    state.setdefault("chapters", {})
    state.setdefault("drafts", {})
    state.setdefault("plan", {})

    numbers = sorted(by_num)
    start = args.start or numbers[0]
    end = args.end or numbers[-1]
    targets = [n for n in numbers if start <= n <= end
               and (args.force or (str(n) not in state["drafts"] and state["chapters"].get(str(n), {}).get("status") != "published"))]

    if book.get("schedule") and args.plan_start:
        slots = book["schedule"].get("slots", ["08:00"])
        d0 = datetime.strptime(args.plan_start, "%Y-%m-%d").date()
        for i, n in enumerate(range(3, numbers[-1] + 1)):
            day = d0 + timedelta(days=i // len(slots))
            state["plan"][str(n)] = f"{day.isoformat()} {slots[i % len(slots)]}"
        atomic_write_json(state_path, state)

    print(f"BOOK={key} targets={len(targets)} range={start}-{end}")
    if args.dry:
        print("DRY_TARGETS:", targets)
        return 0

    new_url = f"https://fanqienovel.com/main/writer/{book['book_id']}/publish/?enter_from=newchapter_0"
    with browser(cfg) as page:
        for n in targets:
            ch = by_num[n]
            log(cfg, f"=== 第{n}章 {ch['title']} {ch.get('chars', len(ch['body']))}字 ===",
                logdir=resolve(cfg, book["work_dir"]) + "\\logs")
            try:
                page.goto(new_url, wait_until="domcontentloaded", timeout=90000)
                time.sleep(7)
                if is_login_url(page):
                    print("LOGIN_EXPIRED")
                    return 2
                serial = page.locator("input.serial-input").first
                serial.click()
                serial.press("Control+a")
                serial.fill(str(n))
                time.sleep(0.4)
                page.locator('input[placeholder="请输入标题"]').first.fill(ch["title"])
                body = page.locator('div.ProseMirror[contenteditable="true"]').first
                body.click()
                body.fill(ch["body"])
                time.sleep(1.5)
                blen = len(body.inner_text())
                if blen < 1000:
                    print(f"BODY_TOO_SHORT:{blen}, stop")
                    return 1
                page.locator('button:has-text("存草稿")').first.click()
                time.sleep(5)
                m = re.search(r"/publish/(\d+)", page.url)
                if not m:
                    print("NO_DRAFT_ID:", page.url)
                    return 1
                draft_id = m.group(1)
                state["drafts"][str(n)] = draft_id
                if str(n) not in state["plan"]:
                    state["plan"][str(n)] = ""
                atomic_write_json(state_path, state)
                print(f"DRAFT {n} -> {draft_id}")
                time.sleep(3)
            except Exception as ex:
                print("EX:", repr(ex))
                return 1
    print("DRAFTS_TOTAL:", len(state["drafts"]))
    return 0


def _open_and_confirm_draft(page, cfg, book, chapter, draft_id):
    url = f"https://fanqienovel.com/main/writer/{book['book_id']}/publish/{draft_id}/?enter_from=modifydraft"
    page.goto(url, wait_until="domcontentloaded", timeout=90000)
    time.sleep(8)
    if is_login_url(page):
        return False, "login"
    page.locator('button:has-text("下一步")').first.click()
    time.sleep(3)
    if not confirm_publish(page, cfg):
        return False, "no_publish_modal"
    manage = f"https://fanqienovel.com/main/writer/chapter-manage/{book['book_id']}"
    if "chapter-manage" not in page.url:
        page.goto(manage, wait_until="domcontentloaded", timeout=60000)
        time.sleep(6)
    txt = page.inner_text("body")
    if f"第{chapter}章" in txt and any(s in txt for s in ("审核中", "待发布", "已发布")):
        return True, ""
    return False, "verify_failed"


def cmd_publish_draft(cfg, args):
    key, book = default_book(cfg, args.book)
    with browser(cfg) as page:
        ok, reason = _open_and_confirm_draft(page, cfg, book, args.chapter, args.draft)
        print("PUBLISHED" if ok else f"FAILED:{reason}")
        if ok:
            state_path = resolve(cfg, book["state_file"])
            if Path(state_path).exists():
                state = json.loads(Path(state_path).read_text(encoding="utf-8-sig"))
                state.setdefault("chapters", {})[str(args.chapter)] = {
                    "status": "published", "at": datetime.now().strftime("%Y-%m-%d %H:%M")}
                atomic_write_json(state_path, state)
    return 0 if ok else 1


def _create_and_schedule(page, cfg, book, ch, num, date_s, clock, dry, draft_id=""):
    if draft_id:
        start_url = f"https://fanqienovel.com/main/writer/{book['book_id']}/publish/{draft_id}/?enter_from=modifydraft"
    else:
        start_url = f"https://fanqienovel.com/main/writer/{book['book_id']}/publish/?enter_from=newchapter_0"
    page.goto(start_url, wait_until="domcontentloaded", timeout=90000)
    time.sleep(8)
    if is_login_url(page):
        return False, "login", draft_id
    serial = page.locator("input.serial-input").first
    serial.click()
    serial.press("Control+a")
    serial.fill(str(num))
    time.sleep(0.4)
    page.locator('input[placeholder="请输入标题"]').first.fill(ch["title"])
    body = page.locator('div.ProseMirror[contenteditable="true"]').first
    body.click()
    body.fill(ch["body"])
    time.sleep(2)
    if len(body.inner_text()) < 1000:
        return False, "body_too_short", ""
    page.locator('button:has-text("存草稿")').first.click()
    time.sleep(6)
    m = re.search(r"/publish/(\d+)", page.url)
    draft_id = m.group(1) if m else ""
    page.locator('button:has-text("下一步")').first.click()
    time.sleep(3)

    modal = None
    for _ in range(50):
        st = handle_common_modal(page, cfg)
        if st == "publish":
            modal = page.locator(".arco-modal:visible").first
            break
        if st == "none":
            time.sleep(2)
    if modal is None:
        return False, "no_publish_modal", draft_id

    sw = modal.locator('button[role="switch"]').first
    if sw.count() and sw.get_attribute("aria-checked") != "true":
        sw.click()
        time.sleep(1)
    ai = modal.locator(".arco-radio-group").first
    if ai.count():
        ai.locator("label").first.click()
        time.sleep(0.4)
    din = modal.locator('input[placeholder="请选择日期"]').first
    tin = modal.locator('input[placeholder="请选择时间"]').first
    for inp, val in ((din, date_s), (tin, clock)):
        inp.click()
        time.sleep(0.6)
        inp.press("Control+a")
        inp.type(val, delay=50)
        inp.press("Enter")
        time.sleep(1.2)
    if din.input_value() != date_s or tin.input_value() != clock:
        return False, "datetime_mismatch", draft_id
    if dry:
        return True, "dry", draft_id
    modal.locator('button:has-text("确认发布")').first.click()
    time.sleep(8)
    manage = f"https://fanqienovel.com/main/writer/chapter-manage/{book['book_id']}"
    if "chapter-manage" not in page.url:
        page.goto(manage, wait_until="domcontentloaded", timeout=60000)
        time.sleep(6)
    txt = page.inner_text("body")
    if f"第{num}章" in txt:
        return True, "", draft_id
    return False, "verify_failed", draft_id


def cmd_native_schedule(cfg, args):
    key, book = default_book(cfg, args.book)
    _, by_num, _ = load_chapters(cfg, book)
    ch = by_num[args.chapter]
    with browser(cfg) as page:
        ok, reason, draft_id = _create_and_schedule(
            page, cfg, book, ch, args.chapter, args.date, args.time, args.dry)
        print(json.dumps({"ok": ok, "reason": reason, "draft_id": draft_id}, ensure_ascii=False))
    return 0 if ok else 1


def cmd_daily(cfg, args):
    key, book = default_book(cfg, args.book)
    state_path = resolve(cfg, book["state_file"])
    if not Path(state_path).exists():
        print("NO_STATE:", state_path)
        return 1
    state = json.loads(Path(state_path).read_text(encoding="utf-8-sig"))
    plan = state.get("plan", {})
    chapters = state.setdefault("chapters", {})
    drafts = state.get("drafts", {})
    now = datetime.now()
    pending = sorted((int(n) for n in plan if chapters.get(str(n), {}).get("status") != "published"))
    due = [n for n in pending if plan[str(n)] and datetime.strptime(plan[str(n)], "%Y-%m-%d %H:%M") <= now]
    logdir = resolve(cfg, book["work_dir"]) + "\\logs"
    log(cfg, f"=== {book['name']} 每日发布 ===", logdir=logdir)
    log(cfg, f"待发布 {len(pending)} 章，已到点 {len(due)} 章，当前 {now:%Y-%m-%d %H:%M}", logdir=logdir)
    if args.dry:
        print("DUE:", [(n, plan[str(n)], drafts.get(str(n), "")) for n in due[:args.max_per_run]])
        return 0
    if not due:
        return 0
    if not online():
        log(cfg, "网络不可用，退出", logdir=logdir)
        return 0
    max_per_run = args.max_per_run or book.get("schedule", {}).get("max_per_run", 2)
    made = 0
    try:
        with file_lock(cfg, book.get("lock_file", "publisher.lock")):
            with browser(cfg) as page:
                for n in due:
                    if made >= max_per_run:
                        log(cfg, f"本轮已达上限 {max_per_run} 章", logdir=logdir)
                        break
                    draft_id = drafts.get(str(n))
                    if not draft_id:
                        log(cfg, f"第{n}章缺少草稿ID，停止", logdir=logdir)
                        return 1
                    ok, reason = _open_and_confirm_draft(page, cfg, book, n, draft_id)
                    if not ok:
                        log(cfg, f"第{n}章发布失败：{reason}", logdir=logdir)
                        return 1
                    chapters[str(n)] = {"status": "published", "at": now.strftime("%Y-%m-%d %H:%M")}
                    atomic_write_json(state_path, state)
                    log(cfg, f"第{n}章已提交", logdir=logdir)
                    made += 1
                    time.sleep(5)
    except RuntimeError as ex:
        log(cfg, str(ex), logdir=logdir)
        return 0
    log(cfg, f"=== 完成：发布 {made} 章 ===", logdir=logdir)
    return 0


def _next_slot(date_s, clock, slots):
    if not clock:
        return date_s, slots[0]
    i = slots.index(clock) if clock in slots else -1
    if i + 1 < len(slots):
        return date_s, slots[i + 1]
    d = datetime.strptime(date_s, "%Y-%m-%d").date() + timedelta(days=1)
    return d.isoformat(), slots[0]


def _slot_dt(date_s, clock):
    return datetime.strptime(f"{date_s} {clock}", "%Y-%m-%d %H:%M")


def cmd_buffer(cfg, args):
    """连载模式：保证未来 buffer_days 天已用平台原生定时发布排满。"""
    key, book = default_book(cfg, args.book)
    _, by_num, _ = load_chapters(cfg, book)
    max_chapter = args.max_chapter or max(by_num)
    slots = book.get("schedule", {}).get("slots", ["00:05", "00:15"])
    buffer_n = book.get("schedule", {}).get("buffer_days", 7) * len(slots)
    state_path = resolve(cfg, book["state_file"])
    if Path(state_path).exists():
        state = json.loads(Path(state_path).read_text(encoding="utf-8-sig"))
    else:
        state = {
            "last_chapter": args.start_chapter,
            "last_date": args.start_date or datetime.now().strftime("%Y-%m-%d"),
            "last_time": "",
            "pending_draft_id": "",
            "history": [],
        }
    state.setdefault("history", [])
    state.setdefault("pending_draft_id", "")
    now = datetime.now()
    future = sum(1 for h in state["history"]
                 if _slot_dt(h["date"], h["time"]) > now)
    print(f"STATE: last={state['last_chapter']} @ {state['last_date']} {state['last_time']} "
          f"future={future}/{buffer_n}")
    to_make = []
    last_ch, last_d, last_t = state["last_chapter"], state["last_date"], state["last_time"]
    while last_ch < max_chapter and future + len(to_make) < buffer_n:
        n = last_ch + 1
        d, t = _next_slot(last_d, last_t, slots)
        while _slot_dt(d, t) <= now:
            d, t = _next_slot(d, t, slots)
        to_make.append((n, d, t))
        last_ch, last_d, last_t = n, d, t
    print("TO_SCHEDULE:", to_make[:20], "count=", len(to_make))
    if args.dry or not to_make:
        return 0
    if not online():
        print("OFFLINE")
        return 0
    logdir = resolve(cfg, book["work_dir"]) + "\\logs"
    try:
        with file_lock(cfg, book.get("lock_file", "runner.lock")):
            with browser(cfg) as page:
                for n, d, t in to_make:
                    ch = by_num[n]
                    log(cfg, f"=== 第{n}章 {ch['title']} -> {d} {t} ===", logdir=logdir)
                    ok, reason, draft_id = _create_and_schedule(
                        page, cfg, book, ch, n,
                        d, t, False, draft_id=state.get("pending_draft_id", ""))
                    if not ok:
                        state["pending_draft_id"] = draft_id or state.get("pending_draft_id", "")
                        atomic_write_json(state_path, state)
                        log(cfg, f"排期失败：{reason}", logdir=logdir)
                        return 1
                    state["last_chapter"] = n
                    state["last_date"] = d
                    state["last_time"] = t
                    state["pending_draft_id"] = ""
                    state["history"].append({"chapter": n, "date": d, "time": t})
                    atomic_write_json(state_path, state)
                    time.sleep(5)
    except RuntimeError as ex:
        log(cfg, str(ex), logdir=logdir)
        return 0
    print("BUFFER_DONE:", len(to_make))
    return 0


def cmd_status(cfg, args):
    key, book = default_book(cfg, args.book)
    print("BOOK:", key, book.get("name"), book.get("book_id"), "mode=", book.get("mode", "completed"))
    state_path = resolve(cfg, book["state_file"])
    if Path(state_path).exists():
        state = json.loads(Path(state_path).read_text(encoding="utf-8-sig"))
        plan = state.get("plan", {})
        chapters = state.get("chapters", {})
        drafts = state.get("drafts", {})
        published = sum(1 for v in chapters.values() if v.get("status") == "published")
        print(f"STATE: plan={len(plan)} drafts={len(drafts)} published={published}")
        now = datetime.now()
        upcoming = [(n, plan[n]) for n in plan
                    if chapters.get(n, {}).get("status") != "published"
                    and plan[n] and datetime.strptime(plan[n], "%Y-%m-%d %H:%M") > now]
        upcoming.sort(key=lambda x: x[1])
        for n, t in upcoming[:5]:
            print("  NEXT:", n, t, "draft=", drafts.get(n, ""))
    else:
        print("STATE: missing", state_path)
    return 0


def main():
    ap = argparse.ArgumentParser(description="番茄长篇小说发布工作流")
    ap.add_argument("--config", required=True, help="配置文件路径")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("login")
    p.add_argument("--minutes", type=int, default=20)

    p = sub.add_parser("create-book")
    p.add_argument("--book", default="")
    p.add_argument("--dry", action="store_true")
    p.add_argument("--show", action="store_true")

    p = sub.add_parser("build-drafts")
    p.add_argument("--book", default="")
    p.add_argument("--from", dest="start", type=int, default=0)
    p.add_argument("--to", dest="end", type=int, default=0)
    p.add_argument("--plan-start", default="")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry", action="store_true")

    p = sub.add_parser("publish-draft")
    p.add_argument("--book", default="")
    p.add_argument("--chapter", type=int, required=True)
    p.add_argument("--draft", required=True)

    p = sub.add_parser("native-schedule")
    p.add_argument("--book", default="")
    p.add_argument("--chapter", type=int, required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--time", required=True)
    p.add_argument("--dry", action="store_true")

    p = sub.add_parser("daily")
    p.add_argument("--book", default="")
    p.add_argument("--max-per-run", type=int, default=0)
    p.add_argument("--dry", action="store_true")

    p = sub.add_parser("buffer")
    p.add_argument("--book", default="")
    p.add_argument("--start-chapter", type=int, default=0)
    p.add_argument("--start-date", default="")
    p.add_argument("--max-chapter", type=int, default=0)
    p.add_argument("--dry", action="store_true")

    p = sub.add_parser("status")
    p.add_argument("--book", default="")

    args = ap.parse_args()
    cfg = load_config(args.config)
    fn = {
        "login": cmd_login,
        "create-book": cmd_create_book,
        "build-drafts": cmd_build_drafts,
        "publish-draft": cmd_publish_draft,
        "native-schedule": cmd_native_schedule,
        "daily": cmd_daily,
        "buffer": cmd_buffer,
        "status": cmd_status,
    }[args.cmd]
    return fn(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
