"""Capture the real local workbench and encode Chinese-narrated MP4s."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import wave

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'shanhe/runtime'
TEMP = RUNTIME / 'presentation/capture-work'
OUT = RUNTIME / 'presentation/videos'
SHOWCASE = ROOT / 'shanhe/presentation/山河有迹-动态演示.mp4'
APP_PORT = int(os.getenv('SHANHE_RECORD_APP_PORT', '8765'))
TRAINING_PORT = int(os.getenv('SHANHE_RECORD_TRAINING_PORT', '8766'))
HOME = f'http://127.0.0.1:{APP_PORT}'
TRAINING = f'http://127.0.0.1:{TRAINING_PORT}'
SIZE = {'width': 1600, 'height': 1000}
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(RUNTIME / 'media-browsers'))
sys.path.insert(0, str(RUNTIME / 'media-lib'))

from imageio_ffmpeg import get_ffmpeg_exe
from playwright.sync_api import sync_playwright


CUES = {
    'map1': ('从地图回到原文', '在地图上读徐霞客的旅行记录。',
             '打开山河有迹，从地图开始读徐霞客的旅行记录。'),
    'map2': ('沿游记行进', '时间轴依次点亮当天提到的地点。',
             '选择一组行旅记录并播放。日期往前走，图上亮起当天在游记里出现的地方。'),
    'map3': ('第一次游黄山 · 1616 年', '从天都峰侧攀上，穿过峰隙，再向莲花洞行进。',
             '先读一六一六年的游黄山日记。他从天都峰侧攀上，穿过峰隙，再往莲花洞方向前行。'),
    'map4': ('第二次游黄山 · 1618 年', '从天都峰坳向北下行，眼前是陡峭的石壁。',
             '再读一六一八年的后游黄山日记。这一次他从天都峰坳往北下，记下陡峭的石壁。'),
    'map5': ('同一座山，两次考察', '两篇原文都能点回出处，便于对比沿途所见。',
             '把两篇放在一起，就能比较徐霞客行进的方向和沿途所见。每段描述都能回到原来的句子。'),
    'geo1': ('桂林 · 一项调查怎样分工', '以七星岩一带为研究区，回看实跑记录。',
             '要了解七星岩一带的古人记载和现代地形，可以先框定研究区。接下来是实际调查的回放。'),
    'geo2': ('把调查交给不同智能体', '查史料、找资料、算地形、看影像、核对证据。',
             '工作台把调查分成几项任务。先找原文和资料，再把资料交给负责计算和观察影像的智能体。'),
    'geo3': ('计算之后还要核对', '核对原文出处、坐标、单位和数据覆盖。',
             '初步结果还需逐条核对。记录里可以看到，发现哪里有问题，就请负责那一步的智能体返工。'),
    'geo4': ('现代地形与卫星影像', '左图表现高低起伏，右图展示现代地表。',
             '左边是高程数据做成的地形阴影，右边是同一区域的卫星影像。两份资料都记录现代地表。'),
    'geo5': ('把数字连回数据', '框选区域平均坡度 8.49°，DEM 有效像元占 98.22%。',
             '这一框选范围的平均坡度约八点四九度，高程数据中有效的格子占百分之九十八点二二。结果可以用同一份资料复算。'),
    'train1': ('怎样让模型学会用工具', '训练从实际执行和检查开始。',
               '这个项目训练小模型查资料、用地理工具，并把结果连回证据。'),
    'train2': ('100 条经过核验的练习', '首批训练 60 条，第二批继续训练 40 条。',
               '先按模型建议运行工具，再核对原文和计算。通过检查的六十条例子用于首批训练，随后继续训练四十条。'),
    'train3': ('普通本机也能训练', '保留看图部分的精度，压缩部分文字处理权重。',
               '考虑到本机算力，模型看图部分保留原有精度，压缩部分文字处理权重，再更新少量适配参数。'),
    'train4': ('用同样的新题比较', '首批训练前通过 32 / 60；训练后通过 59 / 60。',
               '用同一套没有参加训练的六十道工具题比较。原版通过三十二道，首批训练后的版本通过五十九道。'),
    'train5': ('评测结论的适用范围', '数字衡量这组题目的工具执行结果。',
               '这组数字衡量指定题目的工具执行。具体的地理解释，仍要回查地图、原文和计算依据。'),
    'show-original': ('原作与升级', '从同学制作的行旅舆图和分段时间轴出发。',
                      '同学最初做的是徐霞客行旅舆图。分段时间轴把三十余年游历组织成可以按阶段阅读的地图。'),
    'show-overview': ('全卷总览', '镜头跟随行旅阶段，路线、地名和时间同步推进。',
                      '新版接着沿用这个组织方式。按下全卷总览的播放键，镜头会跟进行旅阶段，标注和路线随时间推进。'),
    'show-timeline': ('时间轴与地点标注', '播放、暂停，也可以直接跳转到感兴趣的阶段。',
                      '当前阶段的时间、地名和说明都在画面上。可以随时暂停，也可以从时间轴直接跳转。'),
    'show-query': ('原文查询', '搜索“天都峰”，查看带篇章、年份和出处的原文。',
                   '如果我想从地名入手，就在游记对读里搜天都峰。每一条命中都带着篇章、日期和原始出处。'),
    'show-huangshan': ('黄山重游 · 史料协作', '协调分派任务，史料智能体 查两篇游记，核验回链。',
                       '切到黄山重游。同一座山的两段记录由史料智能体检索和对读，核验智能体负责确认每条引文都回到对应篇章。'),
    'show-quote': ('原句对读', '1616 年写登攀与折转，1618 年写北下与石壁。',
                   '一六一六年的记录写到从天都峰侧攀上，经过峰罅再向东转。一六一八年的记录写的是从峰坳向北而下。'),
    'show-guilin': ('桂林岩溶 · 协调智能体', '协调先确定研究范围，再交给史料、数据、影像和核验智能体。',
                    '桂林的问题还要做现代地形计算。协调智能体先明确研究范围，再组织原文检索、资料获取和影像观察。核验拦下缺少计算依据的草稿，交给代码智能体复算。'),
    'show-rag': ('史料智能体 · 检索增强 RAG', '段落候选、图谱关联、工具记录与原文回链。',
                 '在证据流里点检索增强，查看史料智能体返回的段落候选及图谱关联。展开记录，可以核对候选段落和句子的关系。报告也保留七星岩和栖霞洞的证据链接，点开就回到原文。'),
    'show-raster': ('现代地表 · 两类数据', '高程晕渲和 Sentinel‑2 影像提供桂林地貌参照。',
                    '用这两张图对照桂林现代地表。高程晕渲呈现山地起伏，哨兵二号影像提供辨认山地与城区的依据。'),
    'show-result': ('区域坡度 · 代码复算', '平均坡度 8.49°，有效像元占 98.22%。',
                    '代码智能体在米制投影中重新计算，排除高程里的无效格子。这次平均坡度为八点四九度，有效像元占百分之九十八点二二。'),
    'show-train': ('模型训练 · 真实工具闭环', '4B 生成候选，9B 定向修正，重放通过后用 QLoRA 更新适配器。',
                   '我们在本机运行四十亿和九十亿参数的模型。小模型尝试调用，大模型依据失败反馈修正，工具重放通过后再训练轻量适配器。'),
    'show-test': ('独立评测 · 60 道工具题', '基座 32/60，首批训练后的适配器 59/60。',
                  '两批合计训练一百条。首批训练后，同样六十道留出工具题上，真实执行通过数从三十二提高到五十九。'),
    'show-close': ('山河有迹', '从地图发现问题，沿证据追查，再用工具复算。',
                   '从原文检索到多智能体协作，报告里的每一项结论，都可以沿着相应的引文或计算工件继续查看。'),
    'dali-plan': ('大理山地廊道 · 协调智能体', '从同一研究区出发，安排史料、数据、空间、影像、代码和制图。',
                  '第三案来到大理苍山和洱海。协调智能体按研究区拆解问题，给史料、数据、空间、影像、代码和制图智能体安排子任务。'),
    'dali-rag': ('史料智能体 · 检索增强 RAG', '把《滇游日记》的候选篇段、原句和地点接入证据流。',
                 '史料智能体检索滇游日记。屏幕上的段落编号能沿图谱关联接到原句与篇章，后面的工具和报告可以继续使用这些证据。'),
    'dali-data': ('数据智能体 · 查找可用资产', '核对 Copernicus GLO-30 数据与派生晕渲图的来源和范围。',
                  '数据智能体核对高程数据的来源、分辨率和覆盖范围，再检查地形晕渲图来自哪一份高程数据。'),
    'dali-spatial': ('空间智能体 · 把研究范围落到地图上', '框内找到两条东街候选记载，保留各自的日期和原句。',
                     '空间智能体按同一个边界框筛选地点。两条东街记录对应一处今地候选，各自保留一六三九年的日期和原文。'),
    'dali-vision': ('影像智能体 · 观察现代地表', '输入高程预览与地形晕渲图，观察山地和平缓地带。',
                    '影像智能体接到实际的高程预览和地形晕渲图。工作台可以显示它实际观察的是哪两份图像。'),
    'dali-vision-crop': ('影像智能体 · 从全图进入局部', '查看高程晕渲全图，再调用裁图工具观察选中区域。',
                         '影像智能体先查看全局地形，再调用工具裁出局部，把裁片送回视觉模型。两张图展示了它真正使用的全图和局部输入。'),
    'dali-code': ('代码智能体 · 执行地形计算', '以已登记的栅格和研究区运行地理工具，保留运算依据。',
                  '代码智能体把裁切、坡度和有效像元统计写进同一段可复算程序。界面显示平均坡度、有效像元占比，以及米制投影的编号。'),
    'dali-map': ('制图智能体 · 组织地图证据', '用候选地名与地形数据设计图层和图例。',
                 '制图智能体读取前面交接的候选地名和地形资产，核对图层的数据属性，再组织同图对读的方案。'),
    'dali-synthesis': ('综合智能体 · 写出带出处的报告', '把史料、空间证据和分析工件组织为可核验的陈述。',
                       '综合智能体把前面的史料和工具产物组织成报告草稿，为结论保留可以查回去的证据编号。'),
    'dali-review': ('核验智能体 · 复核与反馈', '按原句、数据坐标和工具日志核验，把问题交回具体智能体。',
                    '核验智能体逐条检查证据。它沿工具记录核对坐标和裁剪结果，再把证据需要补查的地方交回相应的智能体。'),
    'dali-report': ('大理案例 · 从结论回到证据', '报告中的原句与地形计算仍可回查。',
                    '回放结束后，在报告里可以查看大理的地形统计，找到支持这些结论的工具记录和滇游日记原文。'),
}

STYLE = '''
#film-caption,#film-slate,#film-board{position:fixed;z-index:999999;font-family:"Microsoft YaHei UI","Microsoft YaHei","PingFang SC",sans-serif}
#film-slate{inset:0;display:grid;align-content:center;padding:96px 130px;background:linear-gradient(90deg,#0b211b 7%,#102b23f0 35%,#142d22a0 67%,#142d2280),var(--film-terrain,url("/api/artifacts/guilin-hillshade")) right center/auto 115% no-repeat,#142d22;color:#f5f2e5}
#film-slate small{font-size:25px;letter-spacing:.17em;color:#c3dbcd}#film-slate strong{font-family:"STSong","SimSun",serif;font-size:116px;margin:18px 0;letter-spacing:.08em}#film-slate span{font-size:30px;color:#f0cb9e;letter-spacing:.09em}
#film-slate>*{animation:film-arrive .9s ease both}#film-slate strong{animation-delay:.13s}#film-slate span{animation-delay:.26s}
#film-caption{bottom:23px;left:32px;max-width:86vw;background:rgba(10,32,26,.96);color:#fff8e9;border-left:4px solid #e5a377;border-radius:8px;padding:10px 19px 13px;box-shadow:0 8px 28px #0004;pointer-events:none;animation:film-arrive .36s ease both}
#film-caption b{display:block;color:#ffbc8d;font-size:17px;margin-bottom:3px;letter-spacing:.07em}#film-caption div{font-size:24px;font-weight:650}
#film-board{inset:75px 82px 126px;padding:34px 44px;overflow:hidden;background:#f7f5ea;border:1px solid #d6e0d0;border-radius:15px;box-shadow:0 18px 65px #0d2529aa;color:#1d382f;animation:film-arrive .55s ease both}
#film-board h2{font-size:44px;margin:0 0 12px}#film-board .lead{font-size:25px;margin:0 0 20px;color:#426657}
#film-board .tiles{display:grid;grid-template-columns:1fr 1fr;gap:18px}
#film-board .tile{padding:18px 20px;background:#e6eee2;border:1px solid #d4dfd1;border-radius:11px;font-size:27px;line-height:1.6;animation:film-arrive .65s ease both}#film-board .tile:nth-child(2){animation-delay:.17s}#film-board .tile b{display:block;color:#765036;margin-bottom:10px}
#film-board .tile strong{display:block;font-size:72px;line-height:1.13;margin:8px 0;color:#246548}
#film-board img{display:block;height:430px;width:100%;object-fit:contain;background:#dce7de;border-radius:7px}
#film-pointer{position:fixed;z-index:1000000;width:19px;height:19px;border:2px solid #ffb880;border-radius:50%;background:#e2844266;box-shadow:0 2px 8px #0005;pointer-events:none;transform:translate(-50%,-50%)}
@keyframes film-arrive{from{opacity:0;translate:0 12px}to{opacity:1;translate:0 0}}
'''


def tts(folder):
    folder.mkdir(parents=True, exist_ok=True)
    plan = folder / 'narration.json'
    plan.write_text(json.dumps([{'key': key, 'text': cue[2]} for key, cue in CUES.items()], ensure_ascii=False), encoding='utf-8')
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
                    str(ROOT / 'shanhe/media/synthesize.ps1'), '-Plan', str(plan), '-Output', str(folder)], check=True)


class Clip:
    def __init__(self, browser, speech, url, title):
        self.context = browser.new_context(viewport=SIZE, record_video_dir=str(TEMP), record_video_size=SIZE, locale='zh-CN')
        self.page = self.context.new_page()
        self.origin = time.monotonic()
        self.speech = speech
        self.timeline = []
        self.open(url)
        if title:
            self.slate(title, '徐霞客游记中的地图、资料与工具')
            self.page.wait_for_timeout(2600)
            self.page.evaluate("document.getElementById('film-slate').remove()")

    def open(self, url):
        self.page.goto(url, wait_until='domcontentloaded', timeout=15000)
        self.page.add_style_tag(content=STYLE)

    def slate(self, title, subtitle, terrain=None):
        self.page.evaluate('''([title,subtitle,terrain])=>{
          const e=document.createElement('div');e.id='film-slate';
          if(terrain)e.style.setProperty('--film-terrain','url("'+terrain+'")');
          for(const [tag,text] of [['small','徐霞客游记　历史地理工作台'],['strong',title],['span',subtitle]]){
            const value=document.createElement(tag);value.textContent=text;e.append(value)
          }document.body.append(e)
        }''', [title, subtitle, terrain])

    def look(self, target, block='center'):
        self.page.evaluate("document.getElementById('film-pointer')?.remove()")
        item = self.page.locator(target).first if isinstance(target, str) else target
        item.evaluate("(element,block)=>element.scrollIntoView({behavior:'smooth',block})", block)
        self.page.wait_for_timeout(450)

    def click(self, target):
        item = self.page.locator(target).first if isinstance(target, str) else target
        item.scroll_into_view_if_needed(timeout=6500)
        box = item.bounding_box()
        if box:
            x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
            self.page.evaluate('''([x,y])=>{
                let p=document.getElementById('film-pointer');if(!p){p=document.createElement('div');p.id='film-pointer';document.body.append(p)}
                p.style.left=x+'px';p.style.top=y+'px';
            }''', [x, y])
            self.page.mouse.move(x, y)
        item.click(timeout=6500)

    def cue(self, key, action=None, minimum=0):
        head, body, _ = CUES[key]
        self.page.evaluate('''([title,caption])=>{
          document.getElementById('film-caption')?.remove();
          const box=document.createElement('aside');box.id='film-caption';
          const h=document.createElement('b');h.textContent=title;
          const p=document.createElement('div');p.textContent=caption;
          box.append(h,p);document.body.append(box)
        }''', [head, body])
        self.page.wait_for_timeout(150)
        audio_path = self.speech / f'{key}.wav'
        with wave.open(str(audio_path), 'rb') as audio:
            duration = audio.getnframes() / audio.getframerate()
        start = time.monotonic()
        self.timeline.append((start - self.origin, audio_path))
        print(f'  {key} at {start - self.origin:.2f}s, spoken length {duration:.1f}s', flush=True)
        if action:
            action()
        self.page.wait_for_timeout(max(0, int((max(minimum, duration + .45) - (time.monotonic() - start)) * 1000)))

    def board(self, title, lead, tiles):
        self.page.evaluate('''([title,lead,tiles])=>{
          document.getElementById('film-board')?.remove();document.getElementById('film-pointer')?.remove();
          const board=document.createElement('section');board.id='film-board';
          const header=document.createElement('h2');header.textContent=title;
          const summary=document.createElement('p');summary.className='lead';summary.textContent=lead;
          const grid=document.createElement('div');grid.className='tiles';
          for(const tile of tiles){
            const entry=document.createElement('div');entry.className='tile';
            const name=document.createElement('b');name.textContent=tile.title;entry.append(name);
            if(tile.image){const img=document.createElement('img');img.src=tile.image;img.alt=tile.title;entry.append(img)}
            if(tile.big){const score=document.createElement('strong');score.textContent=tile.big;entry.append(score)}
            if(tile.body){const paragraph=document.createElement('p');paragraph.textContent=tile.body;entry.append(paragraph)}
            grid.append(entry)
          }board.append(header,summary,grid);document.body.append(board)
        }''', [title, lead, tiles])

    def finish(self, output):
        video = self.page.video
        self.context.close()
        command = [get_ffmpeg_exe(), '-loglevel', 'error', '-y', '-i', video.path()]
        labels, filters = [], []
        for i, (start, audio) in enumerate(self.timeline, 1):
            command.extend(['-i', str(audio)])
            filters.append(f'[{i}:a]aresample=48000,adelay={max(0,round(start*1000))}:all=1[a{i}]')
            labels.append(f'[a{i}]')
        filters.append(''.join(labels) + f'amix=inputs={len(labels)}:normalize=0,alimiter=limit=.92,'
                       'loudnorm=I=-18:TP=-1.5:LRA=9,apad[vo]')
        command.extend(['-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[vo]',
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '19', '-threads', '4', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-ar', '48000', '-b:a', '128k', '-movflags', '+faststart', '-shortest', str(output)])
        subprocess.run(command, check=True)
        print(output, flush=True)

    def clear_board(self):
        self.page.evaluate("document.getElementById('film-board')?.remove()")


def map_story(clip):
    page = clip.page
    page.wait_for_function("document.querySelectorAll('#dots circle').length > 5", timeout=12000)
    clip.cue('map1', lambda: clip.look('#atlas', 'start'))

    def play():
        options = [item for item in page.locator('#phase option').all() if item.get_attribute('value')]
        selected = next((item for item in options if '名山' in item.inner_text()), options[0])
        page.locator('#phase').select_option(selected.get_attribute('value'))
        clip.click('#play')

    clip.cue('map2', play)
    if page.locator('#play').get_attribute('aria-pressed') == 'true':
        clip.click('#play')

    def original(chapter, phrase):
        page.locator('#chapter').select_option(chapter)
        clip.look('#reader', 'start')
        target = page.locator('#reading article').filter(has_text=phrase).first
        target.wait_for(timeout=9000)
        target.scroll_into_view_if_needed()
        target.evaluate("element=>{element.style.outline='3px solid #db874e';element.style.borderRadius='9px'}")

    clip.cue('map3', lambda: original('huangshan', '透峰罅而下'))
    clip.cue('map4', lambda: original('huangshan-2', '从天都峰坳中北下二里'))
    clip.board('同一座山，两次考察', '沿两篇游记，对读天都峰。', [
        {'title':'1616 年 · 《游黄山日记》','body':'已而从天都峰侧攀而上，透峰罅而下，东转即莲花洞路也。'},
        {'title':'1618 年 · 《后游黄山日记》','body':'平明，从天都峰坳中北下二里，石壁岈然。'},
    ])
    clip.cue('map5')


def guilin_story(clip):
    page = clip.page
    page.locator('#replay-guilin').wait_for(timeout=12000)
    clip.cue('geo1', lambda: clip.look('#workbench', 'start'))
    clip.cue('geo2', lambda: clip.click('#replay-guilin'))
    page.locator('#report h3').first.wait_for(timeout=35000)
    clip.cue('geo3', lambda: clip.look('#report'))
    clip.board('七星岩一带的现代地表', '同一研究区，两类有出处的资料。', [
        {'title':'高程数据与地形阴影','image':HOME+'/api/artifacts/guilin-hillshade'},
        {'title':'Sentinel-2 卫星影像','image':HOME+'/api/artifacts/guilin-sentinel-preview'},
    ])
    for img in page.locator('#film-board img').all():
        img.evaluate('image=>image.decode()')
    clip.cue('geo4')
    evidence = json.loads((RUNTIME / 'release/demo/guilin-code-replay.json').read_bytes())
    slope = next(item['result'] for item in evidence['execution']['calls'] if item['tool'] == 'slope_stats')
    clip.board('用真实地形数据复算', '桂林框选区域 · 使用当地适合的米制投影', [
        {'title':'框选区平均坡度','big':f"{slope['mean']:.2f}°",'body':'把有数据的格子纳入坡度统计。'},
        {'title':'DEM 有效像元覆盖','big':f"{slope['valid_fraction']:.2%}",'body':f"{slope['valid_pixels']:,} 个有效像元 · {slope['analysis_crs']}"},
    ])
    clip.cue('geo5')


def training_story(clip):
    page = clip.page
    page.add_style_tag(content='section:has(#logs),#updated,#checkpoint{display:none!important}body{max-width:1240px}')
    page.locator('#steps').wait_for(timeout=6000)
    clip.cue('train1')
    clip.board('先核验操作，再用于训练', '例子来自真实资料和可复查的工具执行。', [
        {'title':'首批训练','big':'60 条','body':'实际检索并执行地理工具，核查原文、位置和计算。'},
        {'title':'第二批续训','big':'40 条','body':'沿用首批权重，加入真实高程数据任务。'},
    ])
    clip.cue('train2')
    clip.board('训练怎样控制算力', '保留看图部分的原有精度，选择少量参数更新。', [
        {'title':'怎样保存模型权重','body':'视觉层保留 16 位精度，部分语言权重用 4 位保存。'},
        {'title':'哪些参数更新','body':'只更新少量新增的适配参数，保存作业进度以便续训。'},
    ])
    clip.cue('train3')
    data = json.loads((RUNTIME / 'holdout-batch01/holdout-report.json').read_bytes())
    clip.board('同样的题目，同样的检查方法', '60 道独立题目 · 实际运行工具后判断是否通过', [
        {'title':title,'big':f"{data[key]['tool_success']} / {data[key]['tasks']}",'body':'实际执行通过的题数'}
        for title,key in [('训练前 · 4B 基座','base'),('首批训练后 · 4B 适配器','adapter')]
    ])
    clip.cue('train4')
    clip.cue('train5')


def full_case_story(clip):
    page = clip.page
    replay = page.evaluate("async()=> (await (await fetch('/web/demo-replays.json')).json()).dali")
    if not replay:
        raise ValueError('The workbench does not contain the measured Dali replay.')
    steps = replay['steps']
    crop = next((step['data'].get('asset_id') for step in steps if step.get('agent') == 'vision'
                 and step['type'] == 'tool_result' and step['data'].get('tool') == 'crop_image'), None)
    vision_cue = 'dali-vision-crop' if crop else 'dali-vision'
    cues = {
        'coordinate': ('dali-plan', ('plan',)),
        'historian': ('dali-rag', ('retrieval',)),
        'data': ('dali-data', ('tool_result', 'worker_result')),
        'spatial': ('dali-spatial', ('tool_result', 'worker_result')),
        'vision': (vision_cue, ('crop_observed', 'visual_inputs', 'worker_result')),
        'code': ('dali-code', ('tool_result', 'worker_result')),
        'cartographer': ('dali-map', ('tool_result', 'worker_result')),
        'synthesis': ('dali-synthesis', ('draft', 'worker_result')),
        'verifier': ('dali-review', ('verification',)),
    }
    highlights = []
    for role, (cue, types) in cues.items():
        for kind in types:
            index = next((i for i, step in enumerate(steps, 1)
                          if step.get('agent') == role and step['type'] == kind), None)
            if index is not None:
                highlights.append((index, cue))
                break
        else:
            raise ValueError(f'The Dali replay is missing the {role} result used in the film.')

    clip.slate('大理山地廊道', '第三案　九个智能体如何接力考察苍山与洱海',
               '/api/artifacts/dali-hillshade')
    page.wait_for_timeout(2250)
    page.evaluate("document.getElementById('film-slate').remove()")
    clip.look('#atlas', 'start')
    pause = page.locator('#replay-pause')
    trace = page.locator('#trace')

    def close_trace():
        if trace.get_attribute('open') is not None:
            trace.evaluate('element=>{element.open=false}')
            clip.look('#atlas', 'start')

    def reach(index):
        close_trace()
        if pause.get_attribute('aria-pressed') == 'true':
            clip.click(pause)
        page.wait_for_function('step=>!document.getElementById("replay-progress").hidden && '
                               'document.getElementById("replay-meter").value>=step',
                               arg=index, timeout=45000)
        if pause.is_visible():
            clip.click(pause)

    def start():
        clip.click('#replay-dali')
        reach(highlights[0][0])

    def show_landmark(index, cue):
        reach(index)
        if cue in ('dali-synthesis', 'dali-review'):
            clip.click('#trace > summary')
            entry = page.locator('#events li').nth(index - 1)
            clip.click(entry.locator('summary'))
            clip.look(entry.locator('summary'))
        if cue == vision_cue:
            page.wait_for_timeout(2600)
            images = [('地形晕渲全图', 'dali-hillshade'), ('选定范围的局部裁图', crop)] if crop else [
                ('高程预览', 'dali-dem-preview'), ('地形晕渲', 'dali-hillshade')]
            clip.board('影像智能体实际观察的输入', '大理苍山与洱海之间的现代地形。',
                       [{'title': label, 'image': HOME + '/api/artifacts/' + identifier}
                        for label, identifier in images])
            for image in page.locator('#film-board img').all():
                image.evaluate('img=>img.decode()')
        if cue == 'dali-code':
            evidence = replay['report']['evidence'].values()
            calculation = next((item['data']['result']['slope_stats:dali-dem'] for item in evidence
                                if 'slope_stats:dali-dem' in item.get('data', {}).get('result', {})), None)
            if calculation:
                page.wait_for_timeout(3200)
                clip.board('大理廊道的地形计算', '以裁切后的 Copernicus GLO-30 高程栅格复算。', [
                    {'title':'框选研究区的平均坡度','big':f"{calculation['mean']:.4f}°",
                     'body':f"坡度统计采用 {calculation['analysis_crs']} 米制投影。"},
                    {'title':'参与坡度统计的有效像元','big':f"{calculation['valid_fraction']:.2%}",
                     'body':f"{calculation['valid_pixels']:,} 个有效像元。"},
                ])

    highlights.sort()
    clip.cue(highlights[0][1], start)
    for index, cue in highlights[1:]:
        clip.cue(cue, lambda position=index, label=cue: show_landmark(position, label))
        clip.clear_board()

    def show_report():
        close_trace()
        if pause.get_attribute('aria-pressed') == 'true':
            clip.click(pause)
        page.locator('#report h3').first.wait_for(timeout=45000)
        clip.look('#report', 'center')
        page.locator('#report .reference').first.wait_for(timeout=6000)
        original = page.locator('#report .reference').filter(has_text='lookup_sentence').first
        if not original.count():
            original = page.locator('#report .reference').filter(has_text='滇游日记').first
        if original.count():
            page.wait_for_timeout(4500)
            clip.click(original)
            page.locator('#reading article').first.wait_for(timeout=7500)

    clip.cue('dali-report', show_report)


def showcase_story(clip, include_full_case=True):
    page = clip.page
    page.locator('#timeline-stops button').first.wait_for(timeout=10000)
    page.add_style_tag(content='body{padding-bottom:104px}')
    clip.look('.atlas', 'start')
    clip.cue('show-original', lambda: clip.click('#play'))

    clip.open(HOME)
    page.locator('#play:enabled').wait_for(timeout=15000)
    clip.look('#atlas', 'start')

    def start_overview():
        label = page.locator('#day-label').inner_text()
        clip.click('#play')
        page.wait_for_function('label=>document.getElementById("day-label").textContent!==label', arg=label)

    clip.cue('show-overview', start_overview)
    clip.cue('show-timeline', minimum=9)
    if page.locator('#play').get_attribute('aria-pressed') == 'true':
        clip.click('#play')

    def query():
        clip.look('#reader', 'start')
        page.locator('#query').press_sequentially('天都峰', delay=170)
        clip.click('#text-search button')
        page.locator('#reading article').filter(has_text='天都峰').first.wait_for(timeout=10000)

    clip.cue('show-query', query)

    def replay(name):
        clip.look('#atlas', 'start')
        clip.click('#replay-' + name)
        page.locator('#report h3').first.wait_for(timeout=25000)

    clip.cue('show-huangshan', lambda: replay('huangshan'))
    clip.board('天都峰的两次考察', '对照原文与篇章，把两次行进方向放回地图参照。', [
        {'title':'1616 年《游黄山日记》','body':'已而从天都峰侧攀而上，透峰罅而下，东转即莲花洞路也。'},
        {'title':'1618 年《后游黄山日记》','body':'平明，从天都峰坳中北下二里，石壁岈然。'},
    ])
    clip.cue('show-quote')
    clip.clear_board()

    clip.cue('show-guilin', lambda: replay('guilin'))

    def inspect_retrieval():
        clip.look('#workbench', 'start')
        clip.click('#rag-stages [data-stage=retrieval]')
        page.locator('#event-evidence').get_by_text('图谱返回', exact=False).wait_for(timeout=5000)
        page.wait_for_timeout(4500)
        clip.click('#inspect-event')
        page.wait_for_timeout(5300)
        clip.look('#report', 'center')
        clip.click('#report .reference')
        page.locator('#reading article').first.wait_for(timeout=10000)

    clip.cue('show-rag', inspect_retrieval)
    clip.board('七星岩一带的现代地表', '比照高程和卫星影像，再对框选区域做定量计算。', [
        {'title':'Copernicus GLO-30 高程晕渲','image':HOME+'/api/artifacts/guilin-hillshade'},
        {'title':'Sentinel‑2 真彩色卫星影像','image':HOME+'/api/artifacts/guilin-sentinel-preview'},
    ])
    for img in page.locator('#film-board img').all():
        img.evaluate('image=>image.decode()')
    clip.cue('show-raster')

    evidence = json.loads((RUNTIME / 'release/demo/guilin-code-replay.json').read_bytes())
    slope = next(call['result'] for call in evidence['execution']['calls'] if call['tool'] == 'slope_stats')
    clip.board('桂林地区坡度复算', 'Copernicus GLO-30 高程栅格 · UTM 49N 米制投影', [
        {'title':'平均坡度','big':f"{slope['mean']:.2f}°",'body':'框选区内，以有效像元统计。'},
        {'title':'DEM 有效像元','big':f"{slope['valid_fraction']:.2%}",'body':f"{slope['valid_pixels']:,} 个有效像元，排除 NoData。"},
    ])
    clip.cue('show-result')
    clip.clear_board()
    if include_full_case:
        full_case_story(clip)

    clip.open(TRAINING + '/')
    page.add_style_tag(content='section:has(#logs),#updated,#checkpoint{display:none!important}body{max-width:1240px}')
    page.wait_for_function('document.querySelector("#steps")?.textContent.includes(" / ")', timeout=10000)
    clip.cue('show-train')

    heldout = json.loads((RUNTIME / 'holdout-batch01/holdout-report.json').read_bytes())
    clip.board('训练前后用同一套题比较', '首批训练 60 条、第二批续训 40 条。独立留出集记录真实工具执行。', [
        {'title':title,'big':f"{heldout[key]['tool_success']} / {heldout[key]['tasks']}",'body':'工具执行通过的题数'}
        for title,key in [('4B 基座','base'),('首批 4B 适配器','adapter')]
    ])
    clip.cue('show-test')
    clip.clear_board()
    clip.open(HOME)
    clip.slate('山河有迹', '游记原文　行旅舆图　多智能体地理分析')
    clip.cue('show-close')


STORIES = {
    'map': ('行旅地图与黄山对读', '01-行旅地图与黄山对读.mp4', HOME, map_story),
    'guilin': ('桂林案例怎样分工', '02-桂林案例与协作回放.mp4', HOME, guilin_story),
    'training': ('怎么训练，怎么检验', '03-真实训练与同题评测.mp4', TRAINING + '/', training_story),
    'fullcase': (None, '04-大理山地廊道与九个智能体协作.mp4', HOME, full_case_story),
    'showcase': ('山河有迹', SHOWCASE, HOME + '/atlas', showcase_story),
}


def service_is_ready(url):
    try:
        with build_opener(ProxyHandler({})).open(url, timeout=2) as result:
            return result.status == 200
    except URLError:
        return False


def start_service(stack, name, command, url, env=None):
    if service_is_ready(url):
        return
    log_path = TEMP / f'{name}.log'
    with log_path.open('wb') as log:
        service = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def stop_service():
        if service.poll() is None:
            service.terminate()
            service.wait(timeout=8)

    stack.callback(stop_service)
    for _ in range(48):
        if service.poll() is not None:
            break
        if service_is_ready(url):
            return
        time.sleep(.25)
    raise RuntimeError(f'{name} did not start at {url}. See {log_path}')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--story', choices=STORIES, action='append')
    cli.add_argument('--start-local', action='store_true', help='Start the local workbench and training status if needed.')
    cli.add_argument('--app-python', type=Path, default=RUNTIME / 'app-venv/Scripts/python.exe',
                     help='Python with the workbench requirements installed, used by --start-local.')
    args = cli.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    TEMP.mkdir(parents=True, exist_ok=True)
    speech = TEMP / ('speech-' + '-'.join(args.story or ['all']))
    tts(speech)
    selected = args.story or ('map', 'guilin', 'training')
    with ExitStack() as stack:
        if args.start_local:
            if any(name != 'training' for name in selected):
                start_service(stack, 'workbench', [str(args.app_python), '-m', 'shanhe.app.server'],
                              HOME + '/atlas/journey.js', dict(os.environ, SHANHE_PORT=str(APP_PORT)))
            if any(name in ('showcase', 'training') for name in selected):
                start_service(stack, 'training', [sys.executable, '-m', 'shanhe.training_status', '--port', str(TRAINING_PORT)], TRAINING + '/')
        playwright = stack.enter_context(sync_playwright())
        browser = playwright.chromium.launch(executable_path=str(Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')),
                                             headless=True, args=['--disable-gpu', '--no-first-run'])
        for name in selected:
            title, filename, url, action = STORIES[name]
            print(name, flush=True)
            clip = Clip(browser, speech, url, title)
            try:
                action(clip)
                clip.finish(OUT / filename)
            except Exception:
                if not clip.page.is_closed():
                    clip.page.screenshot(path=str(TEMP / f'{name}-debug.png'))
                clip.context.close()
                raise
        browser.close()


if __name__ == '__main__':
    main()
