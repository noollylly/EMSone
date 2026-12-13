# phone_alert_ext — 跌倒后自动电话告警（无侵入扩展）

给 [Elder Monitor System](https://gitee.com/r05e/elder_-monitor_-system) 增加一个能力：
**语音核实确认跌倒后，自动拨打紧急联系人手机**，由云端 AI 语音播报并可与家属对话。

原项目**零改动**：不改 `ui/dashboard.py`，不改业务逻辑，`main.py` 只插入 5 行可一键还原的入口。

---

## 特性

| 能力 | 说明 |
|---|---|
| 零侵入 | 界面控件运行时注入，业务逻辑用包装实现，卸载后字节级还原 |
| 自动触发 | 邮件发出后紧接着拨号，两者互不阻塞 |
| 防止连环呼 | 默认 180 秒冷却，警报复位即清零 |
| 通话可追溯 | 记录 `call_id`，每 10 秒回查状态，结束后写入时长与转写 |
| 号码清洗 | 自动识别 `+86` / `086` / 带横线格式，只接受大陆 11 位手机号 |
| 失败隔离 | 多个联系人时，单个失败不影响其他 |
| 降级安全 | 未配 Key / 未配号码时只告警，不影响摄像头与邮件 |

---

## 前置条件

- Python 3.9+（项目本身要求）
- 一个 Stepone AI 的 API Key（`sk_` 开头）
  - 注册地址：https://open-skill.steponeai.com
  - 注册赠送 5 通免费额度，之后约 ¥0.2/分钟
  - **不需要企业认证**
- 设备能访问 `https://open-skill-api.steponeai.com:443`

---

## 安装（三步）

### 1. 配置联系方式

```bash
cp .env.example .env
```

编辑 `.env`，至少填写：

```ini
SMTP_USER=你的邮箱
SMTP_PASSWORD=邮箱授权码
DEFAULT_ALERT_EMAIL=家属邮箱
PHONE_ALERT_NUMBERS=13800138000
```

### 2. 注入 API Key（不要写进文件）

```bash
# Linux / macOS
export STEPONEAI_API_KEY="sk_xxxxxxxx"

# Windows PowerShell（当前会话）
$env:STEPONEAI_API_KEY="sk_xxxxxxxx"

# Windows（永久，需重开终端）
setx STEPONEAI_API_KEY "sk_xxxxxxxx"
```

### 3. 安装扩展

```bash
python -m phone_alert_ext.install --apply
python main.py
```

启动日志出现下面这行即成功：

```
Phone alert ready: 1 contact(s), cooldown 180s.
```

界面「邮件配置」下方会多出：

```
呼叫号码: [______________] [保存]
[📞 拨打测试电话]
```

---

## 使用

| 场景 | 操作 |
|---|---|
| 验证链路 | 点「📞 拨打测试电话」（绕过冷却，可反复测） |
| 真实告警 | 触发跌倒 → 语音核实确认 → 自动发邮件 + 拨号 |
| 换号码 | 输入框改完点「保存」 |

未配置 `PHONE_AGENT_ID` 时，AI 会按任务描述现场生成话术；配置后则完全使用该智能体在控制台设定的开场白。

---

## 卸载

```bash
python -m phone_alert_ext.install --revert
```

`main.py` 从备份还原，与原版**完全一致**（可用 `git diff` 验证为空）。

```bash
python -m phone_alert_ext.install --status   # 查看当前状态
```

---

## 目录结构

```
phone_alert_ext/
├── __init__.py        # 包入口
├── notifier.py        # 拨号核心：清洗号码、请求 API、回查状态
├── integration.py     # 无侵入挂载：注入 UI、包装 Controller 方法
├── install.py         # 一键安装 / 卸载 / 状态查询
└── README.md
```

---

## 实现原理

修改面只有一处 —— 在 `main.py` 的 `if __name__ == "__main__":` 之前插入：

```python
# >>> PHONE_ALERT_EXT:BEGIN
try:
    from phone_alert_ext.integration import install_phone_alert
    install_phone_alert(Controller)
except Exception as _phone_alert_exc:
    print(f"[phone_alert_ext] skipped: {_phone_alert_exc}")
# <<< PHONE_ALERT_EXT:END
```

其余全部在运行时完成：

1. **界面注入** —— 以已有的 `phone_edit` 为锚点，取到它父容器的布局，
   动态 `addLayout()` 创建输入框与按钮。因此 `dashboard.py` 不用改。
2. **方法包装** —— `Controller.__init__` / `process_emergency_alert` /
   `reset_system` 先执行原逻辑，再追加电话动作。
3. **失败降级** —— 所有挂载点都包了 `try/except`：没装 PySide6、没配号码、
   没配 Key，都只打印一行提示，主程序照常工作。

---

## Linux 边缘端部署

电话是**云端拨出**的，边缘设备只发一个 HTTPS 请求，因此不需要声卡、SIM 卡或 4G 模块。

```bash
# 依赖（音频相关是给「语音核实」用的，电话本身不需要）
sudo apt install libportaudio2 alsa-utils espeak-ng

# 串口 / 摄像头 / 音频权限
sudo usermod -aG dialout,video,audio $USER
```

systemd 注入密钥示例：

```ini
[Service]
WorkingDirectory=/opt/elder-monitor
Environment=STEPONEAI_API_KEY=sk_xxxxxxxx
ExecStart=/usr/bin/python3 main.py
```

上线前自检：

```bash
curl -s -o /dev/null -w "%{http_code}\n" \
  https://open-skill-api.steponeai.com/api/v1/callinfo/agents \
  -H "X-API-Key: $STEPONEAI_API_KEY"
# 200 正常；401 是 Key 问题；000 是网络问题
```

---

## 常见问题

| 现象 | 原因与处理 |
|---|---|
| `Phone alert unavailable: STEPONEAI_API_KEY 未配置` | 进程启动早于环境变量设置，重开终端或用 `setx` 后重启 |
| `HTTP 401 未授权` | Key 无效或填了占位符，到控制台重新生成 |
| `HTTP 404` | API 域名错误，必须带 `-api`：`open-skill-api.steponeai.com` |
| 手机不响 | 检查号码是否为大陆 11 位；手机骚扰拦截需放行陌生号码 |
| 只收到邮件没有电话 | 看日志中的 `Phone alert failed` 行，通常是额度用尽或 Key 无权限 |
| 界面没有出现按钮 | `phone_alert_ext` 目录必须在项目根目录下，且需用 `python main.py` 从根目录启动 |

---

## 费用与隐私

- 每次成功外呼约 ¥0.2/分钟，注册赠送 5 通
- 通话内容由 Stepone 云端处理，涉及老人信息请评估合规要求
- API Key 只从环境变量读取，不会写入日志或配置文件