"""Regenerate the offline emoji matcher from a pinned Unicode emoji-test.txt."""
import argparse
from itertools import groupby
from pathlib import Path
import re


def as_class(characters):
    codes = sorted(int(char[2:], 16) for char in characters)
    ranges = []
    for _, run in groupby(enumerate(codes), key=lambda pair: pair[1] - pair[0]):
        endpoints = [code for _, code in run]
        first, last = escaped(endpoints[0]), escaped(endpoints[-1])
        ranges.append(first + ('-' + last if len(endpoints) > 1 else ''))
    return '[' + ''.join(ranges) + ']'


def escaped(code):
    return f'\\u{code:04x}' if code < 0x10000 else f'\\U{code:08x}'


def branches(node):
    # Prefer the longer form when a valid emoji is a prefix of another.
    leaves = [char for char, child in node.items() if char and len(child) == 1 and '' in child]
    paths = [char + branches(child) for char, child in node.items() if char and char not in leaves]
    if leaves:
        paths.append(leaves[0] if len(leaves) == 1 else as_class(leaves))
    if not paths:
        return ''
    if '' in node:
        return '(?:' + '|'.join(paths) + ')?'
    return paths[0] if len(paths) == 1 else '(?:' + '|'.join(paths) + ')'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('emoji_test', type=Path)
    parser.add_argument('unicode_license', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    source = args.emoji_test.read_text(encoding='utf-8')
    version = re.search(r'^# Version: (\d+\.\d+)\s*$', source, re.M)[1]
    root = {}
    for line in source.splitlines():
        record = line.partition('#')[0].strip()
        if not record:
            continue
        points, status = map(str.strip, record.split(';'))
        codes = [int(value, 16) for value in points.split()]
        # A text-default character such as © or an arrow needs an emoji
        # selector by itself. Within a known combination, selectors can be absent.
        if status == 'unqualified' and len(codes) == 1:
            continue
        node = root
        for code in codes:
            node = node.setdefault(escaped(code), {})
        node[''] = {}
    pattern = branches(root)
    # Split between escapes so every raw string remains readable and complete.
    tokens = re.findall(r'\\[uU][0-9a-f]{4,8}|.', pattern)
    lines, line = [], ''
    for token in tokens:
        if len(line) + len(token) > 95:
            lines.append(line)
            line = ''
        line += token
    lines.append(line)
    license_text = args.unicode_license.read_text(encoding='utf-8').strip()
    args.output.write_text(f'"""Generated from Unicode Emoji {version} by tools/generate_chat_emoji.py.\n\n'
                           f'https://www.unicode.org/Public/{version}.0/emoji/emoji-test.txt\n\n'
                           f'{license_text}\n"""\n\nEMOJI_PATTERN = (\n'
                           + ''.join(f"    r'{part}'\n" for part in lines) + ')\n', encoding='utf-8')


if __name__ == '__main__':
    main()
