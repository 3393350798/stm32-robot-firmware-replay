"""Write an optional local report."""

import json


def check_report_destination(path):
    if path is None:
        return
    if path.exists():
        raise FileExistsError('报告目标已存在，请另选文件名。')
    if not path.parent.is_dir():
        raise ValueError('请先创建报告的上级目录。')


def write_report(path, report):
    if path is None:
        return
    content = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    with path.open('x', encoding='utf-8') as handle:
        handle.write(content)
    print(f'报告已保存：{path}')
