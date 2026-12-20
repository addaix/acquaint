# About this build

This documentation was built on **2026-12-20 09:33 UTC** from commit 0c6d0db on branch main, for **acquaint 0.0.76** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.76) is behind the latest release on PyPI (0.0.77): `pip install acquaint` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 0c6d0db27d61b9358362b1dc0062f51c820cd32a |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/acquaint       |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/acquaint                                                               |
| Run          | 50607712155                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 0c6d0db27d61b9358362b1dc0062f51c820cd32a (in the history of the built commit) |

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

Latest release: 0.0.77, newer than the documented version (0.0.76).

## Reproduce

```bash
git clone https://github.com/addaix/acquaint && cd acquaint
git checkout 0c6d0db27d61b9358362b1dc0062f51c820cd32a
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
