"""Persistent, readable execution feedback shared by GUI and HTML reports."""
import html, json
from pathlib import Path

STATES={"complete":"完成","completed":"完成","empty":"无符合条件条目","partial":"部分完成","failed":"失败","blocked":"被上游阻止","cancelled":"已取消","skipped":"未开始"}

def step_reason(step):
    parameters=[label+'='+str(step[key]) for key,label in (('ease_threshold','DAVID EASE'),('min_count','最少命中'),('benjamini_threshold','本地绘图Benjamini最大值')) if step.get(key) not in (None,'')]
    return str(step.get('reason',''))+('；实际参数：'+'，'.join(parameters) if parameters else '')

def details_summary(details):
    from app.presets import STAGES
    lines=["本次分析："+STATES.get(details.get("status"),str(details.get("status","")))]
    for row in details.get("rows",[]):
        for step in row.get("steps",[]):
            if step["status"] not in ("failed","empty","blocked","partial","cancelled"):continue
            stage=step.get("stage","");name=STAGES[stage].label if stage in STAGES else stage
            direction={"up":"上调","down":"下调"}.get(step.get("direction"),"")
            lines.append(f"第{row['index']}行「{row['label']}」 {name} {direction}：{STATES.get(step['status'],step['status'])}；{step_reason(step)}")
    lines.append("完整步骤、筛选条件和已保留结果见详细日志、最近任务详情或结果网页。")
    return "\n".join(lines)

def details_text(details):
    from app.presets import STAGES
    lines=["本次分析："+STATES.get(details.get("status"),str(details.get("status","")))]
    for row in details.get("rows",[]):
        lines.append(f"第 {row['index']} 行「{row['label']}」：{STATES.get(row['status'],row['status'])}")
        for step in row.get("steps",[]):
            stage=step.get("stage",""); label=STAGES[stage].label if stage in STAGES else stage
            direction={"up":"上调","down":"下调"}.get(step.get("direction"),"")
            reason=step_reason(step)
            lines.append(f"  {label} {direction}：{STATES.get(step['status'],step['status'])}"+("；"+reason if reason else ""))
        if row.get("error"):lines.append("原因："+row["error"])
    preset=details.get("preset",{})
    for key in ("go_bubble","kegg_bubble"):
        if key in preset.get("stages",[]):
            values=preset.get("graph_settings",{}).get(key,{})
            lines.append(key+" 本地绘图：Benjamini≤"+values.get("benjamini_threshold","1"))
    if any(row.get("status") in ("partial","failed") for row in details.get("rows",[])):
        lines.append("建议：查看详细日志；成功结果已保留。可载入本任务，调整绘图参数后补图，或继续未完成步骤。")
    return "\n".join(lines)

def write_details_html(details,path):
    Path(path).write_text("<!doctype html><meta charset='utf-8'><title>运行详情</title><style>body{font:16px sans-serif;margin:32px;line-height:1.7}pre{white-space:pre-wrap}</style><h1>运行详情</h1><pre>"+html.escape(details_text(details))+"</pre><p><a href='batch.log'>查看详细日志</a> · <a href='batch_results.csv'>批次汇总</a></p>",encoding="utf-8")

def task_feedback(task):
    records=[]
    for record in task.get("records",[]):
        for entry in record.get("files",[]):
            value=entry.get("path") or entry.get("source","")
            if Path(value).name=="batch-details.json":
                from app.results_library import native_path
                file=native_path(value)
                if file.is_file():
                    try: records.append(details_text(json.loads(file.read_text(encoding="utf-8"))))
                    except (OSError,ValueError,KeyError):pass
    if not records and task.get("error"):records.append("本次任务："+STATES.get(task.get("status"),str(task.get("status","")))+"\n原因："+str(task["error"]))
    if not records:
        for record in task.get("records",[]):
            metrics=record.get("metrics",{})
            if metrics.get("error") or metrics.get("outcome")=="empty":
                records.append(record.get("label","")+"："+str(metrics.get("reason",metrics.get("error",""))))
    return "\n\n".join(dict.fromkeys(records))
