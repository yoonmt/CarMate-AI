"""CN7 Qwen CPU execution guard extracted from the local research implementation."""
import json, os, subprocess, tempfile, time
from pathlib import Path

import psutil

FLOOR=3*2**30
MODELS=(
("Qwen2.5-1.5B","qwen2.5-1.5b-instruct-q4_k_m.gguf","6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",1766219776),)

def required_available(peak):
    return FLOOR + peak + 128 * 2**20

def run(args, template, path, peak, prompt, diagnostics, *, schema_override=None, token_limit=192):
    avail=psutil.virtual_memory().available
    row=dict(min_available=avail,peak_rss=0)
    if avail<required_available(peak):return row|dict(status="BLOCKED_PREFLIGHT"),None
    started=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as work:
        p=Path(work)
        (p/"input").write_text(template(path,prompt,"native"),encoding="utf8")
        cmd=[str(args.runner),"-m",str(path),"-ngl","0","-c","2048","-t","4","--temp","0","-n",str(token_limit),
             "--no-warmup","--no-conversation","--no-display-prompt","-f",str(p/"input")]
        if args.constrained:
            schema = {
                "type":"object", "additionalProperties":False,
                "required":["state", "source", "answer"],
                "properties":{"state":{"enum":["answer","abstain"]},"source":{"type":"string"},"answer":{"type":"string"}},
            }
            (p/"schema.json").write_text(json.dumps(schema_override or schema),encoding="utf-8")
            cmd.extend(["--json-schema-file",str(p/"schema.json")])
        env={k:v for k,v in os.environ.items() if not k.upper().startswith("LLAMA_ARG_")}
        low=0;status="RUN"
        with (p/"output").open("w+b") as output,(p/"diag").open("w+b") as err:
            with subprocess.Popen(cmd,stdout=output,stderr=err,env=env,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                while proc.poll() is None:
                    available=psutil.virtual_memory().available
                    row["min_available"]=min(available,row["min_available"])
                    try:row["peak_rss"]=max(row["peak_rss"],psutil.Process(proc.pid).memory_info().rss)
                    except psutil.Error:pass
                    low=low+1 if available<FLOOR else 0
                    if low>=3 or time.perf_counter()-started>70:
                        status="STOP_LOW_RAM" if low>=3 else "TIMEOUT"
                        proc.terminate()
                        try:proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
                        break
                    time.sleep(.15)
                rc=proc.returncode
            output.seek(0);result=output.read().decode("utf8",errors="replace")
            if rc:
                err.seek(0)
                diagnostics.with_suffix(".stderr.txt").write_bytes(err.read())
    diagnostics.write_text(result,encoding="utf-8")
    if status=="RUN":
        status="RUN_ERROR" if rc else "LOW_RAM_OBSERVED" if row["min_available"]<FLOOR else "COMPLETED"
    from safety_contract import strict_json,InvalidOutput
    try:v=strict_json(result,verified_llama_cli=True)
    except InvalidOutput as exc:
        row["parse_error"]=str(exc)
        v=None
    return row|dict(status=status,seconds=round(time.perf_counter()-started,3),exit=rc),v
