import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .clock import timestamp

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    database: Path = Path('var/platform.sqlite')
    data_dir: Path | None = None
    scenario: str = 'demo'
    clock_start: int | None = None
    speed: float = 1
    paused: bool = False
    host: str = '0.0.0.0'
    port: int = 8001
    tokens: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.clock_start is None:
            bundle=self.data_dir is not None and (Path(self.data_dir)/'vsf_data.db').is_file()
            self.clock_start=timestamp('2026-12-05T09:45:00+08:00' if bundle else '2026-11-29T09:45:00+08:00')

    @classmethod
    def from_env(cls):
        credentials = Path(os.getenv('VSF_CREDENTIALS_FILE', 'var/credentials.json'))
        tokens = json.loads(credentials.read_text()) if credentials.exists() else {}
        tokens.update({role: os.environ[f'VSF_TOKEN_{role.upper()}'] for role in ['pe','ops','mgr','human']
                       if os.getenv(f'VSF_TOKEN_{role.upper()}')})
        return cls(database=Path(os.getenv('VSF_DATABASE', 'var/platform.sqlite')),
                   data_dir=Path(os.environ['VSF_DATA_DIR']) if os.getenv('VSF_DATA_DIR') else None,
                   scenario=os.getenv('VSF_SCENARIO', 'demo'),
                   clock_start=timestamp(os.environ['VSF_CLOCK_START']) if os.getenv('VSF_CLOCK_START') else None,
                   speed=float(os.getenv('VSF_SPEED', '1')), paused=os.getenv('VSF_PAUSED', '0') == '1',
                   host=os.getenv('VSF_HOST', '0.0.0.0'), port=int(os.getenv('VSF_PORT', '8001')), tokens=tokens)
