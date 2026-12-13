# -*- coding: utf-8 -*-
"""零侵入集成层：把电话告警挂载到既有 Controller 上。

设计原则
1. 不修改 ``ui/dashboard.py``：界面控件在窗口构造完成后动态创建，
   插入到「邮件配置区」下方（锚点 = 已有的 ``phone_edit``）。
2. 不复制主项目逻辑：只做包装（wrap），原方法先执行，再追加电话动作。
3. 任一环节失败都只降级，绝不阻断摄像头检测与邮件告警等原有功能。
"""

import os
import threading
import time

from .notifier import PhoneNotifier

ANCHOR_WIDGET = "phone_edit"  # 邮件地址输入框，用作布局锚点


def _safe_log(controller, level, message):
    """优先写项目日志面板，没有则退回控制台。"""
    log = getattr(controller, "log", None)
    fn = getattr(log, level, None) if log else None
    if callable(fn):
        try:
            fn(message)
            return
        except Exception:
            pass
    print(f"[phone_alert_ext] {message}")


# ----------------------------------------------------------------------
# 界面注入
# ----------------------------------------------------------------------
def mount_ui(controller):
    """在邮件配置区下方插入「呼叫号码 / 保存 / 测试拨打」。成功返回 True。"""
    ui = getattr(controller, "ui", None)
    if ui is None:
        return False
    if hasattr(ui, "test_call_btn"):  # 已注入过（重复调用时幂等）
        return True

    try:
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton
    except Exception as exc:  # 非 Qt 环境
        _safe_log(controller, "warn", f"电话界面跳过（无 Qt）: {exc}")
        return False

    anchor = getattr(ui, ANCHOR_WIDGET, None)
    parent = anchor.parentWidget() if anchor is not None else None
    layout = parent.layout() if parent is not None else None
    if layout is None:
        _safe_log(controller, "warn", "电话界面跳过：未找到邮件配置面板。")
        return False

    call_layout = QHBoxLayout()
    call_layout.addWidget(QLabel("呼叫号码:"))
    number_edit = QLineEdit()
    number_edit.setPlaceholderText("紧急联系人手机号，多个用逗号分隔")
    call_layout.addWidget(number_edit)
    save_btn = QPushButton("保存")
    call_layout.addWidget(save_btn)
    layout.addLayout(call_layout)

    test_layout = QHBoxLayout()
    test_btn = QPushButton("📞 拨打测试电话")
    test_btn.setObjectName("test_call_btn")
    test_btn.setStyleSheet(
        "QPushButton#test_call_btn { background-color: #f38ba8; border: none;"
        " color: #1a1a2e; font-weight: bold; }"
        "QPushButton#test_call_btn:hover { background-color: #f5a3ba; }"
    )
    test_layout.addWidget(test_btn)
    layout.addLayout(test_layout)

    # 动态挂到 ui 对象上，供控制器方法访问
    ui.call_number_edit = number_edit
    ui.save_call_number_btn = save_btn
    ui.test_call_btn = test_btn
    return True


# ----------------------------------------------------------------------
# 控制器方法（安装时挂到 Controller 类上，self 即 Controller 实例）
# ----------------------------------------------------------------------
def _setup_phone_alert(self):
    mount_ui(self)

    raw = os.environ.get("PHONE_ALERT_NUMBERS", "")
    try:
        cooldown = int(os.environ.get("PHONE_ALERT_COOLDOWN", "180"))
    except ValueError:
        cooldown = 180

    self.phone_notifier = PhoneNotifier(
        [item.strip() for item in raw.split(",") if item.strip()],
        cooldown_seconds=cooldown,
    )

    ui = getattr(self, "ui", None)
    if getattr(ui, "call_number_edit", None) is not None:
        if self.phone_notifier.numbers:
            ui.call_number_edit.setText(", ".join(self.phone_notifier.numbers))
        try:
            ui.save_call_number_btn.clicked.connect(self.save_call_number)
            ui.test_call_btn.clicked.connect(self.send_test_call)
        except Exception as exc:
            _safe_log(self, "warn", f"电话按钮绑定失败: {exc}")

    ok, why = self.phone_notifier.available()
    if ok:
        _safe_log(
            self, "info",
            f"Phone alert ready: {len(self.phone_notifier.numbers)} contact(s), "
            f"cooldown {cooldown}s.",
        )
    else:
        _safe_log(self, "warn", f"Phone alert unavailable: {why}")


def _save_call_number(self):
    text = self.ui.call_number_edit.text().strip().replace("，", ",")
    numbers = self.phone_notifier.valid_numbers(
        [item for item in text.split(",") if item.strip()]
    )
    if not numbers:
        _safe_log(self, "error", "Please enter at least one valid 11-digit mobile number.")
        return
    self.phone_notifier.numbers = numbers
    self.ui.call_number_edit.setText(", ".join(numbers))
    _safe_log(self, "success", "Emergency phone number updated.")


def _send_test_call(self):
    text = self.ui.call_number_edit.text().strip().replace("，", ",")
    numbers = self.phone_notifier.valid_numbers(
        [item for item in text.split(",") if item.strip()]
    )
    if numbers:
        self.phone_notifier.numbers = numbers
    if not self.phone_notifier.numbers:
        _safe_log(self, "error", "Please add an emergency phone number first.")
        return

    _safe_log(self, "info", "Placing test call, this may take a few seconds...")
    reason = "测试电话：老人跌倒监测系统告警链路测试，收到无需处理，谢谢。"
    threading.Thread(
        target=self._place_calls, args=(reason, True), daemon=True
    ).start()


def _send_alert_call(self):
    if not getattr(self, "phone_notifier", None) or not self.phone_notifier.numbers:
        _safe_log(self, "warn", "No emergency phone number configured for alert call.")
        return

    when = time.strftime("%m月%d日%H时%M分")
    reason = f"紧急通知：系统于{when}检测到家中老人跌倒，请立即查看或回拨确认。"
    threading.Thread(
        target=self._place_calls, args=(reason, False), daemon=True
    ).start()


def _place_calls(self, reason, force):
    success, total, notes = self.phone_notifier.call_alert(reason, force=force)
    if not total:
        if notes:
            _safe_log(self, "warn", notes)
        return
    if success == total:
        _safe_log(self, "success", f"Emergency call placed to {success}/{total} contact(s).")
    else:
        _safe_log(
            self, "error",
            f"Emergency call failed for {total - success}/{total} contact(s).",
        )


# ----------------------------------------------------------------------
# 安装入口
# ----------------------------------------------------------------------
def install_phone_alert(controller_cls):
    """把电话能力挂到 Controller 类上（幂等，可重复调用）。"""
    if getattr(controller_cls, "_phone_alert_installed", False):
        return controller_cls

    controller_cls._setup_phone_alert = _setup_phone_alert
    controller_cls.save_call_number = _save_call_number
    controller_cls.send_test_call = _send_test_call
    controller_cls.send_alert_call = _send_alert_call
    controller_cls._place_calls = _place_calls

    original_init = controller_cls.__init__

    def patched_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        try:
            self._setup_phone_alert()
        except Exception as exc:  # 初始化失败不影响主程序
            print(f"[phone_alert_ext] phone alert init skipped: {exc}")

    patched_init._phone_alert_wrapped = True
    controller_cls.__init__ = patched_init

    original_emergency = controller_cls.process_emergency_alert

    def patched_emergency(self, frame):
        original_emergency(self, frame)
        try:
            self.send_alert_call()  # 邮件之后追加电话
        except Exception as exc:
            print(f"[phone_alert_ext] alert call skipped: {exc}")

    controller_cls.process_emergency_alert = patched_emergency

    original_reset = controller_cls.reset_system

    def patched_reset(self):
        original_reset(self)
        try:
            notifier = getattr(self, "phone_notifier", None)
            if notifier is not None:
                notifier.reset_cooldown()
        except Exception:
            pass

    controller_cls.reset_system = patched_reset
    controller_cls._phone_alert_installed = True
    return controller_cls