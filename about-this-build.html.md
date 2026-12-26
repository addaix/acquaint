# About this build

This documentation was built on **2026-12-26 01:24 UTC** from commit dbf01ae on branch main, for **acquaint 0.0.88** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.88) is behind the latest release on PyPI (0.0.89): `pip install acquaint` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | dbf01ae9764ffc29260c04fb6cdee1e47fc9717f |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 51876466413                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | dbf01ae9764ffc29260c04fb6cdee1e47fc9717f (in the history of the built commit) |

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

Latest release: 0.0.89, newer than the documented version (0.0.88).

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout dbf01ae9764ffc29260c04fb6cdee1e47fc9717f
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
