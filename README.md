# 番茄小说发布工作流（长篇 + 短篇）

> 一套配置驱动的可复用工作流：登录 → 建书 → 批量上传章节 → 平台定时/本机定时 → 短故事发布 → 验收。  
> 仓库只含代码与示例配置，不含账号、登录态、真实书稿或书号；请先用测试书跑通，再用于正式作品。
>
> **免责声明**：本项目仅用于学习与自动化研究，与番茄小说平台无关联。使用前请阅读并遵守平台规则；因使用本项目导致的账号、内容或法律风险由使用者自行承担。

## 1. 目录结构

```
番茄发布工作流/
├─ config.example.json     # 配置模板（含四部示例作品，改成自己的）
├─ fanqie_common.py        # 公共模块：配置/日志/浏览器/锁/弹窗
├─ long_workflow.py        # 长篇：login/create-book/build-drafts/publish-draft/native-schedule/buffer/daily/status
├─ short_workflow.py       # 短篇：publish/finalize/cleanup-drafts/list
├─ register_tasks.ps1      # 注册 Windows 每日计划任务 + 登录自启
├─ run_daily.bat           # 手动跑一次每日提交
├─ backup_to_cloud.ps1     # 打包备份到云端同步目录（排除登录态）
└─ README.md
```

## 2. 一次性准备

1. 复制配置：`copy config.example.json config.json`，按新作品修改路径与书名。  
2. 安装依赖：`python -m pip install playwright`，并确保 Chromium 存在（默认路径见配置 `browser.chrome`）。  
3. 登录（只需一次，登录态存 `browser.profile`）：

```
python long_workflow.py login --config config.json
```

浏览器会打开番茄作家专区，人工完成手机号+验证码；成功后写入 `login_status.json`。登录态过期时重跑此命令。

## 3. 长篇小说

### 3.1 两种模式

| 模式 | 适用 | 发布方式 | 命令 |
|---|---|---|---|
| `serial` 连载 | 平台允许连载签约的书（如示例连载） | 平台原生“定时发布”，提前排未来 7 天 | `buffer` |
| `completed` 完本 | 平台只允许完本签约的新书（如示例完本） | 章节先存草稿，本机计划任务按时间提交 | `build-drafts` + `daily` |

### 3.2 建书

需要 `chapters.json`（含 `intro` 与 `chapters[].number/title/body`）。配置好 `tags`、`content_tags`、`cover`、`gender` 后：

```
python long_workflow.py create-book --config config.json --book demo_completed --dry   # 只捕获建书请求，不创建
python long_workflow.py create-book --config config.json --book demo_completed          # 真正创建
```

脚本会拦截 `POST /api/author/book/create/v0/`：`mode=serial` 时把 `sign_pattern` 改为 0，`completed` 保持 1。创建成功会打印 `BOOK_ID`，把它填回配置。

### 3.3 批量存草稿（完本模式）

```
python long_workflow.py build-drafts --config config.json --book demo_completed --from 3 --to 16 --plan-start 2026-11-29
```

- 每章自动填章节号/标题/正文 → 存草稿 → 记录 `draft_id` 到 `state_file`。
- 正文不足 1000 字会停止（平台限制）。
- `--plan-start` 会按 `schedule.slots` 自动生成计划时间。

### 3.4 提交草稿

```
python long_workflow.py publish-draft --config config.json --book demo_completed --chapter 3 --draft 7713181790814355992
```

流程：打开草稿 → 下一步 → 仅基础检测/跳过错别字 → AI=是 → 确认提交 → 章节管理校验。

### 3.5 平台原生定时（连载模式）

单章试排：

```
python long_workflow.py native-schedule --config config.json --book demo_serial --chapter 99 --date 2026-11-29 --time 00:05 --dry
```

去掉 `--dry` 即真正排期；确认后校验章节管理出现该章。

自动补缓冲（未来 7 天）：

```
python long_workflow.py buffer --config config.json --book demo_serial --start-chapter 98 --start-date 2026-11-29 --dry
python long_workflow.py buffer --config config.json --book demo_serial --start-chapter 98 --start-date 2026-11-29
```

- 每次补到 `buffer_days × slots` 章（默认 7×2=14 章）。
- 状态存 `last_chapter/last_date/last_time/pending_draft_id/history`；失败保留草稿 ID，下次续跑复用。
- 文件锁防并发；断网直接退出。

### 3.6 本机每日提交（完本模式）

```
python long_workflow.py daily --config config.json --book demo_completed --dry        # 只打印到点章节
python long_workflow.py daily --config config.json --book demo_completed --max-per-run 2
```

- 读取 `state_file.plan`，只提交计划时间已到的章节，每次最多 2 章。
- 幂等：已 `published` 的章节跳过；失败停止并保留状态。
- 日志写 `work_dir/logs/run_YYYYMMDD.log`。

### 3.7 注册计划任务

```
powershell -NoProfile -ExecutionPolicy Bypass -File register_tasks.ps1 `
  -ConfigPath ".\config.json" `
  -Book demo_completed -Times "08:00,20:00" -TaskPrefix "Demo_Completed_Publish" -Startup
```

- 每个时间点建一个 `schtasks` 任务，调用 `long_workflow.py daily`。
- `-Startup` 在启动文件夹建快捷方式，登录后补发。
- 连载模式可把 `-Book demo_serial` 与 `run_daily.bat` 改成 `buffer` 的包装命令。

## 4. 短篇小说

### 4.1 发布新短篇

```
python short_workflow.py publish --config config.json --story demo_short_a
```

完整链路：

1. 新建页填标题、正文（支持 3 万字）。
2. 封面：本地上传 → 勾协议 → 确认上传 → 发布事项弹窗同意 → 抽屉“确定”。
3. 分类 → AI=是 → 发布协议（点 label → 弹窗同意）→ 试读比例（去设置，默认 30%）。
4. 下一步 → 若跳到 `publish-short/<id>` 并提示“有刚刚更新的草稿”→ 自动“继续编辑”并重设字段。
5. 发布提示 → 继续发布 → 提交确认 → 确定。
6. 短故事管理页校验标题与状态。

`--dry` 只校验配置和正文，不打开浏览器；`--dry-confirm` 走到提交确认但不点确定。

### 4.2 已建故事收口

```
python short_workflow.py finalize --config config.json --story demo_short_b --story-id 7713196042484728345
```

### 4.3 清理空白草稿

每次打开短故事编辑页都会生成一条空白草稿，探测/失败重试会堆积：

```
python short_workflow.py cleanup-drafts --config config.json
```

只删除“未命名草稿 + 0字”的记录，用户已有草稿不受影响。

### 4.4 列表核对

```
python short_workflow.py list --config config.json
```

## 5. 云端备份（怎么存在云端）

工作流与作品正文分开备份，**永远不要上传 `browser_profile`**（含登录态）。

### 5.1 一键打包到网盘同步目录

```
powershell -NoProfile -ExecutionPolicy Bypass -File backup_to_cloud.ps1 `
  -TargetDir "<BACKUP_DIR>\fanqie-publish-workflow"
```

生成 `fanqie-publish-workflow-YYYYMMDD-HHMMSS.zip`，自动排除 `browser_profile/`、`logs/`、`__pycache__/`、`.git/`。

### 5.2 GitHub 私有仓库（推荐）

```
cd .
git init
git add .
git commit -m "fanqie publish workflow"
git remote add origin git@github.com:<账号>/<私有仓库>.git
git push -u origin main
```

`.gitignore` 至少包含：

```
browser_profile/
logs/
__pycache__/
*.pyc
config.json
```

> 作品正文建议单独放在私有仓库或网盘；工作流代码与作品库分开，避免把登录态、账号路径混进作品库。

### 5.3 归档到自己的笔记/知识库（可选）

每次改完脚本后，把变更记录、配置项、已知坑归档到你自己的知识库：

```
# 例：写一条项目记录或更新日志，不要求特定工具
```

不要提交 `config.json`、`browser_profile/`、日志和真实书稿。

## 6. 复用到新作品（检查清单）

### 新长篇

1. 把正文整理成 `chapters.json`：`{ "intro": "...", "chapters": [{"number":1,"title":"...","body":"..."}] }`。
2. 在 `config.json.long_books` 增加一项：`name/book_id/mode/work_dir/chapters_file/state_file/cover/tags/schedule`。
3. `create-book` → 回填 `book_id`。
4. `build-drafts`（完本）或 `buffer`（连载）。
5. `daily` 试跑 `--dry`，再注册计划任务。
6. 验收：章节管理状态、时间、字数逐条核对。

### 新短篇

1. 准备 `正文.txt` 与封面图（600×800 或 1024×1536 实测可用）。
2. 在 `config.json.short_stories` 增加一项：`title/body_file/cover/category/ai/trial_ratio`。
3. `short_workflow.py publish --story <key>`。
4. 到 `short-manage` 核对“已发布/审核中”。
5. 跑一次 `cleanup-drafts` 清掉探测残留。

## 7. 已知坑

| 现象 | 原因 | 处置 |
|---|---|---|
| 建书返回 `-2058` | 新账号不支持连载签约 | 改 `mode=completed`，走草稿+本机定时 |
| 点下一步无反应且无 toast | 封面/分类/AI/协议/试读未齐 | 用 `--dry`/`probe` 脚本逐项检查；短篇必须同会话设置 |
| `标题已存在` | 书名/短故事名全局唯一 | 加副标题，如《示例短篇 A》 |
| 封面抽屉挡住了点击 | 协议抽屉未关 | 点抽屉“确定”，不要按 Escape |
| 短故事协议点了没勾上 | 受控组件 | 点 label → 弹窗“我已阅读并同意” |
| 短故事试读被拦 | 未设置试读比例 | 点“去设置”（默认 30%） |
| 章节管理显示 0 章 | 只存了草稿，未提交 | 跑 `daily` 或 `publish-draft` |
| 夜间提交卡审核 | 平台审核 7:00–24:00 | 完本模式把计划排在 08:00/20:00 |

## 8. 本地验收清单（示例）

- 先用测试书跑一遍 `create-book --dry`，确认请求被正确捕获。
- 上传 1 章 → 存草稿 → `publish-draft` 提交 → 在章节管理核对状态与时间。
- 完本模式：`build-drafts` 后 `daily --dry`，确认只打印到点章节；再注册计划任务。
- 短篇：先发 1 篇测试稿，核对“已发布/审核中”，再跑 `cleanup-drafts`。
- 所有验证都用测试书，不要拿正式作品试错。

## 9. 安全边界

- 不保存账号密码；登录只依赖 `browser_profile` 登录态。
- `browser_profile/`、`logs/`、`config.json` 不进入 Git/云端压缩包。
- 删除操作只匹配“未命名草稿 + 0字”，不碰用户已命名草稿。
- 所有发布动作都走平台正常 UI/接口，不绕过审核。
