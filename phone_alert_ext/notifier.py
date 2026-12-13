# -*- coding: utf-8 -*-
"""电话告警通知：监测到跌倒后拨打紧急联系人手机（Stepone AI 外呼）。

与邮件通知保持同样的调用方式：一次告警拨一次，冷却期内不重复拨打。
API Key 只从环境变量读取，不写入任何配置文件。
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

try:  # 复用主项目的日志器；脱离该项目时静默降级
    from modules.logger import Logger
except ImportError:  # pragma: no cover
    class Logger:  # type: ignore[no-redef]
        @staticmethod
        def instance():
            return None

DEFAULT_API_BASE = "https://open-skill-api.steponeai.com"
INITIATE_PATH = "/api/v1/callinfo/initiate_call"
QUERY_PATH = "/api/v1/callinfo/search_callinfo"
MOBILE_RE = re.compile(r"^1[3-9]\d{9}$")
TERMINAL_STATUSES = {
    "completed", "complete", "ended", "hung_up", "hangup",
    "failed", "cancelled", "canceled", "no_answer", "busy",
    "declined", "rejected", "timeout", "voicemail",
}


def _log(fn):
    logger = Logger.instance()
    if logger:
        fn(logger)


class PhoneNotifier:
    def __init__(self, numbers=None, cooldown_seconds=180, timeout=12):
        """numbers: 手机号列表；cooldown_seconds: 同一告警的最小拨打间隔。"""
        self.numbers = self.valid_numbers(numbers)
        self.cooldown_seconds = int(cooldown_seconds)
        self.timeout = timeout
        self._lock = threading.Lock()
        self._last_call = 0.0

    @property
    def api_key(self):
        return os.environ.get("STEPONEAI_API_KEY", "").strip()

    @property
    def api_base(self):
        return (os.environ.get("STEPONEAI_API_BASE", "").strip() or DEFAULT_API_BASE).rstrip("/")

    @staticmethod
    def normalize(number):
        text = "".join(ch for ch in str(number or "") if ch.isdigit() or ch == "+")
        if text.startswith("+86"):
            text = text[3:]
        elif len(text) == 13 and text.startswith("86"):
            text = text[2:]
        return text

    @classmethod
    def valid_numbers(cls, numbers):
        result = []
        for item in numbers or []:
            number = cls.normalize(item)
            if MOBILE_RE.fullmatch(number) and number not in result:
                result.append(number)
        return result

    def available(self):
        if not self.api_key:
            return False, "STEPONEAI_API_KEY 未配置"
        if not self.numbers:
            return False, "未配置有效的手机号"
        return True, ""

    def reset_cooldown(self):
        with self._lock:
            self._last_call = 0.0

    def call_alert(self, reason="检测到老人跌倒，请立即查看。", force=False):
        """拨打全部有效号码，返回 (成功数, 总数, 说明列表)。"""
        ok, why = self.available()
        if not ok:
            _log(lambda log: log.error(f"Phone alert unavailable: {why}"))
            return 0, 0, [why]

        with self._lock:
            now = time.time()
            if not force and now - self._last_call < self.cooldown_seconds:
                left = int(self.cooldown_seconds - (now - self._last_call))
                _log(lambda log: log.warn(f"Phone alert cooling down, retry in {left}s."))
                return 0, 0, [f"cooldown {left}s"]
            self._last_call = now

        success = 0
        notes = []
        for number in list(self.numbers):
            try:
                call_id = self._post_call(number, reason)
                success += 1
                notes.append(f"{number} ok call_id={call_id or 'n/a'}")
                _log(lambda log, n=number, c=call_id: log.success(
                    f"Emergency call placed to {n} (call_id: {c or 'n/a'})."))
                if call_id:
                    threading.Thread(target=self._watch_call, args=(call_id,), daemon=True).start()
            except Exception as exc:  # noqa: BLE001
                notes.append(f"{number} failed: {exc}")
                _log(lambda log, n=number, e=exc: log.error(f"Emergency call failed to {n}: {e}"))
        return success, len(self.numbers), notes

    def _post_call(self, number, reason):
        payload_data = {"phones": number}
        agent_id = os.environ.get("PHONE_AGENT_ID", "").strip()
        if agent_id.isdigit():
            # 智能体模式：开场白与话术完全由 Stepone 控制台该智能体的配置决定
            payload_data["agent_id"] = int(agent_id)
        else:
            # 任务模式：AI 按任务描述现场生成话术，措辞不固定
            payload_data["user_requirement"] = reason

        payload = json.dumps(payload_data, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.api_base + INITIATE_PATH, data=payload, method="POST")
        request.add_header("Content-Type", "application/json; charset=utf-8")
        request.add_header("Accept", "application/json")
        request.add_header("X-API-Key", self.api_key)
        request.add_header("User-Agent", "ems-phone-notifier/1.0")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return self._extract_call_id(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"HTTP {exc.code} {detail}".strip()) from exc

    @classmethod
    def _extract_call_id(cls, text):
        """从接口响应中取出 call_id，字段名大小写/层级不固定，递归查找。"""
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return ""
        return cls._find_call_id(data)

    @classmethod
    def _find_call_id(cls, node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("call_id", "callId", "CallId") and isinstance(value, str) and value:
                    return value
                found = cls._find_call_id(value)
                if found:
                    return found
        elif isinstance(node, list):
            for item in node:
                found = cls._find_call_id(item)
                if found:
                    return found
        return ""

    def _query_call(self, call_id):
        """查询单通电话的详情（状态、时长、转写）。"""
        payload = json.dumps({"call_id": call_id}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.api_base + QUERY_PATH, data=payload, method="POST")
        request.add_header("Content-Type", "application/json; charset=utf-8")
        request.add_header("Accept", "application/json")
        request.add_header("X-API-Key", self.api_key)
        request.add_header("User-Agent", "ems-phone-notifier/1.0")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))

    def _watch_call(self, call_id, max_wait=180, interval=10):
        """通话结束后回查状态：轮询到终态或超时，把结果写进日志。"""
        deadline = time.time() + max_wait
        while time.time() < deadline:
            time.sleep(interval)
            try:
                data = self._query_call(call_id)
            except Exception as exc:  # noqa: BLE001
                _log(lambda log, c=call_id, e=exc: log.warn(f"Call status query failed ({c}): {e}"))
                continue

            status = str(self._find_value(data, ("status",), "") or "").lower()
            if status in TERMINAL_STATUSES:
                self._log_call_result(call_id, data, status)
                return

        _log(lambda log, c=call_id: log.warn(f"Call {c} still not finished after {max_wait}s, stop watching."))

    def _log_call_result(self, call_id, data, status):
        duration = self._find_value(data, ("duration_seconds", "duration", "call_duration"), None)
        transcript = self._find_value(data, ("transcript", "transcription", "content", "summary"), "")
        snippet = " ".join(str(transcript).split())[:200] if transcript else ""
        extra = f", transcript: {snippet}" if snippet else ""
        _log(lambda log, c=call_id, s=status, d=duration, x=extra:
             log.info(f"Call {c} finished: status={s}, duration={d if d is not None else 'n/a'}s{x}."))

    @classmethod
    def _find_value(cls, node, keys, default=None):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in keys and value not in (None, ""):
                    return value
            for value in node.values():
                found = cls._find_value(value, keys, None)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for item in node:
                found = cls._find_value(item, keys, None)
                if found is not None:
                    return found
        return default