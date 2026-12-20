"""The demo contract, run on a tiny interpreter of exactly the opcodes it uses."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from orchestralab import evm

MASK = 2**256 - 1


@dataclass
class Run:
    calls: list[tuple[int, int]] = field(default_factory=list)  # (to, value)
    logs: list[tuple[list[int], bytes]] = field(default_factory=list)
    reverted: bool = False
    returned: bytes | None = None


def execute(code: bytes, calldata: bytes, value: int, caller: int, call_ok: bool = True) -> Run:
    stack: list[int] = []
    memory = bytearray(64)
    run = Run()
    pc = 0
    ops = {v: k for k, v in evm.OPCODES.items()}

    def word(offset: int) -> int:
        return int.from_bytes(calldata[offset : offset + 32].ljust(32, b"\0"), "big")

    while pc < len(code):
        op = code[pc]
        if 0x60 <= op <= 0x7F:
            n = op - 0x5F
            stack.append(int.from_bytes(code[pc + 1 : pc + 1 + n], "big"))
            pc += 1 + n
            continue
        name = ops[op]
        pc += 1
        if name == "STOP":
            return run
        if name == "ISZERO":
            stack.append(int(stack.pop() == 0))
        elif name == "CALLER":
            stack.append(caller)
        elif name == "CALLVALUE":
            stack.append(value)
        elif name == "CALLDATALOAD":
            stack.append(word(stack.pop()))
        elif name == "PUSH0":
            stack.append(0)
        elif name == "GAS":
            stack.append(1_000_000)
        elif name == "DUP1":
            stack.append(stack[-1])
        elif name == "JUMPDEST":
            pass
        elif name == "JUMPI":
            dest, cond = stack.pop(), stack.pop()
            if cond:
                assert code[dest] == evm.OPCODES["JUMPDEST"], "jump to a non-JUMPDEST"
                pc = dest
        elif name == "MSTORE":
            offset, val = stack.pop(), stack.pop()
            memory[offset : offset + 32] = (val & MASK).to_bytes(32, "big")
        elif name == "CALL":
            _gas, to, val, *_rest = (stack.pop() for _ in range(7))
            run.calls.append((to & (2**160 - 1), val))
            stack.append(int(call_ok))
        elif name == "LOG3":
            offset, size = stack.pop(), stack.pop()
            topics = [stack.pop() for _ in range(3)]
            run.logs.append((topics, bytes(memory[offset : offset + size])))
        elif name == "REVERT":
            run.reverted = True
            return run
        elif name == "CODECOPY":
            dest, src, size = stack.pop(), stack.pop(), stack.pop()
            memory[dest : dest + size] = code[src : src + size].ljust(size, b"\0")
        elif name == "RETURN":
            offset, size = stack.pop(), stack.pop()
            run.returned = bytes(memory[offset : offset + size])
            return run
        else:  # pragma: no cover
            raise AssertionError(f"unexpected opcode {name}")
    return run


BOB = 0x00000000000000000000000000000000000B0B00
ALICE = 0x0000000000000000000000000000000000A11CE0


def test_deployment_returns_the_runtime_code() -> None:
    init = evm.deployment(evm.DEMO_RUNTIME)
    run = execute(init, b"", 0, ALICE)
    assert run.returned == evm.DEMO_RUNTIME


def test_a_call_with_ether_forwards_it_and_logs_a_transfer() -> None:
    data = bytes.fromhex(evm.demo_call_data(f"0x{BOB:040x}", 1000)[2:])
    run = execute(evm.DEMO_RUNTIME, data, 25 * 10**16, ALICE)
    assert run.calls == [(BOB, 25 * 10**16)]
    assert run.logs == [([int(evm.TRANSFER_TOPIC, 16), ALICE, BOB], (1000).to_bytes(32, "big"))]
    assert not run.reverted


def test_a_call_without_ether_only_logs() -> None:
    data = bytes.fromhex(evm.demo_call_data(f"0x{BOB:040x}", 7)[2:])
    run = execute(evm.DEMO_RUNTIME, data, 0, ALICE)
    assert run.calls == []
    assert run.logs == [([int(evm.TRANSFER_TOPIC, 16), ALICE, BOB], (7).to_bytes(32, "big"))]


def test_a_failed_forward_reverts_and_logs_nothing() -> None:
    data = bytes.fromhex(evm.demo_call_data(f"0x{BOB:040x}", 7)[2:])
    run = execute(evm.DEMO_RUNTIME, data, 5, ALICE, call_ok=False)
    assert run.reverted and run.logs == []


def test_transfer_topic_is_the_erc20_one() -> None:
    assert evm.TRANSFER_TOPIC == "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def test_assembler_pushes_the_smallest_width_and_resolves_labels() -> None:
    assert evm.assemble([0]) == bytes([0x60, 0x00])
    assert evm.assemble([0x1234]) == bytes([0x61, 0x12, 0x34])
    assert evm.assemble([b"\x00\x01"]) == bytes([0x61, 0x00, 0x01])
    code = evm.assemble(["@end", "JUMPI", ":end", "STOP"])
    assert code == bytes([0x61, 0x00, 0x04, 0x57, 0x5B, 0x00])
    with pytest.raises(ValueError):
        evm.assemble([-1])
    with pytest.raises(ValueError):
        evm.assemble([b"\0" * 33])


@pytest.mark.parametrize(
    "address",
    [
        # EIP-55's own examples
        "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed",
        "0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359",
        "0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB",
        "0xD1220A0cf47c7B9Be7A2E6BA89F429762e7b9aDb",
    ],
)
def test_checksum_matches_eip55(address: str) -> None:
    assert evm.to_checksum(address.lower()) == address


def test_random_addresses_are_checksummed_and_distinct() -> None:
    a, b = evm.random_address(), evm.random_address()
    assert a != b and evm.to_checksum(a) == a and len(a) == 42
