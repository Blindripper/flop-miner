#!/usr/bin/env python3
"""Reproduce the audited worker integration from the pinned upstream bundle."""

import argparse
import hashlib
import json
from pathlib import Path


def apply(source, patch):
    if hashlib.sha256(source).hexdigest() != patch['base_sha256']:
        raise ValueError('The upstream worker bytes do not match the reviewed release.')
    result = []
    cursor = 0
    for edit in patch['edits']:
        offset, remove = edit['offset'], edit['remove']
        if not cursor <= offset <= offset + remove <= len(source):
            raise ValueError('Invalid or overlapping patch edit.')
        result.extend((source[cursor:offset], edit['insert'].encode('utf-8')))
        cursor = offset + remove
    result.append(source[cursor:])
    output = b''.join(result)
    if hashlib.sha256(output).hexdigest() != patch['result_sha256']:
        raise ValueError('The patched worker bytes differ from the audited integration.')
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('upstream', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    patch = json.loads(Path(__file__).with_name('worker-policy-v0.1.603.json').read_text(encoding='utf-8'))
    output = apply(args.upstream.read_bytes(), patch)
    with args.output.open('xb') as handle:
        handle.write(output)


if __name__ == '__main__':
    main()
