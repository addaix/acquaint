# About this build

This documentation was built on **2026-12-28 13:43 UTC** from commit 4723e61 on branch main, for **acquaint 0.0.92** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 4723e61ad55861ff64f819a648381f07fc4a80c5 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 52306189288                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 4723e61ad55861ff64f819a648381f07fc4a80c5 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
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

Latest release: 0.0.92, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout 4723e61ad55861ff64f819a648381f07fc4a80c5
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
