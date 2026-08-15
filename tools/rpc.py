#!/usr/bin/env python3
"""BSC RPC helper: keccak selectors, eth_call, eth_getStorageAt, eth_getCode, decode basics."""
import sys, json, subprocess
from Crypto.Hash import keccak

RPC_URLS = [
    "https://bsc-rpc.publicnode.com",
    "https://bsc-dataseed.binance.org",
    "https://bsc-dataseed1.defibit.io",
    "https://1rpc.io/bnb",
]

def selector(sig):
    k = keccak.new(digest_bits=256)
    k.update(sig.encode())
    return "0x" + k.hexdigest()[:8]

def _post(url, payload, timeout=15):
    p = subprocess.run(
        ["curl", "-s", "--max-time", str(timeout), "-X", "POST", url,
         "-H", "Content-Type: application/json", "-d", json.dumps(payload)],
        capture_output=True, text=True
    )
    return p.stdout

def rpc_call(method, params):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    last_err = None
    for url in RPC_URLS:
        try:
            out = _post(url, payload)
            d = json.loads(out)
            if "error" in d:
                last_err = d["error"]
                continue
            return d.get("result")
        except Exception as e:
            last_err = str(e)
            continue
    raise RuntimeError(f"all RPC endpoints failed: {last_err}")

def eth_call(to, data, tag="latest"):
    return rpc_call("eth_call", [{"to": to, "data": data}, tag])

def eth_getStorageAt(addr, slot, tag="latest"):
    return rpc_call("eth_getStorageAt", [addr, slot, tag])

def eth_getCode(addr, tag="latest"):
    return rpc_call("eth_getCode", [addr, tag])

def eth_getBalance(addr, tag="latest"):
    return rpc_call("eth_getBalance", [addr, tag])

def call_fn(to, sig, args_hex=""):
    sel = selector(sig)
    data = sel + args_hex
    res = eth_call(to, data)
    return res

def decode_address(hexword):
    if not hexword or hexword == "0x":
        return "0x0000000000000000000000000000000000000000"
    h = hexword[2:] if hexword.startswith("0x") else hexword
    h = h.rjust(64, "0")
    return "0x" + h[-40:]

def decode_uint(hexword):
    if not hexword or hexword == "0x":
        return 0
    return int(hexword, 16)

def decode_string(hexword):
    # ABI-encoded dynamic string return: offset(32) + length(32) + data
    h = hexword[2:] if hexword.startswith("0x") else hexword
    if len(h) < 128:
        return ""
    length = int(h[64:128], 16)
    data_hex = h[128:128 + length*2]
    try:
        return bytes.fromhex(data_hex).decode('utf-8', errors='replace')
    except Exception:
        return "<decode error>"

EIP1967_IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
EIP1967_ADMIN_SLOT = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
EIP1967_BEACON_SLOT = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"

def pad_addr(addr):
    return addr[2:].rjust(64, "0").lower()

def pad_uint(n):
    return hex(n)[2:].rjust(64, "0")

if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "selector":
        print(selector(sys.argv[2]))
    elif cmd == "call":
        to, sig = sys.argv[2], sys.argv[3]
        args_hex = sys.argv[4] if len(sys.argv) > 4 else ""
        print(call_fn(to, sig, args_hex))
    elif cmd == "code":
        print(eth_getCode(sys.argv[2]))
    elif cmd == "storage":
        print(eth_getStorageAt(sys.argv[2], sys.argv[3]))
    elif cmd == "balance":
        print(eth_getBalance(sys.argv[2]))
