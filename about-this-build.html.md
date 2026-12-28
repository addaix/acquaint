# About this build

This documentation was built on **2026-12-28 13:34 UTC** from commit 723bf36 on branch main, for **acquaint 0.0.91** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.91) is behind the latest release on PyPI (0.0.92): `pip install acquaint` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 723bf36841517eb11491dcaae35cd36c3faf2ccc |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 52304725501                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 723bf36841517eb11491dcaae35cd36c3faf2ccc (in the history of the built commit) |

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

Latest release: 0.0.92, newer than the documented version (0.0.91).

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout 723bf36841517eb11491dcaae35cd36c3faf2ccc
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
