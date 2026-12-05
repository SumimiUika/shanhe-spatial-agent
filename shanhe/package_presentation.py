"""Assemble ready-to-share classroom materials without local runtime files."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


PACKAGE = Path(__file__).resolve().parent
PRESENTATION = PACKAGE / 'runtime' / 'presentation'


def files(path, extensions):
    if not path.is_dir():
        return []
    return sorted(item for item in path.iterdir() if item.is_file() and item.suffix.lower() in extensions and item.stat().st_size)


def assemble(output, documents, assets):
    videos = files(assets / 'videos', {'.mp4', '.webm'})
    pictures = files(assets / 'figures', {'.png', '.jpg'})
    writing = files(documents, {'.pdf', '.docx', '.md'})
    if not videos or not pictures or not writing:
        raise FileNotFoundError('Publishing needs completed videos, writing and figures')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f'.{output.name}.{os.getpid()}.tmp')
    guide = [
        '# 山河有迹｜给地理专业同学的说明与演示', '',
        '解压即可阅读说明或观看视频。建议先看黄山对读，再看桂林协作，最后了解训练。', '',
        '讲解时可以配合三张图，依次说明各角色怎么分工、桂林案例怎么得到结果、模型怎么学习使用地理工具。', '',
    ]
    with ZipFile(temporary, 'w', compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for title, label, paths in [('演示视频', '01-视频', videos), ('说明与讲稿', '02-说明与讲稿', writing), ('配图', '03-配图', pictures)]:
            guide.extend([f'## {title}', ''])
            for path in paths:
                location = f'{label}/{path.name}'
                archive.write(path, location, compress_type=ZIP_STORED if path in videos else ZIP_DEFLATED)
                guide.append(f'- [{path.stem}]({location})')
            guide.append('')
        archive.writestr('先看这里.md', '\n'.join(guide).encode())
    with ZipFile(temporary) as archive:
        broken = archive.testzip()
        if broken:
            raise OSError(f'Damaged archive entry: {broken}')
    temporary.replace(output)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=PRESENTATION / '山河有迹-同学分享包.zip')
    parser.add_argument('--documents', type=Path, default=PACKAGE / 'presentation')
    parser.add_argument('--assets', type=Path, default=PRESENTATION)
    args = parser.parse_args()
    print(assemble(args.output, args.documents, args.assets))
