#!/usr/bin/env python3
"""Chunked eth_getLogs against drpc.org (10k block/call free-tier limit) with fallback."""
import sys, json, subprocess
from Crypto.Hash import keccak

def topic0(sig):
    k = keccak.new(digest_bits=256)
    k.update(sig.encode())
    return "0x" + k.hexdigest()

URLS = ["https://bsc.drpc.org", "https://bsc-rpc.publicnode.com"]

def rpc(url, method, params, timeout=20):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    p = subprocess.run(["curl","-s","--max-time",str(timeout),"-X","POST",url,
                         "-H","Content-Type: application/json","-d", json.dumps(payload)],
                        capture_output=True, text=True)
    return json.loads(p.stdout)

def get_logs_chunked(address, from_block, to_block, chunk=9500, topics=None):
    all_logs = []
    b = from_block
    while b <= to_block:
        end = min(b + chunk - 1, to_block)
        filt = {"address": address, "fromBlock": hex(b), "toBlock": hex(end)}
        if topics:
            filt["topics"] = topics
        got = False
        for url in URLS:
            d = rpc(url, "eth_getLogs", [filt])
            if "result" in d:
                all_logs.extend(d["result"])
                got = True
                break
        if not got:
            print(f"FAILED chunk {b}-{end}: {d}", file=sys.stderr)
        b = end + 1
    return all_logs

def get_block_timestamp(blocknum_hex, cache={}):
    if blocknum_hex in cache:
        return cache[blocknum_hex]
    for url in URLS:
        d = rpc(url, "eth_getBlockByNumber", [blocknum_hex, False])
        if "result" in d and d["result"]:
            ts = int(d["result"]["timestamp"], 16)
            cache[blocknum_hex] = ts
            return ts
    return None

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("address")
    ap.add_argument("--from-block", type=int, required=True)
    ap.add_argument("--to-block", default="latest")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    to_block = args.to_block
    if to_block == "latest":
        d = rpc(URLS[0], "eth_blockNumber", [])
        to_block = int(d["result"], 16)
    else:
        to_block = int(to_block)

    logs = get_logs_chunked(args.address, args.from_block, to_block)
    print(f"fetched {len(logs)} logs from block {args.from_block} to {to_block}", file=sys.stderr)
    json.dump(logs, open(args.out, "w"), indent=2)
