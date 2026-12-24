# About this build

This documentation was built on **2026-12-24 07:04 UTC** from commit f6bfe85 on branch main, for **acquaint 0.0.86** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | f6bfe85a02207283f2fe3a46a1ab3c09a94bf16d |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 51531377817                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | f6bfe85a02207283f2fe3a46a1ab3c09a94bf16d (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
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

Latest release: 0.0.86, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout f6bfe85a02207283f2fe3a46a1ab3c09a94bf16d
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
