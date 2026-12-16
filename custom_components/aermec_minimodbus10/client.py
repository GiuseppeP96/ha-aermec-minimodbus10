"""Modbus client factory shared by the setup and the config flow."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
from pymodbus.framer import FramerType


def make_client(data: Mapping[str, Any]) -> AsyncModbusSerialClient | AsyncModbusTcpClient:
    """Build a client for the given configuration; retries are disabled on purpose."""
    if data["transport"] == "serial":
        return AsyncModbusSerialClient(
            port=data["serial_port"], baudrate=data["baudrate"],
            bytesize=8, parity="N", stopbits=1, timeout=3, retries=0,
        )
    kwargs: dict[str, Any] = {
        "host": data["host"], "port": data["port"], "timeout": 3, "retries": 0,
    }
    if data["transport"] == "rtu_tcp":
        kwargs["framer"] = FramerType.RTU
    return AsyncModbusTcpClient(**kwargs)
