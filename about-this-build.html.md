# About this build

This documentation was built on **2026-12-18 18:27 UTC** from commit c2f86d6 on branch main, for **acquaint 0.0.75** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | c2f86d6dcc0a968711cd3dc662d66a683994dbda |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 50360028624                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | c2f86d6dcc0a968711cd3dc662d66a683994dbda (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                             |
|---------------|-----------------------------|
| theme         | auto (Sphinx theme shibuya) |
| accent        | #803878                     |
| api_generator | autosummary                 |
| ignore        | tests/, scrap/, examples/   |
| agent_outputs | true                        |
| aggregates    | md                          |
| ai_artifacts  | true                        |

## Package on PyPI

Latest release: 0.0.75, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout c2f86d6dcc0a968711cd3dc662d66a683994dbda
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
