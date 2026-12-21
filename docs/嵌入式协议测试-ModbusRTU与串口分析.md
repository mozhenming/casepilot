# 嵌入式协议测试：Modbus RTU 执行器 / 串口报文分析 / 异常用例生成

> 状态：**已真实实现并跑通（2026-12-22）**。全部基于虚拟串口回环（无硬件、无网络），提供 pytest 自动化与可复跑脚本。
> 一句话：CasePilot 原来只能测 HTTP 接口 / Web 界面；这次把「串口 + Modbus RTU」也做成了确定性执行器、报文分析器和异常用例生成器，并移植了 3 个 GitHub 开源小功能（MIT / Apache-2.0，已留 LICENSE 与 commit）。

---

## 1. 开源移植来源（GitHub，已核对许可证与 commit）

| 仓库 | 许可证 | commit | 移植内容 | 落在哪 |
|---|---|---|---|---|
| [pyhys/minimalmodbus](https://github.com/pyhys/minimalmodbus) | Apache-2.0 | `785262db5f582f5262ddbe67afa9a192208558fc` | CRC-16/MODBUS、请求 PDU 构造（01/02/03/04/05/06/15/16）、响应提取与校验（从站 / 功能码 / 异常码 / 字节数 / 回显）、异常类型 | `app/modbus_rtu.py` |
| [sourceperl/modbus-serial-monitor](https://github.com/sourceperl/modbus-serial-monitor) | MIT | `c340b76067da1d2b77acba7c26ee3ea860a547ab` | `frame2crc()`、错误分类（NO / SHORT_FRAME / BAD_CRC / EXCEPT_FRAME）、静默间隔 `(1/baudrate)*11*3.5*1.3`、CSV 行格式、LONG/SINGLE/DOUBLE 寄存器解码 | `app/serial_analyzer.py` |
| [ridpath/ics-scada-fuzzer](https://github.com/ridpath/ics-scada-fuzzer) | MIT | `09c328fb773a5e5f12e9f6e489a31913cea7f255` | 变异策略（RANDOM / BITFLIP / OVERFLOW / DICTIONARY / SEQUENCE_VIOLATION）、非法功能码字典、功能码矩阵、极值表；从 Modbus TCP 适配到 RTU（重算 CRC16） | `app/protocol_fuzz.py` |

- 许可证全文：`third_party/licenses/`（`minimalmodbus-Apache-2.0.txt`、`modbus-serial-monitor-MIT.txt`、`ics-scada-fuzzer-MIT.txt`）。
- 来源 / 改动 / 未采用的调研候选（`Ampdreww/serial-frame-analyzer`、`y1t2r4/boofuzz-modbus`、`Kim-Hakseong/testbench-frameterm`、`rtvk007/python-modbus-simulator-suite`）：`THIRD_PARTY_NOTICES.md`。

---

## 2. 现在有什么（能力与文件）

| 能力 | 说明 | 文件 |
|---|---|---|
| Modbus RTU 串口执行器 | 主站客户端：读线圈 / 离散输入 / 保持寄存器 / 输入寄存器，写单 / 多线圈、单 / 多寄存器；CRC16 校验；异常码识别（0x01/0x02/0x03…）；超时重试；原始 TX/RX hex 日志落盘；真实串口参数可配（波特率 / 数据位 / 校验位 / 停止位） | `app/modbus_rtu.py` |
| 虚拟串口 + 虚拟从站 | 进程内 `VirtualSerialPair` 串口对 + 后台线程 `VirtualModbusSlave`：默认 125 个保持/输入寄存器、2000 个线圈；支持静默不回（超时）、写保护寄存器 / 线圈（异常码 0x02）、非法功能码 / 越界 / 数量越界（0x01/0x02/0x03） | `app/modbus_sim.py` |
| 串口报文自动分析 | 日志 / hex / CSV / trace 行 → 结构化帧：从站、功能码、地址、数量、寄存器 / 位、异常码、CRC 校验；错帧分类统计、功能码 / 异常码分布、Markdown 报告；支持 CLI | `app/serial_analyzer.py` |
| 协议异常用例生成 | 26 条确定性异常用例，覆盖 4 层：帧层（坏 CRC / 截断 / 多余字节）、协议层（非法功能码 / 越界地址 / 数量越界 / bitflip / overflow / seq violation）、应用层（写保护 / 非法线圈值 / 字节数不符 / 随机变异）、超时层（静默从站）；可对虚拟从站批量执行并判定 | `app/protocol_fuzz.py` |
| 一键演示脚本 | 无硬件跑完 14 条功能/边界/异常/超时用例 + 26 条异常帧用例 → 写原始 hex 日志、分析报告、总报告 | `scripts/modbus_rtu_demo.py` |
| 自动化测试 | pytest 40 条（执行器 16 / 分析器 15 / 异常用例 9） | `tests/test_modbus_rtu.py`、`tests/test_serial_analyzer.py`、`tests/test_protocol_fuzz.py` |

> 说明：未改动 `scripts/run_all.py`（仍是原「六项回归 6/6」），新模块用独立命令跑，不改变已有回归口径。

---

## 3. 怎么跑（照抄即可）

在仓库根目录：

```powershell
# 1) 自动化单测（40 条，无硬件）
python -m pytest tests/test_modbus_rtu.py tests/test_serial_analyzer.py tests/test_protocol_fuzz.py -q

# 2) 无硬件回环演示（功能 14 条 + 异常帧 26 条 + 自动分析报告）
python scripts/modbus_rtu_demo.py

# 3) 单独分析一段串口日志 / 单帧 hex
python -m app.serial_analyzer runs/modbus_rtu/raw_trace.txt -o runs/modbus_rtu/串口报文分析报告.md
python -m app.serial_analyzer -e 01-03-00-00-00-04-44-09
```

**真实硬件怎么接**（代码不用改，只换 transport；当前未接硬件，真机验证属于未验证项）：

```python
from app.modbus_rtu import ModbusRTUClient, SerialTransport

transport = SerialTransport(port="COM3", baudrate=9600, bytesize=8, parity="N", stopbits=1)
client = ModbusRTUClient(transport, slave=1, timeout=0.5, retries=2)
print(client.read_holding_registers(0, 4))
client.save_raw_log("runs/modbus_rtu/field_trace.json")
```

---

## 4. 实测结果（2026-12-22，本机真实运行）

### 4.1 pytest

命令：`python -m pytest tests/test_modbus_rtu.py tests/test_serial_analyzer.py tests/test_protocol_fuzz.py -q`
输出：`40 passed in 2.28s`（16 + 15 + 9 条，全部离线、无硬件）。

### 4.2 无硬件回环演示 `scripts/modbus_rtu_demo.py`

输出（真实摘录）：

```
=== Modbus RTU 无硬件回环测试 ===
功能/边界/异常/超时用例: 14/14 通过
异常帧用例: 26/26 符合预期（含超时静默用例）
从站计数: {'received': 26, 'responded': 18, 'dropped_short': 1, 'dropped_bad_crc': 4, 'ignored_other_slave': 3, 'exceptions_sent': 17}
从站异常帧后仍存活: True
串口日志分析: 共 79 帧，正常 54，错误 25，异常响应 20，错误率 31.6%
ALL OK
```

口径说明：
- **14 条功能 / 边界 / 异常 / 超时用例**：8 条正常读写（FC01–06/15/16，含写入后读回）、2 条边界（FC03 一次读 125 个寄存器、FC01 一次读 2000 个位）、3 条协议异常（越界地址 0x02、写保护寄存器 0x02、数量 0 的 0x03）、1 条超时重试（静默从站，`retries=1` → 请求 2 次、超时计数 2、抛 `NoResponseError`）。
- **26 条异常帧用例**：帧层 5、协议层 15、应用层 5、超时层 1，全部符合预期；异常帧打完后虚拟从站仍能正常响应。
- **串口日志分析**：输入 `raw_trace.txt` 共 79 帧；错误分类 SHORT_FRAME ×1、BAD_CRC ×4、EXCEPT_FRAME ×20；异常码分布 0x01 ×4、0x02 ×7、0x03 ×9。

### 4.3 产物（证据文件）

| 产物 | 路径 |
|---|---|
| 总报告（含来源仓库 / 许可证 / commit / 逐条结果） | `runs/modbus_rtu/ModbusRTU协议测试报告.md` |
| 串口报文自动分析报告 | `runs/modbus_rtu/串口报文分析报告.md` |
| 原始收发 hex 日志（TXT / JSON） | `runs/modbus_rtu/raw_trace.txt`、`runs/modbus_rtu/raw_trace.json` |
| 异常用例定义 / 结果 | `runs/modbus_rtu/fuzz_cases.json`、`runs/modbus_rtu/fuzz_results.json` |
| 用例结果与统计 | `runs/modbus_rtu/demo_result.json` |
| 开源声明 / 许可证 | `THIRD_PARTY_NOTICES.md`、`third_party/licenses/` |

> `runs/` 在 `.gitignore` 里，属于本机运行产物；重跑 `scripts/modbus_rtu_demo.py` 即可重新生成，不依赖历史文件。

---

## 5. 对外口径与边界（能说什么 / 不能说什么）

**可对外说明（有代码、有命令、有输出）**：
- 在 CasePilot 落地 Modbus RTU 串口执行器：功能码 01/02/03/04/05/06/15/16，CRC16 校验，异常码识别，超时重试，原始 hex 收发落盘，波特率 / 校验位 / 停止位可配。
- 串口报文自动解析：日志 / hex → 字段解析 + CRC 校验 + 异常归类（SHORT_FRAME / BAD_CRC / EXCEPT_FRAME）+ 统计 + Markdown 报告。
- 协议异常用例：26 条（坏 CRC、截断、非法功能码、越界地址、数量越界、写保护、超时等），虚拟串口回环无硬件可跑；异常用例 26/26 符合预期，功能 / 边界 / 异常 / 超时用例 14/14 通过，pytest 40 条全绿。
- 代码移植自 3 个 GitHub 开源仓库（minimalmodbus Apache-2.0 / modbus-serial-monitor MIT / ics-scada-fuzzer MIT），已记录 commit 与许可证。

**不对外声称（未做 / 未验证）**：
- 「已接真实 RS485 硬件 / 客户设备实测」——没有，只做了虚拟串口回环与 pyserial 真实串口适配器（未接硬件实测）。
- 「Modbus TCP / CAN / EtherCAT 已实现」——没有，仅 Modbus RTU。
- 「已接入 CasePilot 前端页面 / LLM 自动生成协议用例」——没有，当前是独立模块 + 脚本 + pytest，未改前端与 LLM 生成链路。