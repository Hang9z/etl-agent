"""多模型 Provider 管理器与结构化 JSON 响应解析工具。"""

import json
import os
import re
from typing import Any

from langchain_openai import ChatOpenAI

from app.shared.config.app_config import LMConfigCfg, ModelCfg

_PLACEHOLDER_KEYS = {"", "sk-placeholder"}


def extract_json_object(raw_text: Any) -> dict[str, Any]:
    """从大模型输出中安全提取最外层 JSON 对象（兼容 markdown 代码块）。"""
    if isinstance(raw_text, dict):
        return raw_text
    if isinstance(raw_text, list):
        # 兼容部分模型返回的 content block 列表
        parts: list[str] = []
        for item in raw_text:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        text = "\n".join(parts)
    else:
        text = str(raw_text or "").strip()

    if not text:
        raise ValueError("模型返回为空，无法解析 JSON 对象")

    # 1. 优先尝试直接解析
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. 提取 ```json ... ``` 或 ``` ... ``` 代码块
    fence_match = re.search(
        r"```(?:json)?\s*\r?\n(.*?)\r?\n?```", text, flags=re.DOTALL | re.IGNORECASE
    )
    if fence_match:
        candidate = fence_match.group(1).strip()
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed

    # 3. 回退到最外层花括号切片扫描
    start = text.find("{")
    if start == -1:
        raise ValueError(f"模型返回中未找到 JSON 对象: {text[:200]}")

    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = text[start : idx + 1]
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
                break

    raise ValueError(f"无法将模型输出解析为有效 JSON 对象: {text[:200]}")


class LMProviderManager:
    """多模型 Provider 适配管理器（支持 deepseek-toolkit 与测试替身注入）。"""

    def __init__(self, lm_cfg: LMConfigCfg, *, override_llm: Any = None) -> None:
        self._lm_cfg = lm_cfg
        self._override_llm = override_llm
        self._cache: dict[str, Any] = {}

    def get_model_config(self, model_name: str | None = None) -> ModelCfg:
        target = model_name or self._lm_cfg.use
        if target not in self._lm_cfg.models:
            raise ValueError(f"未在 lm_config.models 中找到模型配置: {target}")
        return self._lm_cfg.models[target]

    def get_chat_model(self, model_name: str | None = None) -> Any:
        """获取 LangChain ChatModel 实例；测试注入 override_llm 时直接返回。"""
        if self._override_llm is not None:
            return self._override_llm

        target = model_name or self._lm_cfg.use
        if target in self._cache:
            return self._cache[target]

        cfg = self.get_model_config(target)
        raw_key = cfg.api_key.get_secret_value().strip()
        explicit_key = None if raw_key in _PLACEHOLDER_KEYS else raw_key
        temperature = float(cfg.params.get("temperature", 0.1))

        if cfg.model_provider == "deepseek":
            # 清理可能残留的占位符环境变量，避免覆盖 ~/.deepseek.env
            for env_name in ("DEEPSEEK_API_KEY", "LLM_API_KEY"):
                if os.environ.get(env_name, "").strip() in _PLACEHOLDER_KEYS:
                    os.environ.pop(env_name, None)

            extra_params = {k: v for k, v in cfg.params.items() if k != "temperature"}
            try:
                from deepseek_toolkit import create_deepseek_llm

                llm = create_deepseek_llm(
                    model=cfg.model,
                    base_url=cfg.base_url,
                    api_key=explicit_key,
                    enable_thinking=False,
                    temperature=temperature,
                    **extra_params,
                )
            except ImportError:
                llm = ChatOpenAI(
                    model=cfg.model,
                    base_url=cfg.base_url,
                    api_key=explicit_key or os.getenv("DEEPSEEK_API_KEY", ""),
                    temperature=temperature,
                    **extra_params,
                )
        elif cfg.model_provider == "openai":
            extra_params = {k: v for k, v in cfg.params.items() if k != "temperature"}
            llm = ChatOpenAI(
                model=cfg.model,
                base_url=cfg.base_url,
                api_key=explicit_key or os.getenv("OPENAI_API_KEY", ""),
                temperature=temperature,
                **extra_params,
            )
        else:
            raise ValueError(f"不支持的模型提供方: {cfg.model_provider}")

        self._cache[target] = llm
        return llm
