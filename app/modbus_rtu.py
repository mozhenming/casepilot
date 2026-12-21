"""Modbus RTU 串口执行器（CasePilot 嵌入式协议适配器，无硬件可用虚拟串口回环）。

开源移植说明（真实来源，非原创声明）：
- 仓库：pyhys/minimalmodbus（Apache-2.0）
  https://github.com/pyhys/minimalmodbus
  commit：785262db5f582f5262ddbe67afa9a192208558fc
  移植内容：CRC-16/MODBUS 校验、请求 PDU 构造（01/02/03/04/05/06/15/16）、
  响应提取与校验（从站地址 / 功能码 / 异常码 / 字节数 / 写入回显）、异常类型划分。
  改写点：去掉对 pyserial 的强绑定，改为可注入 transport；增加原始 hex 收发日志、
  重试与超时统计；新增 parse_frame() 供串口日志分析模块复用。
- 许可证与完整说明见仓库根目录 THIRD_PARTY_NOTICES.md 与 third_party/licenses/。

支持的传输层（duck typing：write(data) / read(n, timeout) / reset_input() / close()）：
- SerialTransport：真实串口（pyserial，参数可配波特率 / 校验位 / 停止位 / 超时）。
- app.modbus_sim.VirtualSerialPair：进程内虚拟串口对，无硬件即可回环测试。
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

# ---------------------------------------------------------------------------
# 功能码与异常码（Modbus over Serial Line 规范 + minimalmodbus 常量）
# ---------------------------------------------------------------------------
FUNC_READ_COILS = 1
FUNC_READ_DISCRETE_INPUTS = 2
FUNC_READ_HOLDING_REGISTERS = 3
FUNC_READ_INPUT_REGISTERS = 4
FUNC_WRITE_SINGLE_COIL = 5
FUNC_WRITE_SINGLE_REGISTER = 6
FUNC_WRITE_MULTIPLE_COILS = 15
FUNC_WRITE_MULTIPLE_REGISTERS = 16

SUPPORTED_FUNCTIONS = (
    FUNC_READ_COILS,
    FUNC_READ_DISCRETE_INPUTS,
    FUNC_READ_HOLDING_REGISTERS,
    FUNC_READ_INPUT_REGISTERS,
    FUNC_WRITE_SINGLE_COIL,
    FUNC_WRITE_SINGLE_REGISTER,
    FUNC_WRITE_MULTIPLE_COILS,
    FUNC_WRITE_MULTIPLE_REGISTERS,
)

FUNCTION_NAMES = {
    1: "READ_COILS",
    2: "READ_DISCRETE_INPUTS",
    3: "READ_HOLDING_REGISTERS",
    4: "READ_INPUT_REGISTERS",
    5: "WRITE_SINGLE_COIL",
    6: "WRITE_SINGLE_REGISTER",
    15: "WRITE_MULTIPLE_COILS",
    16: "WRITE_MULTIPLE_REGISTERS",
}

# 异常码名称来自 Modbus 规范 / minimalmodbus 异常类映射
EXCEPTION_NAMES = {
    1: "ILLEGAL FUNCTION",
    2: "ILLEGAL DATA ADDRESS",
    3: "ILLEGAL DATA VALUE",
    4: "SLAVE DEVICE FAILURE",
    5: "ACKNOWLEDGE",
    6: "SLAVE DEVICE BUSY",
    8: "MEMORY PARITY ERROR",
    10: "GATEWAY PATH UNAVAILABLE",
    11: "GATEWAY TARGET DEVICE FAILED TO RESPOND",
}

# 合法数量上限（Modbus 规范）
MAX_READ_BITS = 2000
MAX_READ_REGISTERS = 125
MAX_WRITE_BITS = 1968
MAX_WRITE_REGISTERS = 123


# ---------------------------------------------------------------------------
# 异常体系（对应 minimalmodbus 的 ModbusException 家族，命名更直白）
# ---------------------------------------------------------------------------
class ModbusException(IOError):
    """Modbus 通信 / 协议异常基类。"""


class SlaveReportedException(ModbusException):
    """从站返回异常响应（功能码最高位置 1，第 3 字节为异常码）。"""

    def __init__(self, functioncode: int, exceptioncode: int, raw: bytes = b""):
        self.functioncode = functioncode
        self.exceptioncode = exceptioncode
        self.exception_name = EXCEPTION_NAMES.get(exceptioncode, "UNKNOWN")
        self.raw = raw
        super().__init__(
            f"从站异常响应：功能码 0x{functioncode:02X}，异常码 0x{exceptioncode:02X} "
            f"({self.exception_name})"
        )


class NoResponseError(ModbusException):
    """超时无响应（含重试后仍无响应）。"""


class InvalidResponseError(ModbusException):
    """响应帧非法：过短、从站地址不符、功能码不符、回显不符等。"""


class CRCError(InvalidResponseError):
    """响应帧 CRC 校验失败。"""


# ---------------------------------------------------------------------------
# CRC-16/MODBUS（移植自 minimalmodbus._calculate_crc 的算法，多项式 0xA001）
# ---------------------------------------------------------------------------
def crc16(data: bytes) -> int:
    """计算 Modbus RTU CRC-16，返回 16 位寄存器值（低字节先发）。"""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("CRC 输入必须是 bytes/bytearray")
    crc = 0xFFFF
    for current_byte in data:
        crc ^= current_byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def crc16_bytes(data: bytes) -> bytes:
    """返回 Modbus RTU 线上字节序的 CRC：低字节在前、高字节在后。"""
    value = crc16(data)
    return bytes((value & 0xFF, (value >> 8) & 0xFF))


def append_crc(body: bytes) -> bytes:
    """在 从站地址 + 功能码 + 数据 之后追加 CRC。"""
    return bytes(body) + crc16_bytes(body)


def crc_ok(frame: bytes) -> bool:
    """校验一帧 RTU 报文的 CRC。"""
    if len(frame) < 4:
        return False
    return frame[-2:] == crc16_bytes(frame[:-2])


# ---------------------------------------------------------------------------
# 参数校验与字节编解码（移植自 minimalmodbus 的 payload 处理）
# ---------------------------------------------------------------------------
def _check_slave(slave: int) -> None:
    if not isinstance(slave, int) or isinstance(slave, bool) or not 0 <= slave <= 247:
        raise ValueError(f"从站地址必须在 0–247 之间，收到：{slave!r}")


def _check_address(address: int) -> None:
    if not isinstance(address, int) or isinstance(address, bool) or not 0 <= address <= 0xFFFF:
        raise ValueError(f"寄存器地址必须在 0–65535 之间，收到：{address!r}")


def _u16_bytes(value: int, name: str = "value") -> bytes:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFFFF:
        raise ValueError(f"{name} 必须在 0–65535 之间，收到：{value!r}")
    return value.to_bytes(2, "big")


def _read_u16(data: bytes, offset: int = 0) -> int:
    return int.from_bytes(data[offset:offset + 2], "big")


def _bits_to_bytes(bits: Sequence[bool]) -> bytes:
    """线圈 / 离散输入打包：每个字节 LSB 在前（Modbus 规定）。"""
    out = bytearray((len(bits) + 7) // 8)
    for idx, bit in enumerate(bits):
        if bit:
            out[idx // 8] |= 1 << (idx % 8)
    return bytes(out)


def _bytes_to_bits(data: bytes, count: int) -> list[bool]:
    """按 LSB 在前解包 count 个位。"""
    bits: list[bool] = []
    for idx in range(count):
        byte_idx = idx // 8
        if byte_idx >= len(data):
            break
        bits.append(bool(data[byte_idx] & (1 << (idx % 8))))
    return bits


def _registers_to_bytes(values: Sequence[int]) -> bytes:
    out = bytearray()
    for idx, value in enumerate(values):
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFFFF:
            raise ValueError(f"第 {idx} 个寄存器值必须在 0–65535 之间，收到：{value!r}")
        out.extend(value.to_bytes(2, "big"))
    return bytes(out)


def _bytes_to_registers(data: bytes) -> list[int]:
    if len(data) % 2 != 0:
        raise ValueError(f"寄存器数据长度必须是偶数，收到 {len(data)} 字节")
    return [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2)]


# ---------------------------------------------------------------------------
# 请求帧构造（移植自 minimalmodbus._create_payload + _embed_payload）
# ---------------------------------------------------------------------------
def build_read_request(slave: int, functioncode: int, address: int, quantity: int) -> bytes:
    """构造读请求：01/02 读位、03/04 读寄存器。"""
    _check_slave(slave)
    _check_address(address)
    if functioncode in (FUNC_READ_COILS, FUNC_READ_DISCRETE_INPUTS):
        max_qty = MAX_READ_BITS
    elif functioncode in (FUNC_READ_HOLDING_REGISTERS, FUNC_READ_INPUT_REGISTERS):
        max_qty = MAX_READ_REGISTERS
    else:
        raise ValueError(f"不支持的功能码：{functioncode}")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= max_qty:
        raise ValueError(f"读取数量必须在 1–{max_qty} 之间，收到：{quantity!r}")
    body = bytes((slave, functioncode)) + _u16_bytes(address, "address") + _u16_bytes(quantity, "quantity")
    return append_crc(body)


def build_write_single_coil(slave: int, address: int, value: bool) -> bytes:
    """构造 05 写单线圈请求：ON=0xFF00，OFF=0x0000。"""
    _check_slave(slave)
    _check_address(address)
    raw_value = 0xFF00 if value else 0x0000
    body = bytes((slave, FUNC_WRITE_SINGLE_COIL)) + _u16_bytes(address, "address") + _u16_bytes(raw_value)
    return append_crc(body)


def build_write_single_register(slave: int, address: int, value: int) -> bytes:
    """构造 06 写单寄存器请求。"""
    _check_slave(slave)
    _check_address(address)
    body = (
        bytes((slave, FUNC_WRITE_SINGLE_REGISTER))
        + _u16_bytes(address, "address")
        + _u16_bytes(value, "value")
    )
    return append_crc(body)


def build_write_multiple_registers(slave: int, address: int, values: Sequence[int]) -> bytes:
    """构造 16 写多寄存器请求。"""
    _check_slave(slave)
    _check_address(address)
    if not values or len(values) > MAX_WRITE_REGISTERS:
        raise ValueError(f"写寄存器数量必须在 1–{MAX_WRITE_REGISTERS} 之间")
    data = _registers_to_bytes(values)
    body = (
        bytes((slave, FUNC_WRITE_MULTIPLE_REGISTERS))
        + _u16_bytes(address, "address")
        + _u16_bytes(len(values), "quantity")
        + bytes((len(data),))
        + data
    )
    return append_crc(body)


def build_write_multiple_coils(slave: int, address: int, values: Sequence[bool]) -> bytes:
    """构造 15 写多线圈请求。"""
    _check_slave(slave)
    _check_address(address)
    if not values or len(values) > MAX_WRITE_BITS:
        raise ValueError(f"写线圈数量必须在 1–{MAX_WRITE_BITS} 之间")
    data = _bits_to_bytes(values)
    body = (
        bytes((slave, FUNC_WRITE_MULTIPLE_COILS))
        + _u16_bytes(address, "address")
        + _u16_bytes(len(values), "quantity")
        + bytes((len(data),))
        + data
    )
    return append_crc(body)


# ---------------------------------------------------------------------------
# RTU 帧解析（供客户端校验、串口分析、异常用例结果判定共用）
# ---------------------------------------------------------------------------
def parse_frame(frame: bytes) -> dict[str, Any]:
    """解析一帧 Modbus RTU 报文，返回字段化结果；不会抛异常。

    返回字段：
      raw_hex / length / crc_ok / crc_received / crc_calculated
      slave / function / function_raw / function_name
      is_exception / exception_code / exception_name
      frame_type: request | response | exception | unknown
      error: None | SHORT_FRAME | BAD_CRC | LENGTH_MISMATCH
      fields: 按功能码解出的 address / quantity / values / bits / value 等
    """
    frame = bytes(frame)
    info: dict[str, Any] = {
        "raw_hex": frame.hex("-").upper(),
        "length": len(frame),
        "crc_ok": False,
        "crc_received": "",
        "crc_calculated": "",
        "slave": None,
        "function": None,
        "function_raw": None,
        "function_name": "",
        "is_exception": False,
        "exception_code": None,
        "exception_name": "",
        "frame_type": "unknown",
        "error": None,
        "fields": {},
    }
    if len(frame) < 4:
        info["error"] = "SHORT_FRAME"
        if len(frame) >= 1:
            info["slave"] = frame[0]
        if len(frame) >= 2:
            info["function_raw"] = frame[1]
            info["function"] = frame[1] & 0x7F
            info["function_name"] = FUNCTION_NAMES.get(frame[1] & 0x7F, "UNKNOWN")
        return info

    received = frame[-2] | (frame[-1] << 8)
    calculated = crc16(frame[:-2])
    info["crc_received"] = f"{received:04X}"
    info["crc_calculated"] = f"{calculated:04X}"
    info["crc_ok"] = received == calculated
    info["slave"] = frame[0]
    raw_fc = frame[1]
    fc = raw_fc & 0x7F
    info["function_raw"] = raw_fc
    info["function"] = fc
    info["function_name"] = FUNCTION_NAMES.get(fc, "UNKNOWN")

    if not info["crc_ok"]:
        info["error"] = "BAD_CRC"
        return info

    payload = frame[2:-2]  # 去掉从站地址 / 功能码 / CRC

    # 异常响应：功能码最高位置 1，且固定 5 字节（从站 + 功能码 + 异常码 + CRC2）
    if raw_fc & 0x80:
        if len(frame) == 5:
            info["is_exception"] = True
            info["frame_type"] = "exception"
            code = payload[0] if payload else None
            info["exception_code"] = code
            info["exception_name"] = EXCEPTION_NAMES.get(code, "UNKNOWN") if code is not None else ""
            if code is not None:
                info["fields"]["exception_code"] = code
            else:
                info["error"] = "LENGTH_MISMATCH"
            return info
        # 长度不是 5 字节：属于功能码最高位为 1 的非法请求（如 0xFF），按未知功能码处理
        info["fields"] = {"payload_hex": payload.hex("-").upper()}
        return info

    def mismatch() -> dict[str, Any]:
        info["error"] = "LENGTH_MISMATCH"
        return info

    if fc in (FUNC_READ_COILS, FUNC_READ_DISCRETE_INPUTS):
        if len(payload) == 4:  # 请求：地址(2) + 数量(2)
            info["frame_type"] = "request"
            info["fields"] = {"address": _read_u16(payload, 0), "quantity": _read_u16(payload, 2)}
        elif len(payload) >= 1 and len(payload) == 1 + payload[0]:  # 响应：字节数 + 数据
            byte_count = payload[0]
            data = payload[1:]
            info["frame_type"] = "response"
            info["fields"] = {
                "byte_count": byte_count,
                "bits": _bytes_to_bits(data, byte_count * 8),
                "data_hex": data.hex("-").upper(),
            }
        else:
            return mismatch()
        return info

    if fc in (FUNC_READ_HOLDING_REGISTERS, FUNC_READ_INPUT_REGISTERS):
        if len(payload) == 4:  # 请求
            info["frame_type"] = "request"
            info["fields"] = {"address": _read_u16(payload, 0), "quantity": _read_u16(payload, 2)}
        elif len(payload) >= 1 and len(payload) == 1 + payload[0]:  # 响应
            byte_count = payload[0]
            data = payload[1:]
            if byte_count % 2 != 0:
                return mismatch()
            info["frame_type"] = "response"
            info["fields"] = {
                "byte_count": byte_count,
                "registers": _bytes_to_registers(data),
                "data_hex": data.hex("-").upper(),
            }
        else:
            return mismatch()
        return info

    if fc == FUNC_WRITE_SINGLE_COIL:
        if len(payload) != 4:
            return mismatch()
        raw_value = _read_u16(payload, 2)
        info["frame_type"] = "response"  # 请求与响应回显同构，标为回显更贴近实际
        info["fields"] = {
            "address": _read_u16(payload, 0),
            "value_raw": raw_value,
            "coil_value": raw_value == 0xFF00 if raw_value in (0x0000, 0xFF00) else None,
        }
        return info

    if fc == FUNC_WRITE_SINGLE_REGISTER:
        if len(payload) != 4:
            return mismatch()
        info["frame_type"] = "response"
        info["fields"] = {"address": _read_u16(payload, 0), "value": _read_u16(payload, 2)}
        return info

    if fc == FUNC_WRITE_MULTIPLE_COILS:
        # 请求负载 = 地址(2) + 数量(2) + 字节数(1) + 数据(n)，n = payload[4]
        if len(payload) >= 5 and len(payload) == 5 + payload[4] and payload[4] > 0:
            byte_count = payload[4]
            data = payload[5:]
            quantity = _read_u16(payload, 2)
            info["frame_type"] = "request"
            info["fields"] = {
                "address": _read_u16(payload, 0),
                "quantity": quantity,
                "byte_count": byte_count,
                "bits": _bytes_to_bits(data, quantity),
            }
        elif len(payload) == 4:
            info["frame_type"] = "response"
            info["fields"] = {"address": _read_u16(payload, 0), "quantity": _read_u16(payload, 2)}
        else:
            return mismatch()
        return info

    if fc == FUNC_WRITE_MULTIPLE_REGISTERS:
        # 请求负载 = 地址(2) + 数量(2) + 字节数(1) + 数据(n)，n = payload[4]
        if len(payload) >= 5 and len(payload) == 5 + payload[4] and payload[4] > 0:
            byte_count = payload[4]
            data = payload[5:]
            if byte_count % 2 != 0:
                return mismatch()
            info["frame_type"] = "request"
            info["fields"] = {
                "address": _read_u16(payload, 0),
                "quantity": _read_u16(payload, 2),
                "byte_count": byte_count,
                "registers": _bytes_to_registers(data),
            }
        elif len(payload) == 4:
            info["frame_type"] = "response"
            info["fields"] = {"address": _read_u16(payload, 0), "quantity": _read_u16(payload, 2)}
        else:
            return mismatch()
        return info

    # 未支持 / 非法功能码：CRC 正确也照原样返回，供异常用例判定
    info["fields"] = {"payload_hex": payload.hex("-").upper()}
    return info


# ---------------------------------------------------------------------------
# 串口传输层（真实硬件用 pyserial；无硬件用 VirtualSerialPair）
# ---------------------------------------------------------------------------
class SerialTransport:
    """pyserial 传输适配器：参数可配波特率 / 数据位 / 校验位 / 停止位 / 超时。"""

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1,
        write_timeout: float = 0.5,
    ) -> None:
        import serial  # 延迟导入：无硬件环境仅虚拟回环时不强依赖端口

        if parity not in ("N", "E", "O", "M", "S"):
            raise ValueError(f"parity 必须是 N/E/O/M/S，收到：{parity!r}")
        self.port = port
        self.baudrate = baudrate
        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=bytesize,
            parity=parity,
            stopbits=stopbits,
            timeout=0.05,
            write_timeout=write_timeout,
        )

    def write(self, data: bytes) -> None:
        self._serial.write(data)
        self._serial.flush()

    def read(self, n: int, timeout: float) -> bytes:
        self._serial.timeout = max(timeout, 0.001)
        return bytes(self._serial.read(n))

    def reset_input(self) -> None:
        self._serial.reset_input_buffer()

    def close(self) -> None:
        try:
            self._serial.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Modbus RTU 客户端（master / 执行器）
# ---------------------------------------------------------------------------
class ModbusRTUClient:
    """Modbus RTU 主站客户端：确定性收发、CRC 校验、异常码识别、超时重试、原始 hex 落盘。"""

    def __init__(
        self,
        transport: Any,
        slave: int = 1,
        timeout: float = 0.3,
        retries: int = 2,
        settle_timeout: float = 0.02,
    ) -> None:
        _check_slave(slave)
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        if retries < 0:
            raise ValueError("retries 不能为负")
        self.transport = transport
        self.slave = slave
        self.timeout = timeout
        self.retries = retries
        self.settle_timeout = settle_timeout
        self.raw_log: list[dict[str, Any]] = []
        self.stats: dict[str, int] = {
            "requests": 0,
            "retries": 0,
            "timeouts": 0,
            "crc_errors": 0,
            "exception_responses": 0,
            "tx_bytes": 0,
            "rx_bytes": 0,
        }

    # ---- 日志与统计 ----
    def _log(self, direction: str, data: bytes, attempt: int) -> None:
        self.raw_log.append(
            {
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "direction": direction,
                "hex": data.hex("-").upper(),
                "attempt": attempt,
            }
        )
        key = "tx_bytes" if direction == "TX" else "rx_bytes"
        self.stats[key] = self.stats.get(key, 0) + len(data)

    def clear_log(self) -> None:
        self.raw_log.clear()

    def save_raw_log(self, path: str | Path) -> str:
        """把原始收发 hex 落盘为 JSON（含方向、尝试次数、时间戳、统计）。"""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"stats": dict(self.stats), "log": list(self.raw_log)}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)

    # ---- 底层收发 ----
    def _read_response(self, request: bytes) -> bytes:
        """按请求功能码读取响应帧；超时返回已收到的部分（可能为 b""）。"""
        req_fc = request[1] if len(request) > 1 else 0
        head = self.transport.read(2, self.timeout)
        if not head:
            return b""
        if len(head) < 2:
            return head
        resp_fc_raw = head[1]
        if resp_fc_raw & 0x80:
            return head + self.transport.read(3, self.timeout)
        resp_fc = resp_fc_raw & 0x7F
        if resp_fc in (FUNC_READ_COILS, FUNC_READ_DISCRETE_INPUTS,
                       FUNC_READ_HOLDING_REGISTERS, FUNC_READ_INPUT_REGISTERS):
            if resp_fc != req_fc:
                return head + self.transport.read(254, min(self.timeout, self.settle_timeout + 0.02))
            count_byte = self.transport.read(1, self.timeout)
            if not count_byte:
                return head + count_byte
            rest = self.transport.read(count_byte[0] + 2, self.timeout)
            return head + count_byte + rest
        if resp_fc in (FUNC_WRITE_SINGLE_COIL, FUNC_WRITE_SINGLE_REGISTER,
                       FUNC_WRITE_MULTIPLE_COILS, FUNC_WRITE_MULTIPLE_REGISTERS):
            return head + self.transport.read(6, self.timeout)
        # 未知功能码：把剩余字节尽力收完
        return head + self.transport.read(254, min(self.timeout, self.settle_timeout + 0.02))

    def send_raw(self, frame: bytes, timeout: float | None = None, log: bool = True) -> bytes:
        """发送任意原始 RTU 帧并读回原始响应（异常用例注入入口，不做 CRC 校验）。"""
        frame = bytes(frame)
        read_timeout = self.timeout if timeout is None else timeout
        self.transport.reset_input()
        self.stats["requests"] += 1
        self.transport.write(frame)
        if log:
            self._log("TX", frame, 1)
        response = self.transport.read(256, read_timeout)
        if log:
            self._log("RX", response, 1)
        return response

    def _exchange(self, request: bytes) -> bytes:
        """发送请求并做超时重试；返回通过 CRC 校验前的原始响应帧。"""
        last_error: Exception | None = None
        attempts = self.retries + 1
        for attempt in range(1, attempts + 1):
            self.stats["requests"] += 1
            if attempt > 1:
                self.stats["retries"] += 1
            self.transport.reset_input()
            self.transport.write(request)
            self._log("TX", request, attempt)
            response = self._read_response(request)
            if response:
                self._log("RX", response, attempt)
            if not response:
                self.stats["timeouts"] += 1
                last_error = NoResponseError(
                    f"从站 {self.slave} 无响应（第 {attempt}/{attempts} 次，超时 {self.timeout}s）"
                )
                continue
            if not crc_ok(response):
                self.stats["crc_errors"] += 1
                raise CRCError(
                    f"响应 CRC 校验失败：收到 {response[-2:].hex('-').upper()}，"
                    f"计算 {crc16_bytes(response[:-2]).hex('-').upper()}，原始帧 {response.hex('-').upper()}"
                )
            return response
        raise last_error or NoResponseError("从站无响应")

    def _extract_payload(self, response: bytes, functioncode: int) -> bytes:
        """移植自 minimalmodbus._extract_payload：校验长度 / CRC / 从站 / 异常 / 功能码。"""
        if len(response) < 5:
            raise InvalidResponseError(
                f"响应过短（最少 5 字节，实际 {len(response)}）：{response.hex('-').upper()}"
            )
        if not crc_ok(response):
            self.stats["crc_errors"] += 1
            raise CRCError(f"响应 CRC 校验失败：{response.hex('-').upper()}")
        if response[0] != self.slave:
            raise InvalidResponseError(
                f"从站地址不符：期望 {self.slave}，收到 {response[0]}；帧 {response.hex('-').upper()}"
            )
        if response[1] == (functioncode | 0x80):
            self.stats["exception_responses"] += 1
            raise SlaveReportedException(functioncode, response[2], response)
        if response[1] != functioncode:
            raise InvalidResponseError(
                f"功能码不符：期望 0x{functioncode:02X}，收到 0x{response[1]:02X}"
            )
        return response[2:-2]

    # ---- 读操作 ----
    def _read_bits(self, functioncode: int, address: int, count: int) -> list[bool]:
        request = build_read_request(self.slave, functioncode, address, count)
        payload = self._extract_payload(self._exchange(request), functioncode)
        if not payload:
            raise InvalidResponseError("读位响应缺少字节数字段")
        byte_count = payload[0]
        data = payload[1:]
        expected_bytes = (count + 7) // 8
        if byte_count != len(data) or byte_count < expected_bytes:
            raise InvalidResponseError(
                f"字节数不符：响应声明 {byte_count}，实际数据 {len(data)}，期望至少 {expected_bytes}"
            )
        bits = _bytes_to_bits(data, count)
        if len(bits) != count:
            raise InvalidResponseError(f"位数不足：期望 {count}，收到 {len(bits)}")
        return bits

    def _read_registers(self, functioncode: int, address: int, count: int) -> list[int]:
        request = build_read_request(self.slave, functioncode, address, count)
        payload = self._extract_payload(self._exchange(request), functioncode)
        if not payload:
            raise InvalidResponseError("读寄存器响应缺少字节数字段")
        byte_count = payload[0]
        data = payload[1:]
        if byte_count != len(data) or byte_count != count * 2:
            raise InvalidResponseError(
                f"寄存器字节数不符：响应声明 {byte_count}，实际数据 {len(data)}，期望 {count * 2}"
            )
        return _bytes_to_registers(data)

    def read_coils(self, address: int, count: int = 1) -> list[bool]:
        return self._read_bits(FUNC_READ_COILS, address, count)

    def read_discrete_inputs(self, address: int, count: int = 1) -> list[bool]:
        return self._read_bits(FUNC_READ_DISCRETE_INPUTS, address, count)

    def read_holding_registers(self, address: int, count: int = 1) -> list[int]:
        return self._read_registers(FUNC_READ_HOLDING_REGISTERS, address, count)

    def read_input_registers(self, address: int, count: int = 1) -> list[int]:
        return self._read_registers(FUNC_READ_INPUT_REGISTERS, address, count)

    # ---- 写操作 ----
    def write_single_coil(self, address: int, value: bool) -> None:
        request = build_write_single_coil(self.slave, address, value)
        payload = self._extract_payload(self._exchange(request), FUNC_WRITE_SINGLE_COIL)
        if len(payload) != 4:
            raise InvalidResponseError(f"05 写单线圈响应负载应为 4 字节，收到 {len(payload)}")
        echo_address = _read_u16(payload, 0)
        echo_value = _read_u16(payload, 2)
        expected_value = 0xFF00 if value else 0x0000
        if echo_address != address or echo_value != expected_value:
            raise InvalidResponseError(
                f"05 回显不符：期望地址 {address} 值 0x{expected_value:04X}，"
                f"收到地址 {echo_address} 值 0x{echo_value:04X}"
            )

    def write_single_register(self, address: int, value: int) -> None:
        request = build_write_single_register(self.slave, address, value)
        payload = self._extract_payload(self._exchange(request), FUNC_WRITE_SINGLE_REGISTER)
        if len(payload) != 4:
            raise InvalidResponseError(f"06 写单寄存器响应负载应为 4 字节，收到 {len(payload)}")
        if _read_u16(payload, 0) != address or _read_u16(payload, 2) != value:
            raise InvalidResponseError(
                f"06 回显不符：期望地址 {address} 值 {value}，"
                f"收到地址 {_read_u16(payload, 0)} 值 {_read_u16(payload, 2)}"
            )

    def write_multiple_registers(self, address: int, values: Sequence[int]) -> None:
        request = build_write_multiple_registers(self.slave, address, values)
        payload = self._extract_payload(self._exchange(request), FUNC_WRITE_MULTIPLE_REGISTERS)
        if len(payload) != 4:
            raise InvalidResponseError(f"16 写多寄存器响应负载应为 4 字节，收到 {len(payload)}")
        if _read_u16(payload, 0) != address or _read_u16(payload, 2) != len(values):
            raise InvalidResponseError(
                f"16 回显不符：期望地址 {address} 数量 {len(values)}，"
                f"收到地址 {_read_u16(payload, 0)} 数量 {_read_u16(payload, 2)}"
            )

    def write_multiple_coils(self, address: int, values: Sequence[bool]) -> None:
        request = build_write_multiple_coils(self.slave, address, values)
        payload = self._extract_payload(self._exchange(request), FUNC_WRITE_MULTIPLE_COILS)
        if len(payload) != 4:
            raise InvalidResponseError(f"15 写多线圈响应负载应为 4 字节，收到 {len(payload)}")
        if _read_u16(payload, 0) != address or _read_u16(payload, 2) != len(values):
            raise InvalidResponseError(
                f"15 回显不符：期望地址 {address} 数量 {len(values)}，"
                f"收到地址 {_read_u16(payload, 0)} 数量 {_read_u16(payload, 2)}"
            )

    def close(self) -> None:
        try:
            self.transport.close()
        except Exception:
            pass