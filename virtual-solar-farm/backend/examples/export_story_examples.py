"""Merge verified actual story calls into existing core response examples."""
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from vsf_platform.contracts import TOOLS,validate_args

path=Path('agent-tools/response_examples.json')
examples=json.loads(path.read_text(encoding='utf-8'))
report=json.loads(Path('var/story-extension/main-report.json').read_text(encoding='utf-8'))
assert report['ok']
for item in report['calls']:
    assert item['response']['ok']
    examples[item['tool']]=dict(role=item['role'],arguments=validate_args(item['tool'],item['arguments']),response=item['response'])
assert set(examples)==set(TOOLS),(set(TOOLS)-set(examples),set(examples)-set(TOOLS))
for name,item in examples.items():item['arguments']=validate_args(name,item['arguments'])
path.write_text(json.dumps(examples,ensure_ascii=False,indent=2),encoding='utf-8')
print('Exported verified examples for all '+str(len(examples))+' tools.')
