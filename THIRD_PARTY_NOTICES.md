# THIRD_PARTY_NOTICES（第三方开源代码移植说明）

本仓库的嵌入式协议测试模块（2026-12-22 新增）包含从以下 GitHub 开源仓库移植 / 改写的代码。
许可证全文已保存在 `third_party/licenses/` 目录。

| 本项目文件 | 来源仓库 | 许可证 | 固定 commit | 移植内容与改写说明 |
|---|---|---|---|---|
| `app/modbus_rtu.py` | [pyhys/minimalmodbus](https://github.com/pyhys/minimalmodbus) | Apache-2.0 | `785262db5f582f5262ddbe67afa9a192208558fc` | 移植 CRC-16/MODBUS（`_calculate_crc` 算法）、请求 PDU 构造（`_create_payload` / `_embed_payload`，功能码 01/02/03/04/05/06/15/16）、响应提取与校验（`_extract_payload`，含从站地址 / 功能码 / 异常码 / 回显校验）与异常类型划分。**改写**：去掉对 pyserial 的强绑定改为可注入 transport；增加原始 hex 收发日志、重试 / 超时统计、`parse_frame()` 帧解析；去掉 ASCII 模式与其他未用功能码，保留 RTU 主干。许可证：`third_party/licenses/minimalmodbus-Apache-2.0.txt` |
| `app/serial_analyzer.py` | [sourceperl/modbus-serial-monitor](https://github.com/sourceperl/modbus-serial-monitor) | MIT | `c340b76067da1d2b77acba7c26ee3ea860a547ab` | 移植 `scripts/modbus-scan-serial` 的 `frame2crc()` CRC 计算与错误分类口径（NO / SHORT_FRAME / BAD_CRC / EXCEPT_FRAME）、帧间静默时间 `(1/baudrate)*11*3.5*1.3`、CSV 行格式 `DATE=..;ERR=..;FRAME=..;SLAVE=..;`；参考 `scripts/conv-data-gui` 的 LONG / SINGLE / DOUBLE 寄存器解码（改用大端 `struct` 实现）。**改写**：从命令行循环读串口改为可导入的日志分析器，支持 CSV / 纯 hex / 带时间戳与 TX-RX 方向的 trace 行，新增统计汇总与 Markdown 报告。许可证：`third_party/licenses/modbus-serial-monitor-MIT.txt` |
| `app/protocol_fuzz.py` | [ridpath/ics-scada-fuzzer](https://github.com/ridpath/ics-scada-fuzzer) | MIT | `09c328fb773a5e5f12e9f6e489a31913cea7f255` | 移植 `ics_fuzzer.c` 的变异策略（RANDOM / BITFLIP / OVERFLOW / DICTIONARY / SEQUENCE_VIOLATION）、非法功能码字典 `{0xFF,0x00,0xFE,0x80,0x81,0x82,0x90,0x91}`、`modbus_function_matrix[]`、`extreme_values[]`。**改写**：原项目针对 Modbus TCP 报文，本项目适配为 Modbus RTU 帧（从站 + 功能码 + 负载 + CRC16，变异后重算 CRC16），并新增语义异常用例（越界地址 / 数量越界 / 写保护 / 非法线圈值 / 超时静默）与基于虚拟从站的结果判定。许可证：`third_party/licenses/ics-scada-fuzzer-MIT.txt` |

## 仅作调研、未嵌入代码的候选仓库

| 仓库 | 许可证 | 未采用原因 |
|---|---|---|
| [Ampdreww/serial-frame-analyzer](https://github.com/Ampdreww/serial-frame-analyzer) | MIT | 带自定义 4 字节帧头 + CRC16-0x1021 的私有协议解析，与 Modbus RTU 帧格式不通用 |
| [y1t2r4/boofuzz-modbus](https://github.com/y1t2r4/boofuzz-modbus) | Apache-2.0 | Modbus TCP + boofuzz 框架依赖重；仅参考其功能码 / 起始地址 / 数量字段布局 |
| [Kim-Hakseong/testbench-frameterm](https://github.com/Kim-Hakseong/testbench-frameterm) | MIT | C# / Avalonia 桌面应用，不适合嵌入 Python 测试平台 |
| [rtvk007/python-modbus-simulator-suite](https://github.com/rtvk007/python-modbus-simulator-suite) | MIT | 图形界面模拟器，体量偏大；本项目自写轻量虚拟从站即可覆盖测试 |