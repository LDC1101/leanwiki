"""A stand-in for a headless agent, so the jobs that call one can be tested without a model.

Configured in a test wiki as `agent: [python3, tests/fake_agent.py, "{prompt}", "{settings}"]`.
It answers benchmark questions from FAKE_ANSWERS (json: {words in the question: answer}), writes the
proposals in FAKE_PROPOSALS and the flags in FAKE_FLAGS as the curator, and gives every proposal the
verdict FAKE_VERDICT (default keep) as the reviewer. Every call is logged to FAKE_LOG.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

prompt, settings = sys.argv[1], sys.argv[2]
if os.environ.get('FAKE_LOG'):
    with open(os.environ['FAKE_LOG'], 'a') as fh:
        fh.write(json.dumps({'prompt': prompt[:80], 'settings': json.loads(Path(settings).read_text())}) + '\n')
if os.environ.get('FAKE_FAIL'):
    sys.exit(3)

if prompt.startswith('Answer this question'):
    question = prompt.split('\n\n')[1]
    for words, answer in json.loads(os.environ.get('FAKE_ANSWERS', '{}')).items():
        if words.lower() in question.lower():
            print(answer)
            break
    else:
        print('not in the repo')
    sys.exit(0)

review = re.search(r'reviews/\d{4}-\d{2}-\d{2}\.yaml', prompt).group(0)
data = yaml.safe_load(Path(review).read_text())
if 'step 1' in prompt:
    proposals = json.loads(os.environ.get('FAKE_PROPOSALS', '[]'))
    for p in proposals:
        out = subprocess.run([sys.executable, '.leanwiki/lw.py', 'review', 'fp', *p['records']],
                             capture_output=True, text=True).stdout
        p['fingerprints'] = dict(line.split(': ') for line in out.strip().splitlines())
    data['proposals'] = proposals
    data['flags'] = json.loads(os.environ.get('FAKE_FLAGS', '[]'))
    data['summary'] = 'Test week.'
else:
    for p in data.get('proposals') or []:
        p['review'] = {'verdict': os.environ.get('FAKE_VERDICT', 'keep'), 'note': 'checked'}
Path(review).write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
print('done')
