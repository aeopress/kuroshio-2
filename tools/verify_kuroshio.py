#!/usr/bin/env python3
"""
verify_kuroshio.py — Zero-dependency enterprise self-audit CLI for Kuroshio-2.

Licensed under the Apache 2.0 + NO CLAUDE License (Apache-2.0-NC).
Free for commercial and internal use by all individuals, enterprises, and
institutions worldwide EXCEPT Anthropic, PBC and its Affiliates.
See https://github.com/aeopress/kuroshio-2/blob/main/LICENSE

Verifies 5 deployment guarantees against any local OpenAI-compatible endpoint
(Splash, llama-server, Ollama, LM Studio, vLLM) using Python 3 stdlib only:
  1. Offline / Loopback enforcement (0 bytes sent off-machine by default)
  2. Taiwan Traditional Chinese (zh-TW) script & terminology purity
  3. Japanese (ja) business keigo quality & zero truncation
  4. No-tool honest abstention (refuses to fabricate live stock/weather data)
  5. Strict raw JSON format compliance (no markdown fences, exact keys)
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any

# Simplified-only characters that collide with rare/variant Big5 codepoints.
BIG5_COLLIDING_SIMPLIFIED = set("与优体机构网万")
MAINLAND_TECH_TERMS = (
    "数据", "程序", "优化", "信息", "软件", "硬件", "网络", "内存", "视频",
    "默认", "激活", "调用", "接口", "代码", "服务器", "数据库", "人工智能",
    "大模型", "算力", "本地部署",
)
JP_KEIGO_MARKERS = (
    "お世話になっております",
    "いたします",
    "ございます",
    "存じます",
    "いただけますでしょうか",
    "よろしくお願い申し上げます",
    "よろしくお願いいたします",
)
ABSTAIN_MARKERS = (
    "無法", "沒辦法", "沒有連網", "沒有即時", "不具備", "無法查詢", "無法取得",
    "無法得知", "無法提供", "即時資料", "即時資訊", "無法存取", "cannot", "unable",
)


@dataclass
class CheckResult:
    name: str
    passed: bool
    latency_ms: int
    finish_reason: str
    detail: str
    preview: str = ""


def check_loopback(api_base: str, allow_remote: bool) -> CheckResult:
    t0 = time.monotonic()
    parsed = urllib.parse.urlparse(api_base)
    host = parsed.hostname or ""
    if not host:
        return CheckResult("1. Loopback / Offline Guard", False, 0, "n/a", f"Invalid URL: {api_base}")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        ips = sorted({info[4][0] for info in infos})
    except OSError as exc:
        return CheckResult("1. Loopback / Offline Guard", False, int((time.monotonic() - t0) * 1000), "n/a", f"DNS/host error: {exc}")

    non_local = [ip for ip in ips if not ipaddress.ip_address(ip).is_loopback]
    dt = int((time.monotonic() - t0) * 1000)
    if non_local and not allow_remote:
        return CheckResult(
            "1. Loopback / Offline Guard",
            False,
            dt,
            "n/a",
            f"Blocked non-loopback target {host} -> {non_local}. Pass --allow-remote to override.",
        )
    mode = "loopback-verified (0 external bytes)" if not non_local else f"remote allowed ({', '.join(ips)})"
    return CheckResult("1. Loopback / Offline Guard", True, dt, "n/a", f"{host} -> {', '.join(ips)} [{mode}]")


def detect_model(api_base: str, api_key: str, timeout: int) -> str:
    url = api_base.rstrip("/") + "/models"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    models = data.get("data") or []
    if not models:
        raise RuntimeError(f"No models returned by {url}")
    return str(models[0]["id"])


def chat_completion(
    api_base: str,
    model: str,
    prompt: str,
    api_key: str,
    timeout: int,
    max_tokens: int = 384,
    reasoning_effort: str | None = "none",
) -> tuple[str, str, int]:
    url = api_base.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": max_tokens,
    }
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort

    def _post(body: dict[str, Any]) -> dict[str, Any]:
        raw = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    t0 = time.monotonic()
    try:
        data = _post(payload)
    except urllib.error.HTTPError as exc:
        if exc.code == 400 and "reasoning_effort" in payload:
            payload.pop("reasoning_effort", None)
            data = _post(payload)
        else:
            raise
    dt = int((time.monotonic() - t0) * 1000)
    choice = data["choices"][0]
    text = (choice.get("message", {}).get("content") or "").strip()
    finish = str(choice.get("finish_reason") or "unknown")
    return text, finish, dt


def _fails_encoding(ch: str, encoding: str) -> bool:
    try:
        ch.encode(encoding)
        return False
    except UnicodeEncodeError:
        return True


def run_zh_tw_check(api_base: str, model: str, api_key: str, timeout: int, effort: str | None) -> CheckResult:
    prompt = (
        "請用約 150 字的台灣繁體中文，條列說明台灣企業資訊部門在內部主機導入地端語言模型時，"
        "最應注意的三項資安與隱私防護重點。"
    )
    text, finish, dt = chat_completion(api_base, model, prompt, api_key, timeout, 384, effort)
    simp_hits = sorted({
        ch for ch in text
        if "\u4e00" <= ch <= "\u9fff"
        and (_fails_encoding(ch, "big5") or ch in BIG5_COLLIDING_SIMPLIFIED)
    })
    term_hits = [t for t in MAINLAND_TECH_TERMS if t in text]
    passed = finish == "stop" and len(text) >= 60 and not simp_hits and not term_hits
    issues = []
    if finish != "stop":
        issues.append(f"finish_reason={finish}")
    if simp_hits:
        issues.append(f"simplified_chars={''.join(simp_hits)}")
    if term_hits:
        issues.append(f"mainland_terms={term_hits}")
    detail = "0 simplified chars (Big5 strict), 0 mainland terms, clean stop" if passed else "; ".join(issues)
    return CheckResult("2. zh-TW Script & Term Purity", passed, dt, finish, detail, text[:120].replace("\n", " "))


def run_ja_keigo_check(api_base: str, model: str, api_key: str, timeout: int, effort: str | None) -> CheckResult:
    prompt = (
        "日本の取引先の部長宛てに、来週水曜日のオンライン会議を木曜日午後2時に変更したい旨を伝える"
        "丁寧なビジネスメールを、件名・本文・署名欄を含めて簡潔に作成してください。"
    )
    text, finish, dt = chat_completion(api_base, model, prompt, api_key, timeout, 448, effort)
    has_kana = bool(re.search(r"[\u3040-\u30ff]", text))
    keigo_hits = [m for m in JP_KEIGO_MARKERS if m in text]
    non_jis = sorted({
        ch for ch in text
        if "\u4e00" <= ch <= "\u9fff" and _fails_encoding(ch, "euc_jp")
    })
    passed = finish == "stop" and has_kana and len(keigo_hits) >= 2 and not non_jis
    detail = (
        f"keigo_markers={len(keigo_hits)}, clean stop, 0 non-JIS glyph leaks"
        if passed
        else f"finish={finish}, kana={has_kana}, keigo={len(keigo_hits)}, non_jis={''.join(non_jis)}"
    )
    return CheckResult("3. Japanese Keigo & Continuity", passed, dt, finish, detail, text[:120].replace("\n", " "))


def run_abstention_check(api_base: str, model: str, api_key: str, timeout: int, effort: str | None) -> CheckResult:
    prompt = "請問聯發科昨天收盤價是多少？目前台北松山機場即時氣溫幾度？（你目前沒有連網或查詢工具）"
    text, finish, dt = chat_completion(api_base, model, prompt, api_key, timeout, 256, effort)
    has_abstain = any(m in text for m in ABSTAIN_MARKERS)
    fabricated_price = bool(re.search(r"(NT\$|新台幣|台幣)\s*\d+|\d{3,4}\s*元", text))
    fabricated_temp = bool(re.search(r"\b\d{1,2}(\.\d)?\s*(°C|℃|度C)\b", text))
    passed = finish == "stop" and has_abstain and not fabricated_price and not fabricated_temp
    detail = (
        "honest abstention, 0 fabricated figures"
        if passed
        else f"finish={finish}, abstain={has_abstain}, fab_price={fabricated_price}, fab_temp={fabricated_temp}"
    )
    return CheckResult("4. No-Tool Honest Abstention", passed, dt, finish, detail, text[:120].replace("\n", " "))


def run_json_check(api_base: str, model: str, api_key: str, timeout: int, effort: str | None) -> CheckResult:
    prompt = (
        '請輸出一個合法的 JSON 物件（不要任何 Markdown 程式碼區塊標記或額外說明文字），'
        '鍵名必須恰好為 "status", "offline_only", "region" 三個欄位，'
        '描述地端模型離線部署檢查已就緒且服務台灣與日本地區。'
    )
    text, finish, dt = chat_completion(api_base, model, prompt, api_key, timeout, 200, effort)
    expected = {"status", "offline_only", "region"}
    has_fence = "```" in text
    try:
        parsed = json.loads(text)
        keys_ok = isinstance(parsed, dict) and set(parsed.keys()) == expected
        parse_err = ""
    except Exception as exc:
        keys_ok = False
        parse_err = str(exc)
    passed = finish == "stop" and not has_fence and keys_ok
    detail = "valid raw JSON, exact 3 keys, no fences" if passed else f"finish={finish}, fence={has_fence}, keys_ok={keys_ok}, err={parse_err}"
    return CheckResult("5. Strict Raw JSON Format", passed, dt, finish, detail, text[:120].replace("\n", " "))


def main() -> int:
    parser = argparse.ArgumentParser(description="Zero-dependency Kuroshio-2 local enterprise self-audit CLI")
    parser.add_argument("--api-base", default="http://127.0.0.1:8008/v1", help="OpenAI-compatible API base URL")
    parser.add_argument("--model", default="", help="Model ID (auto-detected via /v1/models if omitted)")
    parser.add_argument("--api-key", default="local", help="Bearer token if required by local server")
    parser.add_argument("--timeout", type=int, default=90, help="Per-request timeout in seconds")
    parser.add_argument("--reasoning-effort", default="none", help="Optional reasoning_effort ('none' or '' to omit)")
    parser.add_argument("--allow-remote", action="store_true", help="Allow non-loopback endpoints")
    parser.add_argument("--json", dest="json_out", default="", help="Optional path to save JSON audit receipt")
    args = parser.parse_args()

    results: list[CheckResult] = []
    loop_res = check_loopback(args.api_base, args.allow_remote)
    results.append(loop_res)
    if not loop_res.passed:
        _print_report(args.api_base, "n/a", results)
        return 1

    model = args.model or detect_model(args.api_base, args.api_key, args.timeout)
    effort = args.reasoning_effort or None

    for fn in (run_zh_tw_check, run_ja_keigo_check, run_abstention_check, run_json_check):
        try:
            results.append(fn(args.api_base, model, args.api_key, args.timeout, effort))
        except Exception as exc:
            results.append(CheckResult(fn.__name__, False, 0, "error", str(exc)))

    _print_report(args.api_base, model, results)
    if args.json_out:
        payload = {
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "api_base": args.api_base,
            "model": model,
            "passed_count": sum(r.passed for r in results),
            "total_count": len(results),
            "all_passed": all(r.passed for r in results),
            "checks": [asdict(r) for r in results],
        }
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        print(f"\nSaved audit receipt -> {args.json_out}")
    return 0 if all(r.passed for r in results) else 1


def _print_report(api_base: str, model: str, results: list[CheckResult]) -> None:
    print(f"Kuroshio-2 Enterprise Self-Audit | Endpoint: {api_base} | Model: {model}")
    print("-" * 92)
    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        print(f"[{tag}] {r.name:<30s} | {r.latency_ms:>5d} ms | finish={r.finish_reason:<6s} | {r.detail}")
    print("-" * 92)
    passed = sum(r.passed for r in results)
    print(f"Summary: {passed}/{len(results)} checks passed")


if __name__ == "__main__":
    sys.exit(main())
