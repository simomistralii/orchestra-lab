"""EVM pieces for the demo: a few opcodes, one contract, keccak-256, addresses.

The demo needs a contract that moves ether inside a call (an *internal*
transfer, which only call traces show) and emits an ERC-20 ``Transfer`` event,
so that one transaction exercises every kind of transfer indexer-lab stores
except NFTs. Compiling Solidity would add a compiler to the toolchain; the
contract is small enough to assemble from opcodes, and the tests run it against
a tiny interpreter of exactly those opcodes.
"""

from __future__ import annotations

import os
from collections.abc import Sequence

from registrylab.keccak import keccak_256 as keccak256

OPCODES: dict[str, int] = {
    "STOP": 0x00,
    "ISZERO": 0x15,
    "CALLER": 0x33,
    "CALLVALUE": 0x34,
    "CALLDATALOAD": 0x35,
    "CODECOPY": 0x39,
    "MSTORE": 0x52,
    "JUMPI": 0x57,
    "GAS": 0x5A,
    "JUMPDEST": 0x5B,
    "PUSH0": 0x5F,
    "DUP1": 0x80,
    "DUP2": 0x81,
    "LOG3": 0xA3,
    "CALL": 0xF1,
    "RETURN": 0xF3,
    "REVERT": 0xFD,
}

#: keccak256("Transfer(address,address,uint256)"): topic 0 of ERC-20 and ERC-721 transfers.
TRANSFER_TOPIC = "0x" + keccak256(b"Transfer(address,address,uint256)").hex()


def assemble(program: Sequence[str | int | bytes]) -> bytes:
    """Opcode names, ``("label")`` markers as ``":name"``, ``"@name"`` for a label's
    address (pushed as two bytes), and ints/bytes for pushes (smallest PUSH)."""
    labels: dict[str, int] = {}
    pc = 0
    for item in program:  # first pass: label addresses
        if isinstance(item, str) and item.startswith(":"):
            labels[item[1:]] = pc
        elif isinstance(item, str) and item.startswith("@"):
            pc += 3
        elif isinstance(item, str):
            pc += 1
        else:
            pc += 1 + len(_push_bytes(item))
    out = bytearray()
    for item in program:
        if isinstance(item, str) and item.startswith(":"):
            out.append(OPCODES["JUMPDEST"])
        elif isinstance(item, str) and item.startswith("@"):
            out += bytes([0x61]) + labels[item[1:]].to_bytes(2, "big")
        elif isinstance(item, str):
            out.append(OPCODES[item])
        else:
            data = _push_bytes(item)
            out += bytes([0x5F + len(data)]) + data
    return bytes(out)


def _push_bytes(value: int | bytes) -> bytes:
    if isinstance(value, bytes):
        data = value
    else:
        if value < 0:
            raise ValueError("cannot push a negative number")
        data = value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")
    if not 1 <= len(data) <= 32:
        raise ValueError("a push takes 1 to 32 bytes")
    return data


#: Called with calldata ``to (32 bytes) || amount (32 bytes)``:
#: forwards any ether sent with the call to ``to`` (an internal transfer) and
#: emits ``Transfer(caller, to, amount)`` from this contract (an ERC-20 transfer
#: as an indexer sees it). Reverts if forwarding fails.
DEMO_RUNTIME = assemble(
    [
        "CALLVALUE", "ISZERO", "@log", "JUMPI",
        # call(gas, to, value, 0, 0, 0, 0)
        "PUSH0", "PUSH0", "PUSH0", "PUSH0", "CALLVALUE", "PUSH0", "CALLDATALOAD", "GAS", "CALL",
        "@log", "JUMPI",
        "PUSH0", "PUSH0", "REVERT",
        ":log",
        # mstore(0, amount); log3(0, 32, TRANSFER, caller, to)
        32, "CALLDATALOAD", "PUSH0", "MSTORE",
        "PUSH0", "CALLDATALOAD", "CALLER", bytes.fromhex(TRANSFER_TOPIC[2:]), 32, "PUSH0", "LOG3",
        "STOP",
    ]
)  # fmt: skip


def deployment(runtime: bytes) -> bytes:
    """Init code that returns ``runtime`` as the contract's code."""
    size = len(runtime)
    for header_len in range(8, 16):
        header = assemble([size, "DUP1", header_len, "PUSH0", "CODECOPY", "PUSH0", "RETURN"])
        if len(header) == header_len:
            return header + runtime
    raise AssertionError("unreachable: the header is at most 12 bytes")


def demo_call_data(to: str, amount: int) -> str:
    return "0x" + bytes.fromhex(to[2:]).rjust(32, b"\0").hex() + amount.to_bytes(32, "big").hex()


def random_address() -> str:
    """A fresh address nobody holds a key for; fine as a recipient in a demo."""
    return to_checksum("0x" + os.urandom(20).hex())


def to_checksum(address: str) -> str:
    """EIP-55 mixed-case checksum."""
    lower = address.lower().removeprefix("0x")
    digest = keccak256(lower.encode()).hex()
    return "0x" + "".join(c.upper() if int(d, 16) >= 8 else c for c, d in zip(lower, digest))
