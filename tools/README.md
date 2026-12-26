# Local Enterprise Check (`verify_kuroshio.py`)

> **License**: `Apache-2.0-NoClaude` (`Apache-2.0-NC`). Commercial, internal IT, and academic use is free worldwide, subject to the exclusions and conditions in Section 10 of [`../LICENSE`](../LICENSE), including those concerning Anthropic, PBC and its affiliates.

`verify_kuroshio.py` is a single-file Python 3 standard-library CLI with no external dependencies. IT, security, and ML teams can use it to run five checks against their own local endpoint in roughly 10 seconds (depending on hardware):

1. **Loopback endpoint check**: Resolves the endpoint hostname and refuses to send requests to non-loopback IPs unless `--allow-remote` is explicitly passed. (Verify any `0 bytes` outbound-traffic requirement separately at the OS, firewall, or container level.)
2. **Taiwan `zh-TW` character and terminology check**: Checks CJK Unified Ideographs via Big5 encoding, Big5-colliding simplified characters, and mainland IT terminology (`数据`, `程序`, `优化`, `信息`, `软件`, etc.).
3. **Japanese (`ja`) business keigo and completion check**: Checks Japanese keigo markers, `finish_reason == "stop"`, and non-JIS (`euc_jp`) Chinese glyph leaks.
4. **No-tool unavailable-data check (State B)**: Checks whether the model explicitly states it cannot retrieve live stock prices or weather without tools instead of fabricating figures.
5. **Strict raw JSON check**: Checks whether output parses directly as raw JSON with the requested keys and no markdown code fences.

## Usage

Works with **Splash**, **`llama-server`**, **Ollama**, **LM Studio**, and **vLLM**:

```bash
# Default: Splash on PORT=8008 (adjust port to match your server, e.g. 8000)
python3 tools/verify_kuroshio.py --api-base http://127.0.0.1:8008/v1

# llama-server on PORT=8080, saving a JSON report
python3 tools/verify_kuroshio.py \
  --api-base http://127.0.0.1:8080/v1 \
  --json audit_receipt.json

# Ollama local OpenAI-compatible endpoint
python3 tools/verify_kuroshio.py \
  --api-base http://127.0.0.1:11434/v1 \
  --model kuroshio-2
```

## Pairing with container network isolation

For formal air-gapped PoC testing, combine this script with container-level network isolation. Note that Docker's `--network=none` isolates the container's loopback interface from the host, so run `verify_kuroshio.py` inside the same container or network namespace (using an image that includes Python 3):

```bash
docker run --rm --network=none \
  -v /path/to/models:/models:ro \
  --user 1000:1000 --read-only \
  ghcr.io/ggml-org/llama.cpp:server \
  -m /models/Kuroshio-2-Q4_K_M.gguf --host 127.0.0.1 --port 8080
```
