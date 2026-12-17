# Map-gen

输入一个想学的方向，自动生成一份可以直接照着学的 HTML 学习路线：知识点、参考书籍（含作者与版本）、B 站网课，全部可点击跳转。

勾选「已掌握」会自动记录学习进度并沉淀到「知识池」，下次生成路线时，已掌握的内容会被自动放进「前置知识」，不再重复安排。

## 功能

- **AI 生成路线**：交互模式会先追问有歧义的地方（比如「编程」想学哪个方向、每周能投入多久），确认后再生成
- **单文件 HTML**：无 CDN、无构建步骤，双击就能打开；自带深色模式、打印样式、目录导航和「只看必备」筛选
- **学习进度**：每个知识点一个勾选框，进度存在本地 SQLite（`data/mapgen.db`）
- **知识池**：勾选即入池，也可以用命令或图形界面增删；生成时会自动避开已掌握的知识
- **入口聚合页**：`map-gen index` 把多份路线合成一个导航页，支持弹窗勾选要收录的 HTML
- **一键安装**：installer 自动下载代码、装依赖、配置 PATH

## 环境要求

- Windows 10/11（`map-gen.bat` 和图形界面仅限 Windows；Mac/Linux 只能用 `python main.py ...`）
- Python 3.10 及以上
- 一个 OpenAI 兼容的模型接口与 API Key（默认 `https://api.deepseek.com/v1` + `deepseek-chat`）

## 快速开始

### 方式一：installer（推荐）

1. 从 [Releases](https://github.com/liangzixiaomiao/Map-gen/releases) 下载 `map-gen-installer.exe`
2. 双击，选安装目录（默认 `%LOCALAPPDATA%\Map-gen`），填 API Key
3. 安装完打开新终端，输入 `map-gen` 即可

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
| `map-gen` | 交互模式：输入主题 → 回答澄清问题 → 生成路线 |
| `map-gen "Python 后端开发"` | 快速模式：带主题直接生成（不追问） |
| `map-gen generate -t "Rust"` | 与快速模式等价的显式子命令写法 |
| `map-gen pool` | 查看知识池 |
| `map-gen pool -add "闭包" -rm "旧知识"` | 新增 / 删除知识池条目 |
| `map-gen pool -gui` | 图形界面管理知识池（搜索、重命名、删除） |
| `map-gen index a.html b.html` | 用若干路线页生成入口合集 |
| `map-gen index -gui` | 弹窗勾选要收录的 HTML |
| `map-gen serve` | 只启动本地服务（进度与知识池需要它写库） |
| `map-gen render -d x.json` | 把已有 JSON 渲染成 HTML |
| `map-gen validate -d x.json` | 校验一份路线 JSON 是否合法 |
| `map-gen prompt -t "Rust"` | 导出给模型的 prompt（调试用） |

子命令也支持单横线写法：`map-gen -pool`、`map-gen -index` 等价于 `map-gen pool`、`map-gen index`。

生成的 HTML 默认落在**当前目录**，`-o` 可指定其他路径。

### 生成相关参数

| 参数 | 说明 |
| --- | --- |
| `--audience` | 目标人群，如「零基础」「有其他语言基础」 |
| `--duration` | 可投入时间，如「每周 10 小时」 |
| `--notes` | 额外要求，如「只想学能落地的部分」 |
| `-o / --out` | 输出路径，默认当前目录 `<slug>.html` |
| `--api-key` | 本次使用的 Key，优先于 `.env` |
| `--base` | 本次使用的接口地址，如 `https://api.deepseek.com/v1` |
| `--no-open` | 生成后不自动打开浏览器 |
| `--no-serve` | 不启动本地服务，直接以 `file://` 打开 |

```bat
map-gen "Go 并发" --audience 有其他语言基础 --duration 每周 10 小时 --notes "偏实战" -o D:\notes\go.html
map-gen "Rust" --api-key sk-xxx --base https://api.deepseek.com/v1
```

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

## 配置

在项目根目录创建 `.env`（可复制 `.env.example`）：

```ini
LLM_API_KEY=
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

读取优先级：`--api-key/--base` > `.env` > 系统环境变量。`.env` 已被 `.gitignore` 忽略，不会进仓库。

## 数据存在哪

- `data/mapgen.db`：SQLite，存知识池和学习进度，已被 `.gitignore` 忽略
- `output/`、当前目录生成的 `*.html`：产物，同样不入库

页面通过本地服务（`http://127.0.0.1:8765`，端口被占用会自动换）读写进度。单独双击 HTML 时无法写磁盘，会退化成浏览器本地存储，页面上会有提示。

## 生成的页面怎么用

- **勾选「已掌握」**：卡片变绿，顶部完成进度和阶段计数同步更新；通过本地服务打开时会写入 `data/mapgen.db`，并自动加入知识池
- **左侧目录**：滚动时自动高亮当前阶段；窄屏下变成顶部标签
- **只看必备**：一键隐藏所有选修知识点
- **深色模式**：跟随系统自动切换，无需设置
- **打印 / 存 PDF**：自动隐藏侧边栏、勾选框和提示条
- 顶部出现黄色提示条，说明当前是 `file://` 打开，勾选只存在浏览器里，不会入池

## 目录结构

```
main.py                 CLI 入口（交互 / 快速 / generate / pool / index / serve / render / validate / prompt）
roadmap/
  schema.py             学习路线的数据结构（AI 填充的契约）
  agent.py              澄清 + 生成 + 校验失败自动修正
  llm.py                OpenAI 兼容客户端
  config.py             配置读取与 .env 写入
  render.py             JSON → 单文件 HTML
  store.py              SQLite：知识池与进度
  pool.py               知识池匹配与归类
  server.py             本地同步服务
  gui.py                tkinter 界面（知识池、HTML 选择）
  templates/            HTML 模板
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
- **端口被占用**：会自动换端口，终端里会打印实际地址
- **installer 下载 404**：仓库必须是 public，且默认分支是 `main`
- **知识池没生效**：匹配按名称去空格、忽略大小写，名称差异过大会被当成新知识
- **换电脑 / 备份进度**：复制 `data/mapgen.db` 即可
- **想清空进度**：删除 `data/mapgen.db`（会连带清空知识池）
- **查全部参数**：`map-gen -h`，子命令用 `map-gen pool -h`、`map-gen index -h` 等
