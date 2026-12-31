"""Sample container working memory without retaining histories or requiring psutil."""
import os
from pathlib import Path


def memory_mb():
    for root, name, stat in [('/sys/fs/cgroup', 'memory.current', 'inactive_file'),
                             ('/sys/fs/cgroup/memory', 'memory.usage_in_bytes', 'total_inactive_file')]:
        try:
            used = int((Path(root) / name).read_text())
            stats = dict(line.split() for line in (Path(root) / 'memory.stat').read_text().splitlines())
            return max(0, used - int(stats.get(stat, 0))) / 1048576
        except (OSError, ValueError):
            pass
    try:
        return int(Path('/proc/self/statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1048576
    except (OSError, ValueError, IndexError):
        return None


class MemoryGuard:
    def __init__(self):
        self.limit = int(os.environ.get('NHL_ODDS_MEMORY_LIMIT_MB', '512'))
        if self.limit <= 0:
            raise ValueError('NHL_ODDS_MEMORY_LIMIT_MB must be positive')
        self.enabled = bool(os.environ.get('RENDER') or os.environ.get('NHL_ODDS_MEMORY_LIMIT_MB'))
        self.peak = self.deferred = self.recoveries = 0
        self.current = None
        self.state = 'normal'

    def sample(self):
        self.current = memory_mb()
        if self.current is not None:
            self.peak = max(self.peak, self.current)
            if self.enabled:
                value = self.current * 512 / self.limit
                if value >= 440:
                    self.state = 'paused'
                elif value < 375:
                    self.recoveries += int(self.state != 'normal')
                    self.state = 'normal'
                elif value >= 400 and self.state != 'paused':
                    self.state = 'limited'
        return self.state

    def allow(self, essential=False):
        state = self.sample()
        if state == 'paused' or (state == 'limited' and not essential):
            self.deferred += 1
            return False
        return True

    def report(self):
        self.sample()
        return dict(state=self.state, current_mb=self.current, peak_mb=self.peak, limit_mb=self.limit,
                    deferred=self.deferred, recoveries=self.recoveries)
