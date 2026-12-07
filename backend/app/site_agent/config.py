"""AI 连接只从后端环境变量读取；绝不发送到浏览器。"""

from dataclasses import dataclass, field
import os
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class AIProvider:
    base_url: str
    model: str
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class SiteSettings:
    provider: AIProvider | None = field(default=None, repr=False)
    data_dir: Path = field(default_factory=lambda: Path("data/site-agent"))
    max_steps: int = 24

    @classmethod
    def from_env(cls):
        # 不把配置原值或底层异常写进错误信息，避免密钥泄露。
        try:
            base_url = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
            key = os.getenv("AI_API_KEY", "").strip()
            model = os.getenv("AI_MODEL", "").strip()
            provider = None
            if base_url and key and model:
                parsed = urlsplit(base_url)
                if (parsed.scheme not in ("https", "http") or not parsed.hostname
                        or parsed.username or parsed.password or parsed.query or parsed.fragment):
                    raise ValueError()
                provider = AIProvider(base_url, model, key)
            max_steps = int(os.getenv("SITE_AGENT_MAX_STEPS", "24"))
            if not 1 <= max_steps <= 60:
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise ValueError("AI 配置无效：检查 AI_BASE_URL 和 SITE_AGENT_MAX_STEPS。") from None
        return cls(provider, Path(os.getenv("SITE_AGENT_DATA_DIR", "data/site-agent")), max_steps)

    def public(self):
        return {
            "configured": self.provider is not None,
            "model": self.provider.model if self.provider else None,
            "message": "AI 已配置" if self.provider else "请在后端环境配置 AI_BASE_URL、AI_API_KEY 和 AI_MODEL。",
        }
