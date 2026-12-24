#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
开放引力 OPC 盐城站 —— 最小模型接入 + 确定性规则校验脚手架（仅用 Python 标准库）

两条严格区分的路径：
1) models / chat：通过 OpenAI 兼容推理网关做真实模型调用，只把“脱敏元数据”
   （时间、模型、用途、HTTP 状态、耗时、token 用量、输入字符数）追加到
   logs/model_calls.jsonl，作为“平台模型成功调用记录”的原始素材。
   —— 不记录对话正文与 API Key。
2) selftest / rulecheck：本地确定性规则校验（数字/单位、约定术语），
   输出明确标注 LOCAL_RULE_ONLY、model_called=false，
   不得冒充“已通过社区平台调用模型”的证据。

注意：盐城 OPC 社区的网关地址/模型/Key 以赛事群或社区后台为准；
公共 https://opencsg.com/aigateway/v1 与盐城社区网关是否同一套、
其调用是否满足赛事硬约束，请向运营书面确认。
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib import request, error

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(HERE, "logs")
LOG_FILE = os.path.join(LOG_DIR, "model_calls.jsonl")


def load_dotenv():
    """从脚本同目录 .env 读取 KEY=VALUE；不覆盖已存在的环境变量。"""
    path = os.path.join(HERE, ".env")
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def log_event(rec):
    os.makedirs(LOG_DIR, exist_ok=True)
    rec.setdefault("ts", now_iso())
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def require_config():
    base = os.environ.get("OPC_API_BASE", "").rstrip("/")
    key = os.environ.get("OPC_API_KEY", "")
    model = os.environ.get("OPC_MODEL", "")
    missing = [
        n for n, v in [
            ("OPC_API_BASE", base),
            ("OPC_API_KEY", key),
            ("OPC_MODEL", model),
        ] if not v
    ]
    if missing:
        sys.exit(
            "缺少环境变量: " + ", ".join(missing)
            + "。请复制 .env.example 为 .env 并填写（不要把真实 Key 提交/外发）。"
        )
    return base, key, model


def http_json(method, url, key, payload=None, timeout=90):
    data = None
    headers = {
        "Authorization": "Bearer " + key,
        "Accept": "application/json",
    }
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = request.Request(url, data=data, headers=headers, method=method)
    t0 = time.time()
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(body) if body else {}), int((time.time() - t0) * 1000)
    except error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:800]
        try:
            parsed = json.loads(detail)
        except Exception:
            parsed = {"raw": detail}
        return e.code, parsed, int((time.time() - t0) * 1000)
    except Exception as e:  # 网络/DNS/超时等
        return -1, {"error": type(e).__name__ + ": " + str(e)}, int((time.time() - t0) * 1000)


def cmd_models(_args):
    base, key, _ = require_config()
    status, body, ms = http_json("GET", base + "/models", key)
    log_event({"mode": "gateway", "op": "list_models",
              "http_status": status, "latency_ms": ms})
    print(json.dumps(body, ensure_ascii=False, indent=2)[:8000])
    if status != 200:
        sys.exit(1)


def cmd_chat(args):
    base, key, model = require_config()
    user = args.user or ""
    if args.input_file:
        with open(args.input_file, "r", encoding="utf-8") as f:
            file_text = f.read()
        user = (user + "\n\n" + file_text) if user else file_text
    if not user.strip():
        sys.exit("请用 --user 或 --input-file 提供输入内容。")

    messages = []
    if args.system:
        messages.append({"role": "system", "content": args.system})
    messages.append({"role": "user", "content": user})
    payload = {
        "model": model,
        "messages": messages,
        "temperature": args.temperature,
    }
    status, body, ms = http_json(
        "POST", base + "/chat/completions", key, payload, timeout=args.timeout
    )
    usage = body.get("usage", {}) if isinstance(body, dict) else {}
    err = None
    if status != 200:
        err = json.dumps(body.get("error", body), ensure_ascii=False)[:200]

    # 仅记录元数据；不记录 prompt/response 正文，避免未脱敏数据落盘
    log_event({
        "mode": "gateway",
        "op": "chat",
        "purpose": args.purpose or "unspecified",
        "model": model,
        "http_status": status,
        "latency_ms": ms,
        "input_chars": len(user),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "error": err,
    })

    if status == 200:
        try:
            print(body["choices"][0]["message"]["content"])
        except Exception:
            print(json.dumps(body, ensure_ascii=False, indent=2)[:8000])
        print("\n[OK] 已追加脱敏调用元数据: " + LOG_FILE)
    else:
        print("[FAIL] 调用未成功（不会生成成功证据）:")
        print(json.dumps(body, ensure_ascii=False)[:1500])
        if status == 429:
            print("提示: 429/限流/额度问题应按官方降级策略处理，不得伪造成功记录。")
        sys.exit(1)


# 数字 + 常见制造/贸易单位（演示用，可按语料扩充）
NUM_UNIT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(%|mm|cm|m|kg|g|℃|°C|V|A|Nm|N·m|MPa|kPa|bar|개|원|\$|€)?",
    re.IGNORECASE,
)


def extract_numbers(text):
    result = []
    for m in NUM_UNIT.finditer(text):
        raw = m.group(1).replace(",", ".")
        try:
            val = float(raw)
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        result.append((val, unit))
    return result


def cmd_rulecheck(args):
    with open(args.source, "r", encoding="utf-8") as f:
        src = f.read()
    with open(args.target, "r", encoding="utf-8") as f:
        tgt = f.read()

    issues = []
    ns, nt = extract_numbers(src), extract_numbers(tgt)
    missing = [x for x in ns if x not in nt]
    extra = [x for x in nt if x not in ns]
    if missing or extra:
        issues.append({
            "type": "number_unit_mismatch",
            "source_only": missing,
            "target_only": extra,
            "hint": "数字/单位不一致或遗漏，需人工确认（规则层，非模型判断）。",
        })

    terms = {}
    if args.terms and os.path.exists(args.terms):
        with open(args.terms, "r", encoding="utf-8") as f:
            terms = json.load(f)
    for src_term, expected_tgt in terms.items():
        if src_term in src and expected_tgt not in tgt:
            issues.append({
                "type": "term_missing",
                "source_term": src_term,
                "expected_target": expected_tgt,
                "hint": "源文出现约定术语，但目标文未使用对应译法。",
            })

    result = {
        "mode": "LOCAL_RULE_ONLY",
        "model_called": False,
        "note": "本地确定性校验；不是开放盐城 OPC 社区平台模型调用证据。",
        "source": os.path.basename(args.source),
        "target": os.path.basename(args.target),
        "issue_count": len(issues),
        "issues": issues,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if issues and args.strict:
        return 1
    return 0


def cmd_selftest(_args):
    src = os.path.join(HERE, "sample_zh.txt")
    tgt = os.path.join(HERE, "sample_ko.txt")
    terms = os.path.join(HERE, "terms.json")
    if not os.path.exists(src):
        with open(src, "w", encoding="utf-8") as f:
            f.write("拧紧螺栓至 12 Nm，检查间隙 0.5 mm，合格率 98%。")
        with open(tgt, "w", encoding="utf-8") as f:
            f.write("볼트를 10 Nm로 조이고 간극 0.5 mm, 합격률 98%를 확인한다.")
        with open(terms, "w", encoding="utf-8") as f:
            json.dump({"螺栓": "볼트", "间隙": "간극"}, f, ensure_ascii=False, indent=2)
        print("已生成内置样例 sample_zh.txt / sample_ko.txt / terms.json")

    print("== 本地规则层自检（不调用模型） ==")
    rc = cmd_rulecheck(argparse.Namespace(
        source=src, target=tgt, terms=terms, strict=False
    ))
    print("\n下一步：在 .env 配置盐城/社区网关后运行：")
    print("  python opc_client.py models")
    print("  python opc_client.py chat --purpose '差异归纳' --user '把下面两段文档的变更点列成清单：...'")
    return rc


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="OPC 盐城站最小模型接入脚手架")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("models", help="查询网关可用模型（GET /models）").set_defaults(func=cmd_models)

    p_chat = sub.add_parser("chat", help="发起一次 chat/completions 调用并记录脱敏元数据")
    p_chat.add_argument("--user", help="用户提示词")
    p_chat.add_argument("--input-file", help="从文件读取待处理文本")
    p_chat.add_argument("--system", help="系统提示词")
    p_chat.add_argument("--purpose", help="调用用途（如 差异归纳/术语对齐/韩文listing），写入日志")
    p_chat.add_argument("--model", help="临时覆盖 OPC_MODEL")
    p_chat.add_argument("--temperature", type=float, default=0.2)
    p_chat.add_argument("--timeout", type=int, default=90)
    p_chat.set_defaults(func=cmd_chat)

    p_rule = sub.add_parser("rulecheck", help="本地数字/单位与术语一致性校验（0 模型调用）")
    p_rule.add_argument("--source", required=True)
    p_rule.add_argument("--target", required=True)
    p_rule.add_argument("--terms", help="术语 JSON，如 {\"螺栓\":\"볼트\"}")
    p_rule.add_argument("--strict", action="store_true", help="发现问题时以非零码退出")
    p_rule.set_defaults(func=cmd_rulecheck)

    sub.add_parser("selftest", help="用内置样例验证规则层").set_defaults(func=cmd_selftest)

    args = parser.parse_args()
    if getattr(args, "model", None):
        os.environ["OPC_MODEL"] = args.model
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
