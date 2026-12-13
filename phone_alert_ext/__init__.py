# -*- coding: utf-8 -*-
"""电话告警扩展包。

在**不修改原项目任何文件**的前提下，为老人跌倒监测系统增加
「跌倒后自动拨打紧急联系人手机」的能力。

安装：python -m phone_alert_ext.install --apply
卸载：python -m phone_alert_ext.install --revert
"""

from .notifier import PhoneNotifier
from .integration import install_phone_alert

__all__ = ["PhoneNotifier", "install_phone_alert"]
__version__ = "1.0.0"