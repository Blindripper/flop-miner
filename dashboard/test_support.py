"""Test-only ownership simulation for isolated temporary miner fixtures."""
import os
from pathlib import Path
from unittest.mock import patch
import miner_runtime as runtime


def root_owned_fixtures(case):
    original = Path.stat

    def fixture_stat(path, *args, **kwargs):
        result = original(path, *args, **kwargs)
        # Production files are never affected. Preserve actual modes and contents.
        if runtime.ROOT != Path('/opt/flop-testnet') and path.is_relative_to(runtime.ROOT):
            fields = list(result)
            fields[4] = 0
            return os.stat_result(fields)
        return result

    case.enterContext(patch.object(Path, 'stat', fixture_stat))
