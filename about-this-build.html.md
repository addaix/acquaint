# About this build

This documentation was built on **2026-12-23 18:09 UTC** from commit b85d9df on branch main, for **acquaint 0.0.83** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b85d9df1e160606eaa919303328901d2a2c673ae |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 51401543742                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | b85d9df1e160606eaa919303328901d2a2c673ae (in the history of the built commit) |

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

Latest release: 0.0.83, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout b85d9df1e160606eaa919303328901d2a2c673ae
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
