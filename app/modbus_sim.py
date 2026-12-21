"""虚拟串口对 + 虚拟 Modbus RTU 从站：无硬件、无第三方串口驱动也能跑通端到端协议测试。

用途：
- 给 app.modbus_rtu.ModbusRTUClient 当对端：主站写什么，从站线程收什么、按 Modbus 规范回什么。
- 支持注入：静默不回（测超时重试）、写保护寄存器 / 线圈（测异常码 0x02）、非法功能码 / 越界 / 数量越界。
- 真实硬件接入时把 transport 换成 app.modbus_rtu.SerialTransport 即可，客户端代码不变。
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Any, Iterable, Sequence

from app.modbus_rtu import (
    EXCEPTION_NAMES,
    FUNC_READ_COILS,
    FUNC_READ_DISCRETE_INPUTS,
    FUNC_READ_HOLDING_REGISTERS,
    FUNC_READ_INPUT_REGISTERS,
    FUNC_WRITE_MULTIPLE_COILS,
    FUNC_WRITE_MULTIPLE_REGISTERS,
    FUNC_WRITE_SINGLE_COIL,
    FUNC_WRITE_SINGLE_REGISTER,
    MAX_READ_BITS,
    MAX_READ_REGISTERS,
    MAX_WRITE_BITS,
    MAX_WRITE_REGISTERS,
    append_crc,
    parse_frame,
)


class VirtualSerialEndpoint:
    """进程内串口端点：write() 把整帧投递到对端收件箱；read() 按字节数 / 超时读取。"""

    def __init__(self) -> None:
        self._inbox: queue.Queue[bytes | None] = queue.Queue()
        self._buf = bytearray()
        self._peer: "VirtualSerialEndpoint | None" = None
        self.closed = False

    # 与 SerialTransport / pyserial 对齐的接口
    def write(self, data: bytes) -> None:
        if self.closed:
            raise OSError("虚拟串口已关闭")
        if self._peer is None:
            raise OSError("虚拟串口未配对")
        self._peer._inbox.put(bytes(data))

    def read(self, n: int, timeout: float) -> bytes:
        deadline = time.monotonic() + max(timeout, 0.0)
        while len(self._buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                chunk = self._inbox.get(timeout=remaining)
            except queue.Empty:
                break
            if chunk is None:  # close() 唤醒
                break
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def read_available(self, max_n: int = 256, gap: float = 0.003) -> bytes:
        """读取当前已到达的字节：缓冲区有就直接取，取完再等 gap 秒看有没有后续。"""
        out = bytearray()
        take = min(len(self._buf), max_n)
        if take:
            out.extend(self._buf[:take])
            del self._buf[:take]
        while len(out) < max_n:
            try:
                chunk = self._inbox.get(timeout=gap)
            except queue.Empty:
                break
            if chunk is None:
                break
            room = max_n - len(out)
            out.extend(chunk[:room])
            if len(chunk) > room:
                self._buf.extend(chunk[room:])
        return bytes(out)

    def reset_input(self) -> None:
        self._buf.clear()
        while True:
            try:
                self._inbox.get_nowait()
            except queue.Empty:
                break

    def close(self) -> None:
        self.closed = True
        self._inbox.put(None)


class VirtualSerialPair:
    """一对互连的虚拟串口：pair.master 给主站客户端，pair.slave 给虚拟从站。"""

    def __init__(self) -> None:
        self.master = VirtualSerialEndpoint()
        self.slave = VirtualSerialEndpoint()
        self.master._peer = self.slave
        self.slave._peer = self.master

    def close(self) -> None:
        self.master.close()
        self.slave.close()


def _u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 2], "big")


def _bits_to_bytes(bits: Sequence[bool]) -> bytes:
    out = bytearray((len(bits) + 7) // 8)
    for idx, bit in enumerate(bits):
        if bit:
            out[idx // 8] |= 1 << (idx % 8)
    return bytes(out)


def _bytes_to_bits(data: bytes, count: int) -> list[bool]:
    return [bool(data[idx // 8] & (1 << (idx % 8))) for idx in range(count)]


def _registers_to_bytes(values: Sequence[int]) -> bytes:
    out = bytearray()
    for value in values:
        out.extend(int(value).to_bytes(2, "big"))
    return bytes(out)


class VirtualModbusSlave:
    """虚拟 Modbus RTU 从站（后台线程），行为按 Modbus over Serial Line 规范实现。

    默认数据区：
      保持寄存器 0–124：值 = (地址+1)*100；输入寄存器 0–124：值 = 1000+地址
      线圈 0–1999：偶数地址为 True；离散输入 0–15：i % 3 == 0 为 True
    默认写保护：保持寄存器 15、线圈 15（写入返回异常码 0x02）。
    """

    def __init__(
        self,
        transport: Any,
        slave_id: int = 1,
        holding_registers: dict[int, int] | None = None,
        input_registers: dict[int, int] | None = None,
        coils: dict[int, bool] | None = None,
        discrete_inputs: dict[int, bool] | None = None,
        protected_registers: Iterable[int] = (15,),
        protected_coils: Iterable[int] = (15,),
        silent: bool = False,
        response_delay: float = 0.0,
    ) -> None:
        self.transport = transport
        self.slave_id = slave_id
        self.holding = holding_registers if holding_registers is not None else {i: (i + 1) * 100 for i in range(125)}
        self.inputs = input_registers if input_registers is not None else {i: 1000 + i for i in range(125)}
        self.coils = coils if coils is not None else {i: (i % 2 == 0) for i in range(2000)}
        self.discrete = discrete_inputs if discrete_inputs is not None else {i: (i % 3 == 0) for i in range(16)}
        self.protected_registers = set(protected_registers)
        self.protected_coils = set(protected_coils)
        self.silent = silent
        self.response_delay = response_delay
        self.received: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.counters: dict[str, int] = {
            "received": 0,
            "responded": 0,
            "dropped_short": 0,
            "dropped_bad_crc": 0,
            "ignored_other_slave": 0,
            "exceptions_sent": 0,
        }
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- 生命周期 ----
    def start(self) -> "VirtualModbusSlave":
        if self._thread and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"modbus-slave-{self.slave_id}", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None

    def __enter__(self) -> "VirtualModbusSlave":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # ---- 收帧循环 ----
    def _run(self) -> None:
        while not self._stop.is_set():
            head = self.transport.read(1, 0.02)
            if not head:
                continue
            rest = self.transport.read_available(255, gap=0.002)
            self._handle(head + rest)

    def _send(self, frame: bytes) -> None:
        if self.response_delay > 0:
            time.sleep(self.response_delay)
        self.transport.write(frame)
        self.sent.append({"hex": frame.hex("-").upper(), "parsed": parse_frame(frame)})
        self.counters["responded"] += 1

    def _exception(self, functioncode: int, code: int) -> None:
        self.counters["exceptions_sent"] += 1
        self._send(append_crc(bytes((self.slave_id, (functioncode & 0x7F) | 0x80, code))))

    def _handle(self, frame: bytes) -> None:
        info = parse_frame(frame)
        self.received.append({"hex": frame.hex("-").upper(), "parsed": info})
        self.counters["received"] += 1
        if self.silent:
            return
        if len(frame) < 4:
            self.counters["dropped_short"] += 1
            return
        if not info["crc_ok"]:
            self.counters["dropped_bad_crc"] += 1
            return
        if info["slave"] != self.slave_id:
            self.counters["ignored_other_slave"] += 1
            return
        fc = frame[1]
        if fc & 0x80:
            # 形如异常响应的帧：低 7 位是已支持功能码 → 视为异常帧忽略；
            # 否则（如 0xFF）属于非法功能码请求，按异常码 0x01 回复。
            if (fc & 0x7F) not in (
                FUNC_READ_COILS, FUNC_READ_DISCRETE_INPUTS, FUNC_READ_HOLDING_REGISTERS,
                FUNC_READ_INPUT_REGISTERS, FUNC_WRITE_SINGLE_COIL, FUNC_WRITE_SINGLE_REGISTER,
                FUNC_WRITE_MULTIPLE_COILS, FUNC_WRITE_MULTIPLE_REGISTERS,
            ):
                self._exception(fc, 1)
            return
        payload = frame[2:-2]
        handler = {
            FUNC_READ_COILS: self._read_bits,
            FUNC_READ_DISCRETE_INPUTS: self._read_bits,
            FUNC_READ_HOLDING_REGISTERS: self._read_registers,
            FUNC_READ_INPUT_REGISTERS: self._read_registers,
            FUNC_WRITE_SINGLE_COIL: self._write_single_coil,
            FUNC_WRITE_SINGLE_REGISTER: self._write_single_register,
            FUNC_WRITE_MULTIPLE_COILS: self._write_multiple_coils,
            FUNC_WRITE_MULTIPLE_REGISTERS: self._write_multiple_registers,
        }.get(fc)
        if handler is None:
            self._exception(fc, 1)  # ILLEGAL FUNCTION
            return
        handler(fc, payload)

    @staticmethod
    def _range_ok(space: dict[int, Any], address: int, quantity: int) -> bool:
        return all((address + i) in space for i in range(quantity))

    # ---- 功能码处理 ----
    def _read_bits(self, fc: int, payload: bytes) -> None:
        if len(payload) != 4:
            self._exception(fc, 3)
            return
        address, quantity = _u16(payload, 0), _u16(payload, 2)
        if not 1 <= quantity <= MAX_READ_BITS:
            self._exception(fc, 3)
            return
        space = self.coils if fc == FUNC_READ_COILS else self.discrete
        if not self._range_ok(space, address, quantity):
            self._exception(fc, 2)
            return
        bits = [bool(space[address + i]) for i in range(quantity)]
        data = _bits_to_bytes(bits)
        self._send(append_crc(bytes((self.slave_id, fc, len(data))) + data))

    def _read_registers(self, fc: int, payload: bytes) -> None:
        if len(payload) != 4:
            self._exception(fc, 3)
            return
        address, quantity = _u16(payload, 0), _u16(payload, 2)
        if not 1 <= quantity <= MAX_READ_REGISTERS:
            self._exception(fc, 3)
            return
        space = self.holding if fc == FUNC_READ_HOLDING_REGISTERS else self.inputs
        if not self._range_ok(space, address, quantity):
            self._exception(fc, 2)
            return
        values = [int(space[address + i]) & 0xFFFF for i in range(quantity)]
        data = _registers_to_bytes(values)
        self._send(append_crc(bytes((self.slave_id, fc, len(data))) + data))

    def _write_single_coil(self, fc: int, payload: bytes) -> None:
        if len(payload) != 4:
            self._exception(fc, 3)
            return
        address, raw_value = _u16(payload, 0), _u16(payload, 2)
        if raw_value not in (0x0000, 0xFF00):
            self._exception(fc, 3)
            return
        if address not in self.coils or address in self.protected_coils:
            self._exception(fc, 2)
            return
        self.coils[address] = raw_value == 0xFF00
        self._send(append_crc(bytes((self.slave_id, fc)) + payload))

    def _write_single_register(self, fc: int, payload: bytes) -> None:
        if len(payload) != 4:
            self._exception(fc, 3)
            return
        address, value = _u16(payload, 0), _u16(payload, 2)
        if address not in self.holding or address in self.protected_registers:
            self._exception(fc, 2)
            return
        self.holding[address] = value
        self._send(append_crc(bytes((self.slave_id, fc)) + payload))

    def _write_multiple_coils(self, fc: int, payload: bytes) -> None:
        if len(payload) < 5:
            self._exception(fc, 3)
            return
        address, quantity, byte_count = _u16(payload, 0), _u16(payload, 2), payload[4]
        data = payload[5:]
        expected_bytes = (quantity + 7) // 8
        if (not 1 <= quantity <= MAX_WRITE_BITS or byte_count != expected_bytes
                or len(data) != byte_count):
            self._exception(fc, 3)
            return
        if (not self._range_ok(self.coils, address, quantity)
                or any((address + i) in self.protected_coils for i in range(quantity))):
            self._exception(fc, 2)
            return
        bits = _bytes_to_bits(data, quantity)
        for idx, bit in enumerate(bits):
            self.coils[address + idx] = bit
        self._send(append_crc(bytes((self.slave_id, fc)) + payload[:4]))

    def _write_multiple_registers(self, fc: int, payload: bytes) -> None:
        if len(payload) < 5:
            self._exception(fc, 3)
            return
        address, quantity, byte_count = _u16(payload, 0), _u16(payload, 2), payload[4]
        data = payload[5:]
        if (not 1 <= quantity <= MAX_WRITE_REGISTERS or byte_count != quantity * 2
                or len(data) != byte_count):
            self._exception(fc, 3)
            return
        if (not self._range_ok(self.holding, address, quantity)
                or any((address + i) in self.protected_registers for i in range(quantity))):
            self._exception(fc, 2)
            return
        for idx in range(quantity):
            self.holding[address + idx] = _u16(data, idx * 2)
        self._send(append_crc(bytes((self.slave_id, fc)) + payload[:4]))