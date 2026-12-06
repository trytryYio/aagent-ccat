#!/usr/bin/env python
"""扫描暂存区（git diff --cached）里的疑似密钥，命中即阻断提交。

设计目标：
- 只扫「本次要提交的改动」，不扫工作区，避免噪音；
- 占位符（your_key / xxx / <...> / sk-your-... / 空值）不算命中；
- 命中时打印文件:行号 + 打码后的片段，退出码 1。

安装：git config core.hooksPath .githooks
手动跑：python scripts/check_secrets.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Iterable, List, Tuple

# (名称, 正则)
PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("DashScope/DeepSeek key", re.compile(r"\bsk-[0-9a-fA-F]{24,}\b")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9\-_]{20,}\b")),
    ("OpenAI-style key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Aliyun AK", re.compile(r"\bLTAI[0-9A-Za-z]{10,}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{30,}\b")),
    ("GitHub fine-grained PAT", re.compile(r"\bgithub_pat_[0-9A-Za-z_]{40,}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
]

# 「KEY=真实值」形式：只在等号后确实是长随机串时才报
ASSIGN_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|access[_-]?key(?:[_-]?id)?|secret[_-]?key|"
    r"access[_-]?key[_-]?secret|auth[_-]?token|token|password|passwd)\b"
    r"\s*[:=]\s*['\"]?([A-Za-z0-9_\-./+=]{16,})['\"]?"
)

PLACEHOLDER_HINTS = (
    "your_", "your-", "xxx", "${", "<", "placeholder", "example", "changeme",
    "dummy", "sample", "todo", "secret_key", "api_key", "test", "fake",
    "sk-your", "sk-deepseek-", "sk-xxx",
)


def is_placeholder(value: str) -> bool:
    low = value.lower()
    if not value or value in {"null", "none", "true", "false"}:
        return True
    return any(h in low for h in PLACEHOLDER_HINTS)


def mask(value: str) -> str:
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "*" * (len(value) - 8) + value[-4:]


def staged_diff() -> str:
    try:
        out = subprocess.run(
            ["git", "diff", "--cached", "--unified=0", "--no-color"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return out.stdout or ""
    except Exception as exc:  # pragma: no cover
        print(f"[check-secrets] 无法读取暂存区: {exc}", file=sys.stderr)
        return ""


def iter_added_lines(diff: str) -> Iterable[Tuple[str, int, str]]:
    """从 diff 中筛出新增行，返回 (文件, 行号, 内容)。"""
    file = ""
    new_line = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ b/"):
            file = raw[6:]
            continue
        if raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            new_line = int(m.group(1)) if m else 0
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            yield file, new_line, raw[1:]
            new_line += 1
        elif not raw.startswith("-"):
            new_line += 1


def scan(diff: str) -> int:
    hits = 0
    for file, line_no, content in iter_added_lines(diff):
        for name, pat in PATTERNS:
            for m in pat.finditer(content):
                print(f"[check-secrets] {name} 命中 {file}:{line_no} -> {mask(m.group(0))}")
                hits += 1
        for m in ASSIGN_RE.finditer(content):
            value = m.group(1)
            if not is_placeholder(value):
                print(f"[check-secrets] 疑似密钥赋值 命中 {file}:{line_no} -> {mask(value)}")
                hits += 1
    return hits


def main() -> int:
    diff = staged_diff()
    if not diff:
        return 0
    hits = scan(diff)
    if hits:
        print(
            "\n[check-secrets] 提交已阻断：暂存区疑似包含真实密钥。\n"
            "  - 把密钥从代码/文档里删掉，改用环境变量（backend/.env，本地已 gitignore）\n"
            "  - 确认是误报？用 `git commit --no-verify` 跳过（不建议）\n"
            "  - 已经提交过密钥：立刻去控制台轮换该 key，再清理 git 历史",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
