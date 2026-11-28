# -*- coding: utf-8 -*-
"""番茄短故事工作流：新建发布、已建故事收口、空白草稿清理、列表核对。

用法示例：
  python short_workflow.py publish --config config.json --story demo_short_a
  python short_workflow.py finalize --config config.json --story demo_short_a --story-id 7713...
  python short_workflow.py cleanup-drafts --config config.json
  python short_workflow.py list --config config.json
"""
import argparse
import json
import re
import sys
import time

from fanqie_common import (
    atomic_write_json, browser, default_short, js_click, load_config, log,
    resolve, toasts,
)

NEW_URL = "https://fanqienovel.com/main/writer/publish-short/?enter_from=NEWCHAPTER_1"
EDIT_URL = "https://fanqienovel.com/main/writer/publish-short/{sid}?enter_from=NEWCHAPTER_1"
MANAGE = "https://fanqienovel.com/main/writer/short-manage"


def story_body(cfg, story):
    return open(resolve(cfg, story["body_file"]), encoding="utf-8").read()


def fill_editor(page, cfg, story, body=None):
    title = page.locator('textarea[placeholder="请输入短故事名称"]')
    if title.count():
        title.fill(story["title"])
        time.sleep(0.5)
    ed = page.locator("div.ProseMirror").first
    ed.click()
    ed.fill(body if body is not None else story_body(cfg, story))
    time.sleep(2)
    return len(ed.inner_text())


def upload_cover(page, cfg, story):
    cov = page.locator(".publish-short-config-book-cover-content")
    if cov.locator("img").count() > 0:
        return True
    page.locator(".publish-short-config-book-cover-content-desc").first.evaluate("e=>e.click()")
    time.sleep(2)
    if page.locator("input[type=file]").count() == 0:
        for t in ["本地上传", "制作封面"]:
            b = page.get_by_text(t, exact=True)
            if b.count():
                js_click(b.first)
                time.sleep(2)
            if page.locator("input[type=file]").count():
                break
    fi = page.locator("input[type=file]")
    if fi.count() == 0:
        print("COVER_NO_FILE_INPUT")
        return False
    fi.first.set_input_files(resolve(cfg, story["cover"]))
    time.sleep(6)
    cbs = page.locator("input[type=checkbox]")
    for i in range(cbs.count()):
        try:
            if not cbs.nth(i).is_checked():
                cbs.nth(i).evaluate("e=>e.click()")
        except Exception:
            pass
    time.sleep(1)
    up = page.locator("button:visible").filter(has_text="确认上传")
    if up.count():
        js_click(up.first)
        time.sleep(5)
    for _ in range(4):
        ms = page.locator(".arco-modal:visible")
        if ms.count() == 0:
            break
        b = ms.first.locator("button:visible").filter(has_text="我已阅读并同意")
        if b.count():
            js_click(b.last)
        time.sleep(2)
    dw = page.locator(".byte-drawer-wrapper:visible")
    if dw.count():
        ok = dw.first.locator("button:visible").filter(has_text="确定")
        if ok.count():
            js_click(ok.last)
            time.sleep(4)
    print("COVER_IMGS:", cov.locator("img").count())
    return cov.locator("img").count() > 0


def select_category(page, category):
    el = page.locator(".publish-short-category-select").first
    if el.count() == 0:
        return False
    if category in el.inner_text():
        return True
    el.evaluate("e=>e.click()")
    time.sleep(2)
    opt = page.locator(".publish-short-category-select-item").filter(has_text=category)
    if opt.count() == 0:
        print("CAT_MISSING:", category)
        return False
    js_click(opt.first)
    time.sleep(2)
    page.keyboard.press("Escape")
    time.sleep(1)
    print("CAT_NOW:", el.inner_text().strip())
    return category in el.inner_text()


def set_ai(page):
    radios = page.locator(".arco-radio")
    for i in range(radios.count()):
        if radios.nth(i).inner_text().strip() == "是":
            js_click(radios.nth(i))
            time.sleep(0.5)
            return "arco-radio-checked" in (radios.nth(i).get_attribute("class") or "")
    return False


def accept_agreement(page):
    agree = page.get_by_text("我已阅读短故事发布事项", exact=False).first
    if agree.count() == 0:
        return False
    agree.evaluate("e=>{const d=e.closest('div');const l=d&&d.querySelector('label.arco-checkbox');if(l)l.id='agreeLabel';}")
    checked = agree.evaluate("e=>{const d=e.closest('div');const i=d&&d.querySelector('input[type=checkbox]');return i?i.checked:null;}")
    if checked:
        return True
    page.locator("#agreeLabel").click(force=True)
    time.sleep(2)
    ms = page.locator(".arco-modal:visible")
    if ms.count():
        b = ms.first.locator("button:visible").filter(has_text="我已阅读并同意")
        if b.count():
            js_click(b.last)
            time.sleep(2)
    checked2 = agree.evaluate("e=>{const d=e.closest('div');const i=d&&d.querySelector('input[type=checkbox]');return i?i.checked:null;}")
    print("AGREE:", checked2)
    return bool(checked2)


def set_trial(page):
    go = page.get_by_text("去设置", exact=True)
    if go.count():
        js_click(go.first)
        print("TRIAL_SET")
        time.sleep(3)
        return True
    return False


def click_next(page):
    nxt = page.locator('button[data-apm-action="core_chain_short_story_next_confirm"]')
    if nxt.count() == 0:
        nxt = page.locator("button:visible").filter(has_text="下一步")
    if nxt.count() == 0:
        return False
    js_click(nxt.first)
    time.sleep(10)
    return True


def handle_publish_warning(page):
    pm = page.locator(".byte-modal:visible").filter(has_text="发布提示")
    if pm.count() == 0:
        return False
    print("PUBLISH_WARNING:", pm.first.inner_text()[:160].replace("\n", " | "))
    go = pm.first.locator("button:visible").filter(has_text="继续发布")
    if go.count() == 0:
        return False
    js_click(go.last)
    time.sleep(5)
    return True


def handle_submit_confirm(page):
    cm = page.locator(".byte-modal:visible, .arco-modal:visible").filter(has_text="提交确认")
    if cm.count() == 0:
        return False
    ok = cm.last.locator("button:visible").filter(has_text="确定")
    if ok.count() == 0:
        return False
    js_click(ok.last)
    time.sleep(12)
    return True


def resume_draft_if_asked(page):
    cont = page.locator("button:visible").filter(has_text="继续编辑")
    if cont.count():
        js_click(cont.first)
        time.sleep(5)
        print("RESUMED_DRAFT")
        return True
    return False


def apply_form_settings(page, cfg, story):
    upload_cover(page, cfg, story)
    select_category(page, story.get("category", "悬疑惊悚"))
    set_ai(page)
    accept_agreement(page)
    set_trial(page)


def verify(page, title, category=""):
    page.goto(MANAGE, wait_until="domcontentloaded", timeout=90000)
    time.sleep(8)
    txt = page.inner_text("body")
    ok = title in txt
    status = "已发布" if (ok and "已发布" in txt) else ("审核中" if ok and "审核中" in txt else "未确认")
    print("VERIFY:", "FOUND" if ok else "NOT_FOUND", status)
    return ok


def cmd_publish(cfg, args):
    key, story = default_short(cfg, args.story)
    body = story_body(cfg, story)
    print("BODY_CHARS:", len(body))
    if args.dry:
        print("DRY_STOP_BEFORE_SUBMIT")
        return 0
    with browser(cfg) as page:
        page.goto(NEW_URL, wait_until="domcontentloaded", timeout=90000)
        time.sleep(9)
        print("EDITOR_LEN:", fill_editor(page, cfg, story, body))
        apply_form_settings(page, cfg, story)
        if not click_next(page):
            print("NEXT_NOT_FOUND")
            return 1
        m = re.search(r"/publish-short/(\d+)", page.url)
        if m:
            sid = m.group(1)
            print("STORY_ID:", sid)
            resume_draft_if_asked(page)
            fill_editor(page, cfg, story, body)
            apply_form_settings(page, cfg, story)
            if not click_next(page):
                print("NEXT_NOT_FOUND_SECOND")
                return 1
        handle_publish_warning(page)
        if not args.dry_confirm:
            handle_submit_confirm(page)
        print("TOASTS:", toasts(page))
        print("URL:", page.url)
        verify(page, story["title"])
    return 0


def cmd_finalize(cfg, args):
    key, story = default_short(cfg, args.story)
    body = story_body(cfg, story)
    with browser(cfg) as page:
        page.goto(EDIT_URL.format(sid=args.story_id), wait_until="domcontentloaded", timeout=90000)
        time.sleep(9)
        resume_draft_if_asked(page)
        fill_editor(page, cfg, story, body)
        apply_form_settings(page, cfg, story)
        if not click_next(page):
            print("NEXT_NOT_FOUND")
            return 1
        handle_publish_warning(page)
        if not args.dry_confirm:
            handle_submit_confirm(page)
        print("TOASTS:", toasts(page))
        print("URL:", page.url)
        verify(page, story["title"])
    return 0


def cmd_cleanup(cfg, args):
    with browser(cfg) as page:
        page.goto(MANAGE, wait_until="domcontentloaded", timeout=90000)
        time.sleep(8)
        tab = page.get_by_text("草稿箱", exact=True)
        if tab.count():
            js_click(tab.first)
            time.sleep(4)
        deleted = 0
        for _ in range(200):
            cards = page.locator(".short-article-item-wrapper")
            target = None
            for i in range(cards.count()):
                c = cards.nth(i)
                try:
                    txt = c.inner_text()
                except Exception:
                    continue
                if "未命名草稿" in txt and "0字" in txt:
                    target = c
                    break
            if target is None:
                break
            btns = target.locator(".short-article-item-subright-btns svg")
            if btns.count() < 2:
                break
            target.hover()
            time.sleep(0.4)
            btns.last.click(force=True)
            time.sleep(2)
            mods = page.locator(".arco-modal:visible, .byte-modal:visible")
            if mods.count() == 0:
                break
            m = mods.first
            b = m.locator("button:visible").filter(has_text="确认")
            if b.count() == 0:
                b = m.locator("button:visible").filter(has_text="确定")
            if b.count() == 0:
                break
            js_click(b.last)
            time.sleep(2)
            deleted += 1
        print("DELETED_BLANK_DRAFTS:", deleted)
    return 0


def cmd_list(cfg, args):
    with browser(cfg) as page:
        page.goto(MANAGE, wait_until="domcontentloaded", timeout=90000)
        time.sleep(8)
        txt = page.inner_text("body")
        print(txt[:3000])
    return 0


def main():
    ap = argparse.ArgumentParser(description="番茄短故事发布工作流")
    ap.add_argument("--config", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("publish")
    p.add_argument("--story", default="")
    p.add_argument("--dry", action="store_true")
    p.add_argument("--dry-confirm", action="store_true", help="走到提交确认弹窗但不点确定")

    p = sub.add_parser("finalize")
    p.add_argument("--story", default="")
    p.add_argument("--story-id", required=True)
    p.add_argument("--dry-confirm", action="store_true")

    sub.add_parser("cleanup-drafts")
    sub.add_parser("list")

    args = ap.parse_args()
    cfg = load_config(args.config)
    fn = {
        "publish": cmd_publish,
        "finalize": cmd_finalize,
        "cleanup-drafts": cmd_cleanup,
        "list": cmd_list,
    }[args.cmd]
    return fn(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
