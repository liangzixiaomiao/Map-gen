"""installer 的固定配置：仓库地址、Python 安装包、镜像。"""

APP_NAME = "Map-gen"

# 仓库 push 后 installer 会从这里拼出下载地址：codeload.github.com/<owner>/<repo>/zip/refs/heads/main
GITHUB_OWNER = "liangzixiaomiao"
GITHUB_REPO = "Map-gen"
BRANCH = "main"

# 环境变量覆盖下载地址（私下分发或测试时用，指向任意 zip 均可，支持 file://）
ARCHIVE_URL_ENV = "MAPGEN_REPO_ARCHIVE"

PYTHON_INSTALLER_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
PYPI_MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
