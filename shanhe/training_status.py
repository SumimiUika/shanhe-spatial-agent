"""Read-only progress page for the real live trajectory and training logs."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def json_lines(path):
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding='utf-8-sig', errors='replace').splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def tail(path, limit=14):
    if not path.is_file():
        return []
    with path.open('rb') as stream:
        stream.seek(max(0, path.stat().st_size - 24576))
        return stream.read().decode('utf-8-sig', 'replace').splitlines()[-limit:]


def running(pid):
    if not pid:
        return False
    if os.name != 'nt':
        return Path(f'/proc/{pid}').exists()
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel.CloseHandle(handle)


def status(runtime, target=60, student_limit=84):
    batch = runtime / 'batch01'
    run = runtime / 'first-qlo-ra'
    students = len(json_lines(batch / 'student.jsonl'))
    verified = json_lines(batch / 'verified.jsonl')
    rejected = len(json_lines(batch / 'rejected.jsonl'))
    events = json_lines(run / 'metrics.jsonl')
    updates = [event for event in events if event['event'] == 'update']
    checkpoints = [event for event in events if event['event'] == 'checkpoint']
    completed = bool(events and events[-1]['event'] == 'completed')
    pid_line = tail(batch / 'pipeline.pid', 1)
    pid = int(pid_line[0]) if pid_line and pid_line[0].isdigit() else None
    online = running(pid)
    logs = tail(batch / 'pipeline.out.log') + tail(batch / 'pipeline.err.log')
    if students < student_limit:
        logs = tail(batch / 'student.log') + logs[-6:]
    if completed:
        stage = '本轮训练完成'
    elif pid and not online:
        stage = '后台进程已退出，等待续跑'
    elif events:
        stage = '正在进行 4-bit QLoRA 训练'
    elif len(verified) >= target:
        stage = '训练批次已冻结，正在启动训练'
    elif students >= student_limit:
        stage = '工具重放与 9B 定向修正'
    else:
        stage = '4B 正在生成候选轨迹' if online else '等待训练流程启动'
    config_path = run / 'config.json'
    config = json.loads(config_path.read_bytes()) if config_path.is_file() else {}
    expected_steps = (config.get('rows', target) + config.get('accumulate', 4) - 1) // config.get('accumulate', 4)
    expected_steps *= config.get('epochs', 1)
    benchmark = runtime / 'holdout-batch01' / 'holdout-report.json'
    held_out = None
    if benchmark.is_file():
        report = json.loads(benchmark.read_bytes())
        held_out = {name: {metric: report[name][metric] for metric in ('tasks', 'tool_success', 'by_family')} for name in ('base', 'adapter')}
    extra = runtime / 'batch02'
    late_metrics = json_lines(runtime / 'second-qlo-ra' / 'metrics.jsonl')
    late_updates = [event for event in late_metrics if event.get('event') == 'update']
    dpo = json_lines(runtime / 'refinement-first' / 'dpo' / 'metrics.jsonl')
    sdpo = json_lines(runtime / 'sdpo-verified' / 'metrics.jsonl')
    if not sdpo:
        sdpo = json_lines(runtime / 'sdpo-final' / 'metrics.jsonl')
    gepa_path = runtime / 'refinement-retry' / 'gepa-spatial' / 'report.json'
    limits_path = extra / 'limits.json'
    limits = json.loads(limits_path.read_bytes()) if limits_path.is_file() else {}
    generated = len(json_lines(extra / 'student.jsonl'))
    candidate_goal = limits.get('candidate_goal', len(json_lines(extra / 'tasks-train.jsonl')))
    later = {'candidate_count': min(generated, candidate_goal), 'candidate_generated': generated, 'candidate_goal': candidate_goal,
             'verified_count': len(json_lines(extra / 'verified.jsonl')), 'verified_goal': limits.get('verified_goal', 120),
             'update': late_updates[-1] if late_updates else None,
             'dpo': dpo[-1] if dpo else None, 'sdpo': sdpo[-1] if sdpo else None,
             'gepa': json.loads(gepa_path.read_bytes()) if gepa_path.is_file() else None}
    return {'stage': stage, 'active': online, 'completed': completed, 'pid': pid,
            'students': students, 'student_limit': student_limit, 'verified': len(verified), 'target': target,
            'corrected': sum(bool(row.get('provenance', {}).get('teacher')) for row in verified), 'rejected': rejected,
            'update': updates[-1] if updates else None, 'steps': expected_steps,
            'checkpoint': checkpoints[-1] if checkpoints else None,
            'loaded': next((event for event in reversed(events) if event['event'] == 'model_loaded'), None),
            'losses': [[row['step'], row['loss']] for row in updates], 'logs': logs[-20:], 'held_out': held_out,
            'later': later}


PAGE = r'''<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>山河有迹 · 训练进度</title>
<style>
:root{color-scheme:light;font-family:"Microsoft YaHei","PingFang SC",sans-serif;color:#1f3028;background:#f4f2e8}
body{max-width:1050px;margin:auto;padding:40px 22px}h1{font-size:2.1rem;margin:0 0 .4rem}p{line-height:1.55}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}.card{background:#fffcf5;border:1px solid #dbdfd2;border-radius:14px;padding:18px;margin:14px 0}.card b{font-size:1.85rem;display:block;margin:11px 0;color:#284e3d}.muted{color:#516557}.stage{font-weight:bold;font-size:1.14rem}progress{width:100%;height:12px;accent-color:#367960}pre{background:#1f332b;color:#f1f3e9;padding:18px;border-radius:9px;overflow:auto;white-space:pre-wrap;min-height:82px}svg{width:100%;height:140px}.grid .card{margin:0}code{overflow-wrap:anywhere}
</style><body>
<header><h1>山河有迹 · 训练进度</h1><div id="stage" class="stage">连接本地训练日志…</div><p id="updated" class="muted"></p></header>
<section class="grid">
<div class="card">4B 候选轨迹<b id="students">—</b><progress id="studentBar" max="1" value="0"></progress></div>
<div class="card">通过工具核验<b id="verified">—</b><progress id="verifiedBar" max="1" value="0"></progress><small id="teacher"></small></div>
<div class="card">QLoRA 更新步<b id="steps">—</b><progress id="trainBar" max="1" value="0"></progress></div>
<div class="card">峰值保留显存<b id="memory">—</b><small id="gradient"></small></div>
</section>
<section class="card"><h2>训练 Loss</h2><p id="loss" class="muted">等待首个训练步骤。</p><svg id="chart" viewBox="0 0 520 140" aria-label="真实训练损失走势"></svg><p>最新检查点 <code id="checkpoint">—</code></p></section>
<section class="card"><h2>独立留出评测</h2><p id="holdout" class="muted">等待匹配基座与适配器的工具回放。</p></section>
<section class="card"><h2>第二批训练与后续实验</h2><p id="extended" class="muted">等候第二批任务。</p><p id="experiments" class="muted"></p></section>
<section class="card"><h2>实时日志</h2><pre id="logs">等待日志…</pre></section>
<script>
const get=id=>document.getElementById(id), put=(id,value)=>{get(id).textContent=value};
const bar=(id,value,max)=>{get(id).max=max;get(id).value=value};
function chart(points){
 const canvas=get('chart');canvas.replaceChildren();if(!points.length)return;
 const lower=Math.min(...points.map(p=>p[1])),higher=Math.max(...points.map(p=>p[1]));
 const span=Math.max(higher-lower,0.001), n=Math.max(points.length-1,1);
 const line=document.createElementNS('http://www.w3.org/2000/svg','polyline');
 line.setAttribute('points',points.map((p,i)=>`${10+500*i/n},${120-102*(p[1]-lower)/span}`).join(' '));
 line.setAttribute('fill','none');line.setAttribute('stroke','#397954');line.setAttribute('stroke-width','3');canvas.append(line);
}
async function refresh(){try{
 const response=await fetch('/api/status',{cache:'no-store'});if(!response.ok)throw Error(response.status);
 const x=await response.json(), row=x.update, peak=row?.peak_mib??x.loaded?.peak_mib;
 put('stage',x.stage);put('updated',`${new Date().toLocaleTimeString()} 更新${x.pid?' · 流程 PID '+x.pid:''}`);
 put('students',`${x.students} / ${x.student_limit}`);bar('studentBar',x.students,x.student_limit);
 put('verified',`${x.verified} / ${x.target}`);bar('verifiedBar',x.verified,x.target);
 put('teacher',`9B 修正通过 ${x.corrected} · 重放未通过 ${x.rejected}`);
 put('steps',`${row?.step??0} / ${x.steps}`);bar('trainBar',row?.step??0,x.steps);
 put('memory',peak?`${(peak.reserved/1024).toFixed(2)} GiB`:'—');
 put('gradient',row?`梯度范数 ${row.gradient_norm.toFixed(3)} · 本步 ${row.seconds.toFixed(1)} 秒`:'');
 put('loss',row?`最近一步 ${row.loss.toFixed(4)}`:'等待首个训练步骤。');chart(x.losses);
 put('checkpoint',x.checkpoint?.path??'等待首个检查点');put('logs',x.logs.join('\n')||'等待日志…');
 if(x.held_out){const b=x.held_out.base,a=x.held_out.adapter;put('holdout',`工具回放通过：基座 ${b.tool_success} / ${b.tasks}，适配器 ${a.tool_success} / ${a.tasks}。`)}
 const p=x.later; if(p){put('extended',`纳入候选 ${p.candidate_count} / ${p.candidate_goal}（已生成 ${p.candidate_generated}） · 核验通过 ${p.verified_count} / ${p.verified_goal}${p.update?' · QLoRA 第 '+p.update.step+' 步':''}`);const rows=[];if(p.dpo)rows.push(p.dpo.event==='dpo_completed'?`DPO ${p.dpo.steps} 步完成`:`DPO ${p.dpo.event}`);if(p.gepa)rows.push(`GEPA ${p.gepa.execution_evaluations} 次执行评估`);if(p.sdpo)rows.push(`SDPO ${p.sdpo.event}`);put('experiments',rows.join(' · '))}
 }catch(error){put('updated','读取本地日志失败，正在重试。')}
 setTimeout(refresh,2200);
}refresh();
</script></body></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=ROOT / 'runtime')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                payload, mime = PAGE.encode(), 'text/html; charset=utf-8'
            elif self.path == '/api/status':
                payload = json.dumps(status(args.runtime), ensure_ascii=False).encode()
                mime = 'application/json; charset=utf-8'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            return

    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as server:
        print(f'http://127.0.0.1:{args.port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
