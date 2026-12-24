import json,sys,glob,os
for k in ("poll","watch"):
  for i in range(1,6):
    d=f"{k}{i}"; calls=[]; res=""
    for l in open(f"{d}/stream.jsonl"):
        try: e=json.loads(l)
        except: continue
        if e.get("type")=="assistant":
            for c in e["message"]["content"]:
                if c.get("type")=="tool_use":
                    inp=c["input"]; calls.append((c["name"],inp.get("run_in_background"),inp.get("timeout"),(inp.get("command") or json.dumps(inp))[:110].replace("\n"," ")))
        if e.get("type")=="result": res=e.get("result","")[-160:].replace("\n"," ")
    print(d, open(f"{d}/summary.txt").read().strip())
    for c in calls: print("   ",c)
    print("    final:",res)
