"""读取模型配置：命令行参数 > 项目根目录的 .env > 环境变量。"""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_MAX_TOKENS = 8192

MISSING_KEY_HINT = """未配置 API Key，任选一种方式：
  1) 在项目根目录创建 .env 文件（可复制 .env.example），写入 LLM_API_KEY=你的密钥
  2) 设置环境变量 LLM_API_KEY
  3) 启动时追加参数 --api-key 你的密钥"""


class ConfigError(Exception):
    """配置缺失或不可用。"""


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    model: str
    max_tokens: int = DEFAULT_MAX_TOKENS


def parse_env_file(path: Path) -> dict[str, str]:
    """极简 .env 解析：支持注释、空行、引号，不处理变量展开。"""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def load_settings(
    api_key_override: str | None = None,
    base_url_override: str | None = None,
) -> Settings:
    env_file = parse_env_file(ENV_FILE)

    def pick(name: str, default: str = "") -> str:
        return (env_file.get(name) or os.environ.get(name) or default).strip()

    api_key = (api_key_override or "").strip() or pick("LLM_API_KEY")
    if not api_key:
        raise ConfigError(MISSING_KEY_HINT)

    base_url = (base_url_override or "").strip() or pick("LLM_BASE_URL", DEFAULT_BASE_URL)
    if not base_url.startswith(("http://", "https://")):
        raise ConfigError(f"接口地址必须以 http:// 或 https:// 开头：{base_url}")

    raw_tokens = pick("LLM_MAX_TOKENS", str(DEFAULT_MAX_TOKENS))
    try:
        max_tokens = int(raw_tokens)
    except ValueError:
        raise ConfigError(f"LLM_MAX_TOKENS 必须是正整数：{raw_tokens}")
    if max_tokens <= 0:
        raise ConfigError(f"LLM_MAX_TOKENS 必须大于 0：{raw_tokens}")

    return Settings(
        api_key=api_key,
        base_url=base_url.rstrip("/"),
        model=pick("LLM_MODEL", DEFAULT_MODEL),
        max_tokens=max_tokens,
    )


def _update_env(updates: dict[str, str], env_path: Path | None = None) -> Path:
    """把若干键写进 .env，保留文件里其他配置与注释。"""
    path = Path(env_path) if env_path else ENV_FILE
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for key, value in updates.items():
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("#") or "=" not in stripped:
                continue
            if stripped.split("=", 1)[0].strip() == key:
                lines[index] = f"{key}={value}"
                break
        else:
            lines.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return path


def save_api_key(api_key: str, env_path: Path | None = None) -> Path:
    """把 Key 写进 .env 的 LLM_API_KEY，保留文件里其他配置。"""
    return _update_env({"LLM_API_KEY": api_key.strip()}, env_path)


def save_settings(base_url: str, model: str, env_path: Path | None = None) -> Path:
    """把接口地址与模型名写进 .env；传空字符串的项保持不变。"""
    updates: dict[str, str] = {}
    if base_url.strip():
        updates["LLM_BASE_URL"] = base_url.strip().rstrip("/")
    if model.strip():
        updates["LLM_MODEL"] = model.strip()
    if not updates:
        return Path(env_path) if env_path else ENV_FILE
    return _update_env(updates, env_path)
