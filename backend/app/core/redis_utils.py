"""Redis 连接前的轻量探活（启动期降级用）。

redis-py 8.x 的默认重试策略会在连接超时/拒绝时内部重试（指数退避）。
本机实测：127.0.0.1:6379 不可达时单次 ``Redis.ping()`` 耗时 25.63s，
``localhost:6379`` 由于解析出 IPv4/IPv6 两个地址耗时 47.44s。
启动期 session / tenant / checkpointer 三个模块级单例各 ping 一次，
合计约 144s，这就是后端「启动要 2-3 分钟」的主因。

这里在构造 redis 客户端之前做一次带短 TTL 缓存的 TCP 探活：
- 不可达 → 直接降级（内存会话 / InMemorySaver），完全不进 redis-py 的重试路径；
- 可达 → 照常构造客户端并 ping，运行时重试策略不变；
- 探测结果在 TTL 内共享，多个单例不会重复探测。
"""

import logging
import socket
import time

logger = logging.getLogger(__name__)

# 探测结果缓存 TTL：够覆盖启动期多个单例的初始化窗口
_PROBE_TTL_SEC = 5.0
_PROBE_CACHE: dict[tuple[str, int], tuple[bool, float]] = {}


def is_redis_reachable(host: str, port: int, *, timeout: float = 1.0) -> bool:
    """快速判断 Redis 端口是否可建立 TCP 连接（结果缓存 _PROBE_TTL_SEC 秒）。"""
    key = (host, port)
    now = time.monotonic()
    cached = _PROBE_CACHE.get(key)
    if cached is not None and now - cached[1] < _PROBE_TTL_SEC:
        return cached[0]

    try:
        with socket.create_connection((host, port), timeout=timeout):
            reachable = True
    except OSError:
        reachable = False

    _PROBE_CACHE[key] = (reachable, now)
    logger.debug(
        "Redis TCP 探活 %s:%s -> %s (timeout=%.1fs)",
        host,
        port,
        "reachable" if reachable else "unreachable",
        timeout,
    )
    return reachable


def clear_probe_cache() -> None:
    """清空探活缓存（测试或 Redis 恢复后强制重探）。"""
    _PROBE_CACHE.clear()
