# About this build

This documentation was built on **2026-12-26 02:01 UTC** from commit c153b0d on branch main, for **acquaint 0.0.90** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.90) is behind the latest release on PyPI (0.0.91): `pip install acquaint` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | c153b0da35b4fdcc843dce97b5092d9e42e794c1 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 51880290340                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | c153b0da35b4fdcc843dce97b5092d9e42e794c1 (in the history of the built commit) |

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

Latest release: 0.0.91, newer than the documented version (0.0.90).

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout c153b0da35b4fdcc843dce97b5092d9e42e794c1
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
