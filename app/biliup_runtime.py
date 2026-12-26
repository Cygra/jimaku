"""Run the pinned biliup CLI with a private home and no inherited app credentials."""

import asyncio
import json
import os
import re
import time
from pathlib import Path

from .bilibili import BiliError, Rejected
from .config import ROOT
from .progress import TransferRate

BINARY = ROOT / ".venv/bin/biliup"
TIMEOUT = 45
INSTALL = "请在项目目录运行 ./scripts/install-biliup.sh 安装 biliup 1.5.1。"
ERRORS = {
    "AUTH_REQUIRED": "请先扫码登录 B 站。",
    "AUTH_EXPIRED": "登录已失效，请重新扫码。",
    "RATE_LIMITED": "B 站请求过于频繁，请稍后再试。",
    "DUPLICATE_SUBMISSION": "biliup 检测到重复稿件，请在创作中心核对。",
    "NETWORK_ERROR": "无法连接 B 站，请检查网络。",
    "TIMEOUT": "连接 B 站超时，请稍后重试。",
}


class TransferError(BiliError):
    """Only a file transfer can be restarted on a different line."""


class TransferMeter:
    # biliup 1.5.1 writes indicatif's {bytes}/{total_bytes} to a terminal on stderr.
    # It counts outgoing buffers (including retries), not server acknowledgements.
    pattern = re.compile(rb"([0-9.]+) ([KMGT]?i?B)/[0-9.]+ [KMGT]?i?B")

    def __init__(self, size, update):
        self.size = size
        self.update = update
        self.tail = b""
        self.percent = 0
        self.sent = 0
        self.changed = time.monotonic()
        self.rate = TransferRate()

    def feed(self, data):
        data = self.tail + data
        self.tail = data[-64:]
        matches = self.pattern.findall(data)
        if matches:
            number, unit = matches[-1]
            try:
                sent = int(float(number) * 1024 ** b"BKMGT".index(unit[:1]))
            except (ValueError, OverflowError):
                return
            percent = min(99, sent * 100 // self.size)
            # A single percent of a multi-GiB movie can take minutes.
            now = time.monotonic()
            if sent > self.sent and (percent > self.percent or now - self.changed >= 1):
                self.sent = sent
                self.percent = percent
                self.changed = now
                sample = self.rate.sample(sent)
                self.update(
                    percent=percent,
                    sent=min(sent, self.size),
                    retransmitting=sent > self.size,
                    **({"transfer": sample} if sample else {}),
                )


class Runtime:
    def __init__(self, root: Path, binary: Path = BINARY):
        self.home = (root / "biliup").resolve()
        self.cookie = self.home / "cookies.json"
        self.binary = binary

    @property
    def installed(self):
        return self.binary.is_file() and os.access(self.binary, os.X_OK)

    def prepare(self):
        if not self.installed:
            raise BiliError(INSTALL)
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)

    async def _run(self, args, cookie, cwd, seconds, *, interactive=False, meter=None):
        self.prepare()
        # Avoid reading unrelated CLI accounts, .env files and writing a shared QR fallback.
        env = {
            "HOME": str(self.home),
            "BILIUP_CONFIG_DIR": str(self.home / "config"),
            "TMPDIR": str(cwd),
            "RUST_LOG": "off",
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        }
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "LANG"):
            if name in os.environ:
                env[name] = os.environ[name]
        null = asyncio.subprocess.DEVNULL
        master = slave = None
        loop = asyncio.get_running_loop()

        def drain():
            try:
                data = os.read(master, 65536)
            except BlockingIOError:
                return
            except OSError:
                data = b""
            if not data:
                loop.remove_reader(master)
            elif meter:
                meter.feed(data)

        try:
            if interactive or meter:
                master, slave = os.openpty()
                if meter:
                    env["TERM"] = "xterm-256color"
                    os.set_blocking(master, False)
                    loop.add_reader(master, drain)
            proc = await asyncio.create_subprocess_exec(
                str(self.binary),
                "-u",
                str(cookie),
                *args,
                cwd=cwd,
                env=env,
                stdin=slave if interactive else null,
                stdout=null if interactive else asyncio.subprocess.PIPE,
                stderr=slave if meter else null,
            )
            try:
                async with asyncio.timeout(seconds):
                    output, _ = await proc.communicate()
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            return proc.returncode, output
        except TimeoutError:
            if meter:
                raise TransferError("成片传输超时。") from None
            raise BiliError(
                "扫码已超时，请重新获取二维码。" if interactive else "biliup 执行超时。"
            ) from None
        except OSError:
            raise BiliError("无法运行 biliup，请检查本机安装和目录权限。") from None
        finally:
            if master is not None:
                if meter:
                    loop.remove_reader(master)
                os.close(master)
                os.close(slave)

    async def login(self, folder):
        cookie = folder / "cookies.json"
        code, _ = await self._run(
            ["auth", "login", "--method", "qrcode"], cookie, folder, 310, interactive=True
        )
        if code or not cookie.is_file():
            raise BiliError("扫码未完成或二维码已失效，请重新扫码。")
        return cookie

    async def command(self, *args, cookie=None, seconds=TIMEOUT, write=False, meter=None):
        # Default to the CLI's write gate. --read-only would also block a dry run.
        flags = ["--json"]
        if not write and args[:1] != ("--dry-run",):
            flags.append("--read-only")
        code, output = await self._run(
            [*flags, *map(str, args)], cookie or self.cookie, self.home, seconds, meter=meter
        )
        try:
            result = json.loads(output)
            if not isinstance(result, dict):
                raise ValueError
            if code or result.get("success") is not True:
                error = result.get("error")
                key = error.get("code") if isinstance(error, dict) else None
                if meter and key in ("NETWORK_ERROR", "TIMEOUT"):
                    raise TransferError(ERRORS[key])
                if args[:3] == ("--yes", "video", "delete") and key == "UPSTREAM_ERROR":
                    if "340022" in str(error.get("message")):
                        raise Rejected(
                            "B 站要求验证码（340022）。稿件未删除，请在创作中心完成验证和删除。"
                        )
                    raise Rejected("B 站拒绝了删除请求，请到创作中心核对稿件。")
                raise BiliError(
                    ERRORS.get(str(key), "biliup 操作失败，请检查登录、网络或稿件参数。")
                )
            # The season list is an array. All other supported commands return objects.
            expected = list if args[:2] == ("season", "list") else dict
            if not isinstance(result.get("data"), expected):
                raise ValueError
            return result["data"]
        except ValueError:
            raise BiliError("无法识别 biliup 的返回结果，请检查版本。") from None
