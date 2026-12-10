"""同步入口使用的事件循环工厂与异步运行辅助。"""

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any


def create_event_loop() -> asyncio.AbstractEventLoop:
    """Windows 使用兼容 Psycopg 的 SelectorEventLoop，其他平台使用默认循环。"""
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()


def run_async[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """在兼容事件循环中运行协程。"""
    return asyncio.run(coroutine, loop_factory=create_event_loop)
