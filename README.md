# Map-gen

输入一个想学的方向，自动生成一份可以直接照着学的 HTML 学习路线：知识点、参考书籍（含作者与版本）、B 站网课，全部可点击跳转。

勾选「已掌握」会自动记录学习进度并沉淀到「知识池」，下次生成路线时，已掌握的内容会被自动放进「前置知识」，不再重复安排。

## 功能

- **AI 生成路线**：交互模式会先追问有歧义的地方（比如「编程」想学哪个方向、每周能投入多久），确认后再生成；接口 5xx / 429 / 超时会自动退避重试，输出被截断会直接提示怎么处理
- **我的路线**：图形界面里列出 `output/` 下已生成的路线，可以打开、转成其他格式或删除
- **计划表 / 时间表**：默认生成「计划表」——只按阶段排顺序、不写日期；选「时间表」后按各阶段建议投入排出具体起止日期（可用开始日期 / `--start` 指定，默认今天）
- **单文件 HTML**：无 CDN、无构建步骤，双击就能打开；自带深色模式、打印样式、目录导航、「只看必备」「只看未掌握」和全文搜索（可搜知识点、书名、课程）
- **阅读体验**：`j` / `k`（或上下键）在知识点间移动、`空格` 勾选、`/` 聚焦搜索、`Esc` 清空；会记住上次读到的位置，下次打开自动回去；配色可在「跟随系统 / 深色 / 浅色」间切换
- **手机浏览器开箱可用**：窄屏自动切换为移动版式——底部固定工具栏（目录 / 只看未掌握 / 搜索 / 回顶部）、上滑目录面板、44px 触控目标、单列摘要、刘海与底部安全区适配；专业名词改成点一下在底部浮层显示简介（触屏没有 hover）
- **可输出固定的移动版页面**：生成或渲染时加 `--mobile`（图形界面选「HTML 移动版」），得到一份默认就是手机版式的单文件页面——不依赖窗口宽度，桌面打开时居中显示，方便直接传到手机看
- **学习总览**：把所有路线的完成率、本周勾选次数和知识池规模汇总在一页，可导出 CSV
- **数学公式**：内容里出现 `$...$` / `$$...$$` 时自动内嵌 MathJax（SVG 输出，离线可用）；没有公式的页面不会额外增大
- **专业名词简介**：生成时会附带一份 `glossary`，页面自动给正文里的专业名词加虚线下划线，鼠标悬浮（或键盘聚焦）显示一句话解释；打印时自动隐藏
- **全局术语库**：每条路线的 `glossary` 会收进本地术语库（`data/mapgen.db`），渲染其他路线时，凡是正文里出现的旧术语都会自动带上同一份解释，不同路线的说法保持一致；可用 `map-gen glossary` 手动增删改
- **资源链接体检**：`map-gen check -d x.json` 并发探活书籍 / 课程链接，按「可用 / 未知 / 失效」分组，发现 404 或域名写错时退出码为 1，方便生成后批量核对
- **学习进度**：每个知识点一个勾选框，进度存在本地 SQLite（`data/mapgen.db`）
- **可复用的数据**：生成时除了页面，还会在同目录留一份同名 `.json`，之后可以用 `map-gen render -d` 重新出 HTML / Markdown / PDF
- **知识池**：勾选即入池，也可以用命令或图形界面增删；名称写法不同（`装饰器` / `Python 装饰器` / `装饰器（Decorator）` / `Decorators`）会认成同一个知识点，不会重复入池；生成时会自动避开已掌握的知识；支持导出为 JSON / Markdown，以及从 JSON 导入
- **入口聚合页**：`map-gen index` 把多份路线合成一个导航页，支持弹窗勾选要收录的 HTML
- **一键安装**：installer 自动下载代码、装依赖、配置 PATH
- **图形界面**：`map-gen gui` 打开桌面窗口，生成路线、我的路线、学习总览、知识池、入口索引、导出/校验都在一个界面里完成；生成前可选「计划表 / 时间表」，生成过程会实时打印进度与等待秒数，也可以随时「取消」，生成完还能「再生成一版」

## 环境要求

- Windows 10/11（`map-gen.bat`、图形界面仅限 Windows；Mac/Linux 只能用 `python main.py ...`）
- Python 3.10 及以上
- 图形界面依赖 WebView2 运行时（Windows 11 自带；Windows 10 一般随 Edge 已装，缺失时从微软官网装 Evergreen Runtime）
- 一个 OpenAI 兼容的模型接口与 API Key（默认 `https://api.deepseek.com/v1` + `deepseek-chat`）

## 快速开始

### 方式一：installer（推荐）

1. 从 [Releases](https://github.com/liangzixiaomiao/Map-gen/releases) 下载 `map-gen-installer.exe`
2. 双击，选安装目录（默认 `%LOCALAPPDATA%\Map-gen`），填 API Key
3. 安装完打开新终端，输入 `map-gen`（或直接双击安装目录里的 `map-gen.bat`）打开图形界面；想用命令行交互就输入 `map-gen cli`

installer 会：检测并（可选）自动安装 Python → 下载仓库代码 → 安装依赖 → 写入 `.env` → 把安装目录加入用户 PATH →（可选）建桌面快捷方式。

### 方式二：源码运行

```bat
git clone https://github.com/liangzixiaomiao/Map-gen.git
cd Map-gen
python -m pip install -r requirements.txt
map-gen
```

首次运行若没有 API Key，程序会提示输入，并自动写入项目根目录的 `.env`。

## 命令

| 命令 | 说明 |
| --- | --- |
| `map-gen` / 双击 `map-gen.bat` | 打开图形界面：生成、知识池、索引、导出/校验、设置 |
| `map-gen gui` | 同上，显式写法 |
| `map-gen cli` | 命令行交互模式：输入主题 → 回答澄清问题 → 生成路线 |
| `map-gen "Python 后端开发"` | 快速模式：带主题直接生成（不追问） |
| `map-gen "Python 后端开发" --timeline` | 生成含具体日期的时间表（`--start` 指定开始日） |
| `map-gen generate -t "Rust"` | 与快速模式等价的显式子命令写法 |
| `map-gen schedule -d x.json --start 2027-01-04` | 给已有 JSON 补时间表，并渲染出页面 |
| `map-gen pool` | 查看知识池 |
| `map-gen pool -add "闭包" -rm "旧知识"` | 新增 / 删除知识池条目 |
| `map-gen pool --dedupe` | 合并「其实是一个知识点」的重复条目，学习进度一并迁移 |
| `map-gen pool -gui` | 图形界面管理知识池（搜索、重命名、删除、去重、导入导出） |
| `map-gen glossary` | 查看全局术语库 |
| `map-gen glossary -add "ORM=对象关系映射"` | 手动写入 / 修改一条术语 |
| `map-gen glossary -s 注意力` | 按术语或解释搜索 |
| `map-gen check -d x.json` | 检查路线里的书籍 / 课程链接是否还能打开 |
| `map-gen index a.html b.html` | 用若干路线页生成入口合集 |
| `map-gen index -gui` | 弹窗勾选要收录的 HTML |
| `map-gen serve` | 只启动本地服务（进度与知识池需要它写库） |
| `map-gen render -d x.json` | 把已有 JSON 渲染成 HTML |
| `map-gen render -d x.json --mk` | 渲染成 Markdown |
| `map-gen render -d x.json --mobile` | 渲染成固定移动版式（手机打开更顺手） |
| `map-gen render -d x.json --pdf` | 渲染成 PDF |
| `map-gen validate -d x.json` | 校验一份路线 JSON 是否合法 |
| `map-gen prompt -t "Rust"` | 导出给模型的 prompt（调试用） |

子命令也支持单横线写法：`map-gen -pool`、`map-gen -index` 等价于 `map-gen pool`、`map-gen index`。

命令行生成的 HTML 默认落在**当前目录**，`-o` 可指定其他路径；图形界面默认落在项目的 `output/`。不管哪种方式，同目录都会同时生成一份同名 `.json` 数据文件。

### 生成相关参数

| 参数 | 说明 |
| --- | --- |
| `--audience` | 目标人群，如「零基础」「有其他语言基础」 |
| `--duration` | 可投入时间，如「每周 10 小时」 |
| `--notes` | 额外要求，如「只想学能落地的部分」 |
| `--mk` | 渲染为 Markdown，默认输出 `<slug>.md` |
| `--pdf` | 渲染为 PDF，默认输出 `<slug>.pdf`；调用本机 Edge / Chrome 无头打印，不额外装依赖 |
| `-o / --out` | 输出路径，默认当前目录 `<slug>.html`（`--mk` 为 `.md`，`--pdf` 为 `.pdf`） |
| `--api-key` | 本次使用的 Key，优先于 `.env` |
| `--base` | 本次使用的接口地址，如 `https://api.deepseek.com/v1` |
| `--no-open` | 生成后不自动打开浏览器 |
| `--no-serve` | 不启动本地服务，直接以 `file://` 打开 |
| `--timeline` | 按时间表生成：各阶段排到具体日期（默认只排顺序） |
| `--start` | 时间表开始日期，`YYYY-MM-DD`，默认今天 |
| `--weekly-hours` | 时间表里显示的每周投入，如 `"10 小时"`（省略则用路线里的建议周期） |
| `--mobile` | 输出固定移动版式：不随窗口宽度变化，桌面打开也居中显示手机布局；仅对 HTML 生效 |

```bat
map-gen "Go 并发" --audience 有其他语言基础 --duration 每周 10 小时 --notes "偏实战" -o D:\notes\go.html
map-gen "Rust" --mk
map-gen "Rust" --pdf -o D:\notes\rust.pdf
map-gen "Rust" --api-key sk-xxx --base https://api.deepseek.com/v1
map-gen "Rust" --timeline --start 2027-01-04 --weekly-hours "10 小时"
map-gen schedule -d output\rust.json --start 2027-01-04 --mk
```

`--mk` 与 `--pdf` 互斥；Markdown 生成后不会自动打开。

### index 参数

| 参数 | 说明 |
| --- | --- |
| `-o / --out` | 输出路径，默认当前目录 `index.html` |
| `--title` | 入口页标题，默认「学习路线合集」 |
| `-gui` | 弹窗浏览目录、勾选要收录的 HTML |
| `--no-open` | 生成后不打开 |
| `--no-serve` | 不用本地服务打开 |

### serve 参数

| 参数 | 说明 |
| --- | --- |
| `--port` | 指定端口，默认 `8765`；被占用时自动换一个 |
| 位置参数 | 启动后顺便打开的页面，如 `map-gen serve out\go.html` |

### schedule 参数

| 参数 | 说明 |
| --- | --- |
| `-d / --data` | 必填，已有的路线 JSON |
| `--start` | 开始日期 `YYYY-MM-DD`，默认今天 |
| `--weekly-hours` | 每周投入，写进时间表的说明里 |
| `-o / --out` | 排期后的 JSON 路径，默认 `<原名>.timeline.json` |
| `--no-render` | 只写 JSON，不生成页面 |
| `--pdf` / `--mk` | 顺手渲染成 PDF / Markdown |
| `--open` | 生成后用浏览器打开 HTML |

### glossary 参数

| 参数 | 说明 |
| --- | --- |
| `-add "术语=解释"` | 写入或修改一条术语，可重复 |
| `-rm 术语` | 删除一条术语，可重复 |
| `-s / --search 关键词` | 按术语或解释搜索 |
| 不传参数 | 列出全部术语（含来源路线） |

### check 参数

| 参数 | 说明 |
| --- | --- |
| `-d / --data` | 必填，要检查的路线 JSON |
| `--timeout` | 单个链接超时秒数，默认 `8` |
| `--workers` | 并发数，默认 `8` |

只做探活、不改文件。返回 403 / 429 这类「站点拒绝自动访问」和网络超时都归到「未知」，需要自己点一次确认；404、410、域名解析失败算「失效」，此时命令退出码为 1。

## 配置

在项目根目录创建 `.env`（可复制 `.env.example`）：

```ini
LLM_API_KEY=
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
LLM_MAX_TOKENS=8192
```

读取优先级：`--api-key/--base` > `.env` > 系统环境变量。`.env` 已被 `.gitignore` 忽略，不会进仓库。

`LLM_MAX_TOKENS` 是单次回复的上限，默认 8192。路线内容特别多时如果提示「输出被截断」，调大它或把主题拆小。

图形界面的「设置」页除了保存 API Key，也能直接改接口地址和模型名（写入同一个 `.env`）。

## 数据存在哪

- `data/mapgen.db`：SQLite，存知识池、学习进度和全局术语库，已被 `.gitignore` 忽略
- `output/`：图形界面的默认输出目录，同样不入库；命令行默认写在当前目录
- `<slug>.json`：与页面同名的数据文件，改完 JSON 可以用 `map-gen render` 重新出页面

页面通过本地服务（`http://127.0.0.1:8765`，端口被占用会自动换）读写进度。单独双击 HTML 时无法写磁盘，会退化成浏览器本地存储，页面上会有提示。本地服务只托管页面本身：`.env`、`.git`、`data`、`__pycache__`、`build`、`dist` 以及所有点开头的路径一律返回 403。

## 生成的页面怎么用

- **勾选「已掌握」**：卡片变绿，顶部完成进度和阶段计数同步更新；通过本地服务打开时会写入 `data/mapgen.db`，并自动加入知识池
- **左侧目录**：滚动时自动高亮当前阶段；窄屏下变成顶部标签
- **计划表 / 时间表**：生成页的「计划形式」默认是计划表（只有阶段顺序）；切到时间表后填开始日期，页面会多出「时间表」章节和每个阶段的起止日期
- **只看必备 / 只看未掌握**：分别隐藏选修知识点和已勾选的知识点，两者可以叠加
- **搜索**：左侧搜索框按知识点名称、描述、练习、书名、课程名过滤，并显示「显示 x / y 个知识点」
- **名词悬浮提示**：正文里出现 `glossary` 中的专业名词时，会以虚线下划线标出，悬浮或键盘聚焦显示一句话简介；除了本条路线自带的术语，还会自动带上全局术语库里出现在正文里的旧术语
- **键盘操作**：`j` / `k` 或 `↑` / `↓` 在知识点卡片间移动（当前卡片有高亮边框），`空格` 勾选当前卡片，`/` 聚焦搜索框，`Esc` 清空搜索并取消高亮；正在输入框里打字时这些快捷键不生效
- **记住位置**：滚动停下 0.5 秒后记录位置，下次打开同一页面自动回到原处（带 `#锚点` 打开时以锚点为准，30 天前的记录会失效）
- **配色**：默认跟随系统，点侧边栏的「配色」按钮可在「跟随系统 → 深色 → 浅色」之间循环，选择记在浏览器里
- **手机上怎么看**：把 HTML 传到手机（微信文件、iCloud、网盘）后用 Safari / Chrome 打开即可，布局会自动切成移动版式；底部工具栏可开目录、切「只看未掌握」、聚焦搜索、回顶部。如果手机开了「桌面版网站」或想固定成手机版式，生成时加 `--mobile`（或图形界面选「HTML 移动版」），得到的页面在任何宽度下都是移动版式。注意手机打不开电脑的 `127.0.0.1`，勾选只存在手机浏览器里，不同步到电脑的 `data/mapgen.db`
- **打印 / 存 PDF**：自动隐藏侧边栏、勾选框和提示条，且打印时不受当前筛选影响（始终输出完整内容）
- **数学公式**：内容里的 LaTeX（`$...$`、`$$...$$`）由内嵌 MathJax 排版，打印成 PDF 时同样生效
- 顶部出现黄色提示条，说明当前是 `file://` 打开，勾选只存在浏览器里，不会入池

## 目录结构

```
main.py                 CLI 入口（交互 / 快速 / generate / pool / glossary / check / index / serve / render / validate / prompt）
roadmap/
  schema.py             学习路线的数据结构（AI 填充的契约）
  agent.py              澄清 + 生成 + 校验失败自动修正
  llm.py                OpenAI 兼容客户端
  config.py             配置读取与 .env 写入
  render.py             JSON → 单文件 HTML / Markdown / PDF
  schedule.py           计划表 → 时间表（按阶段建议投入排具体日期）
  store.py              SQLite：知识池、进度与全局术语库
  pool.py               知识池匹配与归类
  glossary.py           术语库收录与跨路线合并
  linkcheck.py          书籍 / 课程链接探活
  server.py             本地同步服务
  gui.py                tkinter 界面（知识池、HTML 选择）
  gui_app.py            pywebview 桌面界面：前端调用与本地能力
  webui/                桌面界面的 HTML / CSS / JS
  templates/            页面模板（HTML / Markdown / 入口页）
  vendor/               MathJax，仅在页面含公式时内嵌
prompts/                给模型的 system / user prompt
examples/               示例路线 JSON
installer/              installer 源码与打包脚本
map-gen.bat             唯一命令入口（内部按子命令分发）
```

## 常见问题

- **双击 exe 提示「Windows 已保护你的电脑」**：installer 没有代码签名，点「更多信息 → 仍要运行」即可
- **找不到 python**：装 Python 3.10+ 并勾选「Add to PATH」
- **生成失败（401 / 403 / 余额不足）**：终端会打印接口返回的原始错误，先核对 `LLM_API_KEY`、`LLM_BASE_URL` 和账户余额
- **模型输出格式不对**：程序会自动带着错误信息让模型重试，最多 2 轮，仍然失败才报错退出
- **提示「模型输出被截断」**：说明这次内容超过了 `LLM_MAX_TOKENS`，把主题拆小、在「额外要求」里限制阶段数，或调大 `.env` 里的 `LLM_MAX_TOKENS`
- **接口偶发 5xx / 429 / 连接失败**：会自动退避重试 2 次（间隔 1 秒、2 秒），终端或运行日志里会提示；仍失败才中止，401 / 403 这类配置错误不会重试
- **端口被占用**：会自动换端口，终端里会打印实际地址
- **PDF 生成失败**：`--pdf` 依赖本机 Edge 或 Chrome 做无头打印，两个都没装时会报错；可改用 `--mk`，或先在浏览器里打开 HTML 再打印为 PDF
- **公式没排版**：只识别 `$...$`、`$$...$$`、`\(...\)`、`\[...\]` 四种写法；用 Unicode 拼出来的公式本来就是普通文字，重新生成时会按 system prompt 要求改用 LaTeX
- **图形界面打不开 / 白屏**：先确认装了 WebView2 运行时；Windows 10 可从微软官网下载 Evergreen Runtime，Windows 11 自带。仍失败时用 `python main.py gui` 看终端里的具体报错
- **图形界面控制台刷 COM 报错**：较新的 Python 上 pywebview 会打印一批 `window.native` 相关提示，不影响窗口使用；介意的话用 Python 3.12 运行即可
- **installer 下载 404**：仓库必须是 public，且默认分支是 `main`
- **知识池没生效 / 重复入池**：判定同一个知识点时会归一化大小写、空白、标点，去掉「（Decorator）」这类英文补充，容忍英文复数，并把「Python 装饰器」「Go 并发」这类「限定语 + 术语」写法算作同一项；但「函数」不会并进「函数式编程」，「Python 与 Go」也不会并进「Python」。历史上已经重复的条目，用界面上的「去重」按钮或 `map-gen pool --dedupe` 合并
- **取消勾选后知识池里还有**：取消只会移除由这条路线自己带进池的记录，手动添加或在别的路线里勾选的会保留
- **点了取消还要等一下**：取消会在当前这次模型请求返回后生效，日志里会显示「已取消本次生成」
- **时间表日期不合适**：日期是按各阶段「建议投入」累加算的（区间取上限），换开始日用 `--start` 或界面上重新选日期；只是想回到不排日期的计划表，直接用原 JSON 渲染即可
- **`map-gen check` 报「未知」**：多半是站点拒绝自动访问（B 站、豆瓣这类会看 UA / 频率）或本机网络不通，自己点一次确认即可；只有「失效」才需要改 JSON
- **换电脑 / 备份进度**：复制 `data/mapgen.db` 即可
- **想清空进度**：删除 `data/mapgen.db`（会连带清空知识池）
- **查全部参数**：`map-gen -h`，子命令用 `map-gen pool -h`、`map-gen index -h` 等
